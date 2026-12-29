import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import Ajv2020 from 'ajv/dist/2020.js';

const json = path => JSON.parse(readFileSync(path, 'utf8'));
const registry = json('contracts/website-collection-fields-v1.json');
const schema = json('contracts/' + registry.schema);
const field = registry.fields.social_accounts;
const example = name => json('contracts/examples/website-collection-v1/' + name + '.json');
const legacy = example('legacy');
const school = example('accounts');
const [channel, department, bilibili, weibo, facebook] = school.social_accounts;
const record = (...accounts) => ({ ...legacy, social_accounts: accounts });
const ajv = new Ajv2020({ strictTypes: false, strictRequired: false });
ajv.addFormat('date-time', value => Number.isFinite(Date.parse(value))
  && new Date(value).toISOString() === value.replace(/Z$/, '.000Z'));
const validate = ajv.compile(schema);
const identity = account => account.platform + '/' + (account.account_id ?? account.handle.toLowerCase());

// Offline contract assertions beyond JSON Schema. Inputs are already normalized.
function checkRecord(row) {
  assert.ok(validate(row), ajv.errorsText(validate.errors));
  const seen = new Set();
  const locales = new Set();
  for (const account of row.social_accounts ?? []) {
    const platform = field.platforms[account.platform];
    const key = account.account_id ? 'account_id' : 'handle';
    assert.equal(account.canonical_url, platform[key] + account[key], 'identity mismatch');
    assert.ok(!seen.has(identity(account)), 'duplicate account');
    seen.add(identity(account));
    for (const item of account.evidence) {
      if (item.source_kind !== 'wikidata') continue;
      assert.equal(item.url, 'https://www.wikidata.org/wiki/' + row.qid, 'wrong school');
      assert.equal(item.locator, platform.wikidata, 'wrong property');
      if (platform.account_id) assert.ok(account.account_id, 'Wikidata claim requires stable ID');
      assert.equal(item.observed_value, account[key], 'wrong claim');
    }
    if (account.verification_status === 'verified') {
      assert.ok(account.evidence.some(item => item.source_kind.startsWith('official-')
        && item.captured_at <= account.verified_at && item.observed_value === account.canonical_url),
      'missing matching official link at review');
    }
    for (const locale of account.primary_for ?? []) {
      assert.ok(!locales.has(locale), 'ambiguous primary');
      locales.add(locale);
    }
  }
}

// Full snapshot, one row per QID. A competing candidate also freezes an approved ID.
function conflicts(rows) {
  const owners = new Map();
  assert.equal(new Set(rows.map(row => row.qid)).size, rows.length, 'duplicate school');
  for (const row of rows) {
    checkRecord(row);
    for (const account of row.social_accounts ?? []) {
      if (['rejected', 'revoked'].includes(account.verification_status)) continue;
      const key = identity(account);
      if (!owners.has(key)) owners.set(key, new Set());
      owners.get(key).add(row.qid);
    }
  }
  return new Set([...owners].filter(([, qids]) => qids.size > 1).map(([key]) => key));
}

function dailyChannels(rows) {
  const frozen = conflicts(rows);
  return rows.flatMap(row => row.social_accounts ?? [])
    .filter(account => account.platform === 'youtube' && account.account_id && account.primary_for
      && account.verification_status === 'verified' && account.scope === 'institution'
      && !frozen.has(identity(account)))
    .map(account => account.account_id);
}

test('field registration agrees with the optional array and legacy school record', () => {
  assert.equal(registry.key, 'qid');
  assert.equal(field.schema_path, '#/properties/social_accounts');
  assert.equal(schema.required.includes('social_accounts'), field.required);
  assert.equal(schema.properties.social_accounts.type === 'array', field.multiple);
  assert.deepEqual(new Set(schema.$defs.account.oneOf.map(s => s.properties.platform.const)),
    new Set(Object.keys(field.platforms)));
  checkRecord(legacy);
  checkRecord(school);
  for (const delta of [legacy, record()]) {
    checkRecord(delta);
    const policy = delta.social_accounts === undefined ? field.on_missing : field.on_empty;
    assert.equal(policy, 'preserve');
  }
  assert.ok(!validate({ ...school, qid: 'Q0' }));
  assert.ok(!validate({ ...school, social_accounts: null }));
});

test('single posts, share links, short links and lookalike domains are not accounts', () => {
  for (const name of ['invalid-video', 'invalid-share']) assert.ok(!validate(example(name)), name);
  for (const [account, canonical_url] of [
    [channel, 'https://youtu.be/abcdefghijk'],
    [channel, 'https://www.youtube.com/shorts/abcdefghijk'],
    [channel, channel.canonical_url + '?feature=share'],
    [channel, channel.canonical_url.replace('.com', '.com.example')],
    [bilibili, 'https://www.bilibili.com/video/BV1234567890'],
    [weibo, 'https://weibo.com/9876543210/abcde'],
    [facebook, 'https://www.facebook.com/share'],
    [facebook, 'https://www.facebook.com/login.php']
  ]) assert.ok(!validate(record({ ...account, canonical_url })), canonical_url);
});

test('all six platforms bind the normalized identity, QID and Wikidata property', () => {
  for (const [platform, locator, prefix] of [
    ['x', 'P2002', 'https://x.com/'], ['instagram', 'P2003', 'https://www.instagram.com/']
  ]) checkRecord(record({ ...facebook, platform, handle: 'example', canonical_url: prefix + 'example',
    evidence: [{ ...weibo.evidence[0], locator, observed_value: 'example' }] }));
  assert.ok(!validate(record({ ...weibo, account_id: 9876543210 })));
  assert.ok(!validate(record({ ...facebook, handle: undefined })));
  assert.throws(() => checkRecord(record({ ...weibo, account_id: '123' })), /identity mismatch/);
  assert.throws(() => checkRecord({ ...school, qid: 'Q900000002' }), /wrong school/);
  assert.throws(() => checkRecord(record({ ...weibo, evidence: channel.evidence })), /wrong property/);
  assert.throws(() => checkRecord(record({ ...weibo, evidence: [{ ...weibo.evidence[0], observed_value: '123' }] })), /wrong claim/);
  assert.throws(() => checkRecord(record(weibo, { ...weibo, scope: 'institution' })), /duplicate account/);
});

test('cross-school collisions are scoped to a platform, including numeric UIDs', () => {
  const second = { qid: 'Q900000002', social_accounts: [bilibili] };
  assert.deepEqual(conflicts([school, second]), new Set([identity(bilibili)]));
  const sameDigits = JSON.parse(JSON.stringify(weibo).replaceAll(weibo.account_id, bilibili.account_id));
  assert.deepEqual(conflicts([record(sameDigits), second]), new Set());
  assert.throws(() => conflicts([school, legacy]), /duplicate school/);
});

test('school verification requires dated first-party evidence and institution scope', () => {
  for (const change of [
    { evidence: [] }, { evidence: [channel.evidence[0]] }, { verified_at: undefined },
    { verified_at: '2026-02-30T10:00:00Z' }, { scope: 'department' }, { scope: 'campus' },
    { evidence: [{ ...channel.evidence[1], captured_at: undefined }] },
    { verification_status: 'candidate' }, { account_id: undefined, handle: 'Example', canonical_url: 'https://www.youtube.com/@Example' }
  ]) assert.ok(!validate(record({ ...channel, ...change })), JSON.stringify(change));
  assert.throws(() => checkRecord(record({ ...channel, verified_at: '2026-12-21T10:00:00Z' })), /official link/);
  assert.ok(!validate(record({ ...bilibili, primary_for: ['zh'] })));
});

test('daily sync uses stable approved primary channel IDs once across languages and freezes cross-school claims', () => {
  assert.deepEqual(dailyChannels([school]), [channel.account_id]);
  const { primary_for, verified_at, ...base } = channel;
  assert.deepEqual(dailyChannels([record({ ...base, verified_at }, department)]), []);
  for (const verification_status of ['candidate', 'conflict', 'rejected', 'revoked']) {
    const other = { qid: 'Q900000002', social_accounts: [{ ...base, verification_status,
      evidence: [{ ...base.evidence[1], url: 'https://second.example/media' }] }] };
    assert.deepEqual(dailyChannels([other]), []);
    const expected = ['candidate', 'conflict'].includes(verification_status) ? [] : [channel.account_id];
    assert.deepEqual(dailyChannels([school, other]), expected);
    assert.deepEqual(dailyChannels([other, school]), expected);
  }
  const second = JSON.parse(JSON.stringify(channel).replaceAll(channel.account_id, 'UCABCDEFGHIJKLMNOPQRSTUV'));
  assert.throws(() => checkRecord(record(channel, second)), /ambiguous primary/);
  assert.deepEqual(dailyChannels([record(channel, { ...second, primary_for: ['ja'] })]),
    [channel.account_id, second.account_id]);
});
