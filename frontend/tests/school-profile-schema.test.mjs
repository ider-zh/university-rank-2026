import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import Ajv2020 from 'ajv/dist/2020.js';

const schema = JSON.parse(readFileSync('contracts/school-profile-v1.schema.json', 'utf8'));
const ajv = new Ajv2020({ strict: false });
const validate = ajv.compile(schema);
const fixtureDir = resolve('tests/fixtures/school-profile-root/school-profiles/v1/catalog-20260913T072051Z');

test('published schema is a valid JSON Schema document', () => {
  assert.equal(schema.$id, 'https://www.unirank.net/schemas/school-profile-v1.schema.json');
  assert.ok(validate);
});

test('schema accepts the isolated three-language fixtures', () => {
  for (const name of readdirSync(fixtureDir)) {
    const value = JSON.parse(readFileSync(join(fixtureDir, name), 'utf8'));
    assert.ok(validate(value), `${name}: ${ajv.errorsText(validate.errors)}`);
  }
});

test('schema rejects a missing language, raw HTML and a stray top-level key', () => {
  const value = JSON.parse(readFileSync(join(fixtureDir, 'Q49088.json'), 'utf8'));

  const missing = structuredClone(value);
  delete missing.locales.ja;
  assert.equal(validate(missing), false);

  const html = structuredClone(value);
  html.locales.en.descriptionMd = '<b>Columbia</b>';
  assert.equal(validate(html), false);

  const extra = structuredClone(value);
  extra.reviewedBy = 'someone';
  assert.equal(validate(extra), false);
});