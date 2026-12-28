import assert from 'node:assert/strict';
import test from 'node:test';
import { nearbyCredit, coverCredit } from '../src/lib/nearby-credits.mjs';
import entries from '../src/data/nearby-credits.json' with { type: 'json' };

test('placement is confined to the nine reviewed school and full image keys', () => {
  assert.equal(entries.length, 9);
  assert.equal(new Set(entries.map(row => row.hash)).size, entries.length);
  for (const { id, hash, source } of entries) {
    assert.match(hash, /^[a-f0-9]{64}$/);
    assert.equal(nearbyCredit('Q1', hash, 'en'), null);
    assert.equal(nearbyCredit(id, hash.slice(0, 8), 'en'), null);
    assert.equal(nearbyCredit(id, '', 'en'), null);
    for (const lang of ['en', 'zh', 'ja']) {
      const value = nearbyCredit(id, hash, lang);
      assert.equal(value.source, source);
      assert.match(source, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:[^?#\s]+$/);
      assert.ok(value.author && !/[<>@]/.test(value.author));
    }
  }
});

test('the credit on each work preserves the specified wording, source and license', () => {
  const expected = {
    'UTM-Campus-Kuala-Lumpur-04.jpg': ['Photo by CEphoto, Uwe Aranas'],
    'UTM-Campus-Kuala-Lumpur-03.jpg': ['Photo by CEphoto, Uwe Aranas'],
    'Designhgsk.jpg': ['Photo: Gudrun Norstedt'],
    'Flygbild_konstcampus_131_1272_130722_bsb.jpg': ['Bergslagsbild AB', 'Creative Commons Attribution-Share Alike 4.0', '4.0'],
    'IIT_Galvin_Library.jpg': ['Joe Ravi', 'CC-BY-SA 3.0', '3.0'],
    'IIT_Armour_Laboratory.jpg': ['Joe Ravi', 'CC-BY-SA 3.0', '3.0'],
  };
  for (const [file, [author, license, version]] of Object.entries(expected)) {
    const { id, hash } = entries.find(item => item.source.endsWith(file));
    const row = nearbyCredit(id, hash, 'en');
    assert.equal(row.author, author);
    assert.equal(row.license, license);
    assert.equal(row.licenseUrl, version && 'https://creativecommons.org/licenses/by-sa/' + version);
    if (file === 'Designhgsk.jpg') {
      assert.equal(nearbyCredit(id, hash, 'zh').author, '摄影：Gudrun Norstedt');
      assert.equal(nearbyCredit(id, hash, 'ja').author, '撮影：Gudrun Norstedt');
    }
  }
});

test('the three reused covers preserve exact wording and separate licenses', () => {
  const expected = {
    Q1857293: ['© Peter Potrowl', 'CC BY-SA 3.0', 'by-sa'],
    Q525169: ['© Peter Potrowl', 'CC BY 3.0', 'by'],
    Q837320: ['Photo : Anton Zelenov', 'CC BY-SA 3.0', 'by-sa'],
  };
  assert.equal(entries.filter(e => e.cover).length, 3);
  for (const {id, hash, source, cover} of entries) {
    assert.equal(coverCredit(id, null), null);
    if (!cover) {
      assert.equal(coverCredit(id, {sha256:hash}), null);
      continue;
    }
    const [author, license, kind] = expected[id];
    const licenseUrl = 'https://creativecommons.org/licenses/' + kind + '/3.0';
    const url = '/media/release/heros/' + id + '.' + hash.slice(0, 16) + '.webp';
    const photo = {sha256:hash, sourcePage:source, license, licenseUrl, url};
    const item = coverCredit(id, photo);
    assert.equal(item.author, author);
    assert.equal(item.license, license);
    assert.equal(item.licenseUrl, licenseUrl);
    assert.equal(coverCredit('Q1', photo), null);
    for (const field of Object.keys(photo)) {
      assert.equal(coverCredit(id, {...photo, [field]:photo[field].slice(0, -1)}), null);
    }
    assert.equal(coverCredit(id, {...photo, sha256:hash.slice(0,16) + '0'.repeat(48)}), null);
    for (const locale of ['zh', 'en', 'ja']) assert.deepEqual(nearbyCredit(id, hash, locale), item);
  }
});
