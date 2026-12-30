import { validAlumniIndex, validAlumniSchool } from '../../contracts/alumni.mjs';
import { readSprite } from './alumni-s3.mjs';

const index = 'src/data/alumni.json';
const image = /^media\/alumni\/(Q[1-9]\d{0,14})\/([a-f0-9]{64})\.webp$/;

export async function alumniCatalog({ members, json, schools, release, base, denied }) {
  const rows = new Map(), credits = [];
  const value = members.has(index) ? await json(index).catch(() => null) : undefined;
  const broken = value !== undefined && !validAlumniIndex(value, release);
  if (value && !broken) {
    for (const id of schools.keys()) {
      const row = value.schools[id];
      if (!validAlumniSchool(row, id) || (row.sprite && denied(row.sprite.sha256))) continue;
      rows.set(id, row);
      if (!row.sprite) continue;
      row.people.forEach(({ id: personId, names }, i) => {
        credits.push({ universityId: id, personId, names, ...row.credits[i] });
      });
    }
  }

  function school(id) {
    if (broken) throw new Error('Invalid alumni index');
    const row = rows.get(id);
    if (!row) return;
    if (!row.sprite) return { release, universityId: id, sprite: null, people: row.people };
    const { width, height, sha256 } = row.sprite;
    const url = base + '/media/alumni/' + id + '/' + sha256 + '.webp';
    return { release, universityId: id, sprite: { url, width, height }, people: row.people };
  }

  function binary(route) {
    const match = image.exec(route);
    if (!match) return;
    const sprite = rows.get(match[1])?.sprite;
    if (sprite?.sha256 === match[2] && !denied(sprite.sha256)) return readSprite(sprite);
  }

  return { ids: [...rows.keys()], credits, school, binary };
}
