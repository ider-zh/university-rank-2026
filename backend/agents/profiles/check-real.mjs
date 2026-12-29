import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { validateSchoolProfile, PROFILE_SCHEMA } from '../../../contracts/school-profile.mjs';

const release = process.argv[3] ?? 'catalog-20260913T072051Z';
const dir = resolve(process.argv[2] ?? join(process.env.UNIRANK_DATA_ROOT ?? '.', 'public/school-profiles/v1', release));
const out = [];
for (const name of readdirSync(dir).filter((n) => n.endsWith('.json'))) {
  const qid = name.replace(/\.json$/, '');
  const value = JSON.parse(readFileSync(join(dir, name), 'utf8'));
  const result = validateSchoolProfile(value, { release, qid });
  out.push({
    qid,
    schema: value.schemaVersion === PROFILE_SCHEMA,
    release: value.release,
    status: result.ok ? 'ok' : 'invalid',
    issues: result.ok ? [] : result.issues.map((i) => `${i.code} @${i.path}: ${i.detail}`),
    warnings: result.ok
      ? result.warnings.map((i) => `${i.code} @${i.path}: ${i.detail}`)
      : [],
    keys: result.ok ? result.profile.locales.zh.infobox.map((f) => f.key).join(',') : null,
    desc: result.ok
      ? Object.fromEntries(
          Object.entries(result.profile.locales).map(([l, v]) => [
            l,
            {
              chars: v.descriptionMd.length,
              paras: v.descriptionMd.split(/\n{2,}/).length,
              parens: (v.descriptionMd.match(/[（(][^（）()]*[）)]/g) ?? []).length,
              bold: (v.descriptionMd.match(/\*\*[^*]+\*\*/g) ?? []).length,
              stars: (v.descriptionMd.match(/\*{3,}/g) ?? []).length,
            },
          ]),
        )
      : null,
  });
}
console.log(JSON.stringify(out, null, 2));
