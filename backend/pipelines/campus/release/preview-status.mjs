import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { receiptRoot, readReceipts, summarize, withReceipts } from './receipts.mjs';
import { validateAlbum } from './interface.mjs';

// Separate QA checklist. Never copied to public/ or the default build.
export async function previewStatus(outDir) {
  const verified = 'archives/campus-verification';
  await mkdir(verified, { recursive: true });
  const rows = [];
  const pilot = JSON.parse(await readFile(new URL('../collection/pilot.json', import.meta.url)));
  const files = new Set(await readdir('archives/campus-v1'));
  for (const [qid, label] of Object.entries(pilot)) {
    const name = qid + '.json';
    if (!files.has(name)) {
      rows.push(`<tr><th>${label}</th><td colspan="5">未接入</td></tr>`);
      continue;
    }
    const file = join('archives/campus-v1', name);
    const source = validateAlbum(JSON.parse(await readFile(file)), file);
    const receipts = await readReceipts(join(receiptRoot, source.qid), source.qid, process.env.CAMPUS_RUN_ID);
    const album = withReceipts(source, receipts);
    await writeFile(join(verified, name), JSON.stringify(album, null, 2) + '\n');
    const { both, reused } = summarize(album, receipts);
    const pending = [
      ['校属审核', item => item.affiliationVerified !== true],
      ['审核人', item => !item.reviewer],
      ['审核时间', item => !item.reviewedAt],
      ['存储核验', item => !item.storageVerified],
      ['CDN 核验', item => !item.cdnVerified],
    ].filter(([, test]) => album.items.some(test)).map(([label]) => label);
    const school = album.schoolName.replaceAll('&', '&amp;').replaceAll('<', '&lt;');
    rows.push(`<tr><th><a href="/zh/university/?id=${album.qid}">${school}</a></th>
      <td>${album.count}</td><td>${both}</td><td>${reused}</td><td>${pending.join('、')}</td><td>待授权</td></tr>`);
  }
  await writeFile(join(outDir, 'campus-qa.html'), `<!doctype html><html lang="zh"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>校园相册验收</title>
    <style>body{font:16px/1.7 system-ui;color:#192c3c;margin:5%}table{width:100%;border-collapse:collapse}
    th,td{padding:1rem;text-align:left;border-bottom:1px solid #d5d8d9}thead{background:#edf2ef}a{color:#8f302b}
    div{overflow:auto}td{min-width:6em}</style><h1>校园相册 · 本地验收</h1>
    <div><table><thead><tr><th>院校</th><th>清单</th><th>双回执</th><th>复用</th><th>待补齐</th><th>发布</th></tr></thead>
    <tbody>${rows.join('')}</tbody></table></div></html>`);
}
