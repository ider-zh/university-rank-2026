import { readFileSync, writeFileSync, existsSync, renameSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { release, schools, identity } from './catalog.mjs';
import { collectNews } from './collect.mjs';
import { sources, secondary } from './sources.mjs';
import { openState } from './state.mjs';
import { downloader } from './network.mjs';
import { inspectCandidates } from './discover.mjs';

export function inventory(state) {
  return [...schools.values()].map(({ id, names, countryCode, continent }) => {
    const school = identity(id);
    const configs = [];
    for (const profile of [sources.get(id), secondary.get(id)].filter(Boolean)) {
      if (profile.feed) configs.push({ kind: 'feed', url: profile.feed });
      if (profile.rows) configs.push({ kind: 'list', url: profile.list });
    }
    const active = state?.read(id).active;
    if (active) configs.push({ kind: active.kind, url: active.url, verifiedAt: active.verifiedAt });
    return {
      id, name: names.en, countryCode, continent, location: school?.location,
      website: school?.website, aliases: school?.aliases || [], configs,
      status: configs.length ? 'configured' : 'pending',
    };
  });
}

export function report(rows) {
  const count = filter => rows.filter(filter).length;
  const total = rows.length;
  const byStatus = Object.fromEntries(['configured', 'fresh', 'empty', 'restricted', 'pending']
    .map(key => [key, count(r => r.status === key)]));
  return {
    release, total, officialConfigured: count(r => r.configs.length), checked: count(r => r.checkedAt),
    unchecked: count(r => !r.checkedAt), byStatus, withOfficialNews: count(r => r.sample?.sourceType === 'official'),
    withMediaNews: count(r => r.sample?.sourceType === 'media'), coverage: byStatus.fresh + '/' + total,
    rows,
  };
}

export async function check(row, state, options = {}) {
  const attempts = [];
  const items = await collectNews(row.id, { ...options, state, onAttempt: event => attempts.push(event) });
  if (!items.length && !row.configs.length && options.inspect) {
    try {
      const candidates = await inspectCandidates(row.id, options.load?.discovered || options.load || downloader(state).discovered);
      attempts.push({ stage: 'inspect', url: row.website, candidates: candidates.length });
    } catch (error) {
      attempts.push({ stage: 'inspect', url: row.website, error: error.message, code: error.status });
    }
  }
  const status = items.length ? 'fresh' : attempts.some(a => a.error) ? 'restricted'
    : attempts.some(a => a.stale) ? 'empty' : 'pending';
  return { ...row, status, attempts, checkedAt: new Date().toISOString(), count: items.length, sample: items[0] };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values, positionals } = parseArgs({ allowPositionals: true, options: {
    out: { type: 'string' }, configured: { type: 'boolean' }, offset: { type: 'string' },
    limit: { type: 'string' }, ids: { type: 'boolean' }, resume: { type: 'boolean' }, inspect: { type: 'boolean' },
  } });
  const offset = Number(values.offset || 0), limit = Number(values.limit || 20);
  if (!Number.isInteger(offset) || offset < 0 || !Number.isInteger(limit) || limit < 1 || limit > 100
    || positionals.some(id => !schools.has(id))) throw Error('Expected catalog QIDs, offset >= 0, limit 1..100');
  const state = openState();
  const rows = inventory(state);
  const selected = rows.filter(r => positionals.length ? positionals.includes(r.id)
    : !values.configured || r.configs.length).slice(offset, offset + limit);
  if (values.ids) {
    console.log(selected.map(r => r.id).join(','));
  } else {
    const path = values.out;
    if (!path || !path.endsWith('.json')) throw Error('Supply --out FILE.json');
    if (values.resume && existsSync(path)) {
      const previous = JSON.parse(readFileSync(path, 'utf8'));
      if (previous.release !== release) throw Error('Mismatched catalog release');
      const old = new Map(previous.rows.map(r => [r.id, r]));
      for (const row of rows) {
        const saved = old.get(row.id);
        if (saved?.checkedAt && JSON.stringify(saved.configs) === JSON.stringify(row.configs)) {
          Object.assign(row, saved);
        }
      }
    }
    const persist = () => {
      const { rows: details, ...summary } = report(rows);
      const output = JSON.stringify(summary, null, 2).slice(0, -2) + ',\n  "rows": [\n    '
        + details.map(row => JSON.stringify(row)).join(',\n    ') + '\n  ]\n}\n';
      writeFileSync(path + '.tmp', output);
      renameSync(path + '.tmp', path);
    };
    for (const row of selected) {
      Object.assign(row, await check(row, state, { load: downloader(state), inspect: values.inspect }));
      console.error(row.id, row.status, row.count, row.sample?.url || '');
      persist();
    }
    if (!selected.length) persist();
    const { rows: ignored, ...summary } = report(rows);
    console.log(JSON.stringify(summary));
  }
  state.close();
}
