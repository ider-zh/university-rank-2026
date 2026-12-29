// Headless-browser acceptance: hydrate each sampled school page, save the
// rendered DOM, a full-page screenshot and the gallery image list with
// decoded dimensions. Uses the locally installed Chrome via puppeteer-core.
import { writeFile, mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import { loadBrowser } from './frontend-dev.mjs';

const { default: puppeteer } = await loadBrowser();

const BASE = process.argv[2] || 'http://127.0.0.1:4422';
const OUT = process.argv[3] || '.';
const QIDS = (process.argv[4] || 'Q13371,Q34433,Q41506,Q16952,Q16955').split(',');
const CHROME = process.argv[5] || process.env.CHROME_PATH;
if (!CHROME) throw new Error('Provide a Chrome executable path');
await mkdir(OUT, { recursive: true });

const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  args: ['--disable-gpu', '--window-size=1440,2400'],
  defaultViewport: { width: 1440, height: 2400 },
});

const report = { base: BASE, probedAt: new Date().toISOString(), schools: [] };

for (const qid of QIDS) {
  const page = await browser.newPage();
  const url = `${BASE}/zh/university/${qid}/`;
  const school = { qid, url, status: null, galleryImages: 0, decoded: 0, srcs: [], errors: [] };
  try {
    const res = await page.goto(url, { waitUntil: 'networkidle2', timeout: 30000 });
    school.status = res?.status();
    try {
      await page.waitForSelector(`img[src*="/${qid}/"]`, { timeout: 10000 });
    } catch {
      // leave galleryImages = 0 and record
    }
    await new Promise(r => setTimeout(r, 1500));
    const info = await page.evaluate((q) => Array.from(document.querySelectorAll(`img[src*="/${q}/"]`))
      .filter(i => /campus\/|unirank-campus\//.test(i.getAttribute('src') || ''))
      .map(i => ({ src: i.getAttribute('src'), complete: i.complete, w: i.naturalWidth, h: i.naturalHeight })), qid);
    school.srcs = info;
    school.galleryImages = info.length;
    school.decoded = info.filter(i => i.complete && i.w > 0).length;
    const dom = await page.content();
    await writeFile(join(OUT, `${qid}-zh.dom.html`), dom, 'utf8');
    await page.screenshot({ path: join(OUT, `${qid}-zh.png`), fullPage: true });
  } catch (err) {
    school.errors.push(String(err.message || err));
  }
  report.schools.push(school);
  console.log(`${qid}: status=${school.status} gallery=${school.galleryImages} decoded=${school.decoded}`);
  await page.close();
}

await browser.close();
await writeFile(join(OUT, 'browser-dom-report.json'), JSON.stringify(report, null, 2) + '\n');
console.log('done');
