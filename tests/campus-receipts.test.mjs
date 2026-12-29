import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { readReceipts, summarize, withReceipts } from '../backend/pipelines/campus/release/receipts.mjs';

const qid = 'Q13371';
const row = { qid, runId: 'a', sha256: 'd'.repeat(64), status: 'success' };
const album = { qid, items: [{ qid, sha256: row.sha256, storageVerified: true,
  cdnVerified: true, missing: ['storageVerified', 'cdnVerified'] }] };

async function fixture(stages) {
  const dir = await mkdtemp(join(tmpdir(), 'album-receipts-'));
  for (const [stage, rows] of Object.entries(stages)) {
    await writeFile(join(dir, stage + '.jsonl'), rows.map(r => JSON.stringify({ ...r, stage })).join('\n'));
  }
  return dir;
}

for (const [name, stages, storage, cdn, reused] of [
  ['same run and object', { intake: [row], cdn: [row] }, 1, 1, 0],
  ['cross-run', { intake: [row], cdn: [{ ...row, runId: 'b' }] }, 1, 0, 0],
  ['missing CDN', { intake: [row] }, 1, 0, 0],
  ['missing intake', { cdn: [row] }, 0, 1, 0],
  ['duplicate status', { intake: [{ ...row, status: 'duplicate' }], cdn: [row] }, 0, 1, 0],
  ['failed status', { intake: [row], cdn: [{ ...row, status: 'failed' }] }, 1, 0, 0],
  ['foreign school', { intake: [{ ...row, qid: 'Q41506' }], cdn: [row] }, 0, 1, 0],
  ['wrong SHA despite matching hash alias', { intake: [row], cdn: [{ ...row, sha256: 'c'.repeat(64), hash: row.sha256 }] }, 1, 0, 0],
  ['reuse subset', { intake: [row, row], cdn: [row], reuse: [row, row] }, 1, 1, 1],
  ['reuse alone', { reuse: [row] }, 0, 0, 0],
  ['missing directory', null, 0, 0, 0],
]) {
  test(`receipt matching: ${name}`, async () => {
    const dir = stages ? await fixture(stages) : join(await fixture({}), 'missing');
    const receipts = await readReceipts(dir, qid);
    const [item] = withReceipts(album, receipts).items;
    assert.equal(item.storageVerified, Boolean(storage));
    assert.equal(item.cdnVerified, Boolean(cdn));
    assert.equal(item.published, undefined);
    const summary = summarize(album, receipts);
    assert.equal(summary.reused, reused);
    assert.equal(summary.newIntake, storage - reused);
    assert.equal(summary.both, storage * cdn);
  });
}

test('ambiguous snapshots require explicit run selection', async () => {
  const dir = await fixture({ intake: [row, { ...row, runId: 'b' }], cdn: [row] });
  await assert.rejects(readReceipts(dir, qid), /E_AMBIGUOUS_RUN/);
  assert.equal(summarize(album, await readReceipts(dir, qid, 'b')).both, 0);
});
