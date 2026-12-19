/** Read only the storage team's per-school snapshots. No network or writes. */
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

export const receiptRoot = process.env.CAMPUS_RECEIPTS ??
  '../campus-upload-receipts/reports/campus-storage-20261219';

async function readStage(directory, stage) {
  try {
    const body = await readFile(join(directory, stage + '.jsonl'), 'utf8');
    return body.trim().split(/\r?\n/).filter(Boolean).map(line => JSON.parse(line))
      .filter(row => row && (!row.stage || row.stage === stage));
  } catch (error) {
    if (error.code === 'ENOENT') return [];
    throw error;
  }
}

export async function readReceipts(directory, qid, runId) {
  if (!/^Q[1-9]\d*$/.test(qid)) throw new Error('E_RECEIPT_QID');
  const rows = await Promise.all(['intake', 'cdn', 'reuse'].map(stage => readStage(directory, stage)));
  // The producer atomically replaces each stage with a single run. Never join different snapshots.
  const batches = rows.slice(0, 2).map(stage => new Set(stage.filter(row => row.qid === qid)
    .map(row => row.runId).filter(id => typeof id === 'string' && id.trim())));
  const selected = runId ?? (batches[0].size ? [...batches[0]][0] : [...batches[1]][0]);
  if (!runId && batches.some(batch => batch.size > 1)) throw new Error('E_AMBIGUOUS_RUN');
  const [intake, cdn, reuse] = rows.map(stage => new Set(stage
    .filter(r => selected && r.runId === selected && r.status === 'success' && r.qid === qid &&
      /^[a-f0-9]{64}$/.test(r.sha256) && (!r.key || r.key === `${qid}/${r.sha256}.webp`))
    .map(r => r.sha256)));
  return { qid, runId: selected ?? null, intake, cdn, reuse };
}

export function verification(item, receipts) {
  const same = Boolean(receipts?.runId && receipts.qid === item.qid);
  const storageVerified = same && receipts.intake.has(item.sha256);
  const cdnVerified = same && receipts.cdn.has(item.sha256);
  return { storageVerified, cdnVerified, reused: storageVerified && receipts.reuse.has(item.sha256) };
}

export function withReceipts(album, receipts) {
  return { ...album, items: album.items.map(item => {
    const { storageVerified, cdnVerified } = verification(item, receipts);
    const missing = item.missing.filter(k =>
      !(k === 'storageVerified' && storageVerified || k === 'cdnVerified' && cdnVerified));
    return { ...item, storageVerified, cdnVerified, missing };
  }) };
}

export function summarize(album, receipts) {
  const items = [...new Map(album.items.map(i => [i.sha256, verification(i, receipts)])).values()];
  const intake = items.filter(i => i.storageVerified).length;
  const reused = items.filter(i => i.reused).length;
  return { qid: album.qid, runId: receipts.runId, intake, reused, newIntake: intake - reused,
    cdn: items.filter(i => i.cdnVerified).length,
    both: items.filter(i => i.storageVerified && i.cdnVerified).length };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  for (const file of process.argv.slice(2)) {
    const album = JSON.parse(await readFile(file, 'utf8'));
    const receipts = await readReceipts(join(receiptRoot, album.qid), album.qid, process.env.CAMPUS_RUN_ID);
    console.log(JSON.stringify(summarize(album, receipts)));
  }
}
