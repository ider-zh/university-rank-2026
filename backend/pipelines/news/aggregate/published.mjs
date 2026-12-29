import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { validateRoster } from '../discovery/catalog.mjs';

const digest = value => createHash('sha256').update(value).digest('hex');
const release = 'catalog-20260913T072051Z';
const ordered = '92b60dc12d21f43e1cf6a73dd8339c7678bd6ef62fcbf9a4baf688616c2e26d7';
export function publishedIds(version, schools) {
  const ids = orderedIds(version, schools);
  const raw = execFileSync(process.env.UNIRANK_HARNESS_PYTHON || 'python3',
    ['-B','-m','backend.pipelines.news.aggregate.roster'], {
      cwd:fileURLToPath(new URL('../../../../',import.meta.url)), maxBuffer:8*1024*1024,
      stdio:['ignore','pipe','ignore'],
    });
  const roster = JSON.parse(raw);
  if (roster.release !== version || JSON.stringify([...validateRoster(roster)]) !== JSON.stringify([...schools]))
    throw Error('Published identity mismatch');
  return ids;
}

function orderedIds(version, schools) {
  const ids = [...schools.keys()];
  if (version !== release || ids.length !== 1000 || digest(ids.join('\n')) !== ordered)
    throw Error('Unrecognized published catalog');
  return ids;
}

// Only run during a reviewed catalog deployment. Never infer public eligibility
// from a seed position, a discovery event, or an unverified roster length.
export function buildPublished(manifest, ranking, source) {
  const privateRows = validateRoster(source);
  const ids = ranking.universities.map(row => row.id);
  if (manifest.release !== ranking.release || source.release !== ranking.release ||
      manifest.sourceSnapshot !== source.sourceSnapshot || manifest.universityCount !== ids.length ||
      ids.length !== new Set(ids).size || ids.some(id=>!/^Q[1-9]\d*$/.test(id)))
    throw Error('Catalog mismatch');
  const universities = ranking.universities.map(row => {
    const entry = privateRows.get(row.id);
    if (!entry || entry.names.en !== row.names.en || entry.countryCode !== row.countryCode)
      throw Error('Missing or conflicting school identity');
    return entry;
  });
  const {sha256, ...payload} = source;
  Object.assign(payload,{universities,topCount:ids.length,qualityPassedCount:ids.length,
    topDigest:digest(ids.join('\n')),qidDigest:digest([...ids].sort().join('\n'))});
  const snapshot = {...payload,sha256:digest(JSON.stringify(payload))};
  orderedIds(snapshot.release,validateRoster(snapshot));
  return snapshot;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const read = file => JSON.parse(readFileSync(file,'utf8'));
  const snapshot = buildPublished(read(process.argv[2]),read(process.argv[3]),read(process.env.NEWS_ROSTER));
  writeFileSync(process.argv[4],JSON.stringify(snapshot),{mode:0o600,flag:'wx'});
  console.log(snapshot.release,snapshot.universities.length,snapshot.topDigest);
}
