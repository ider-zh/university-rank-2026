import { exact, schoolReader } from './school-projection.mjs';

export const base = '/data/school-stats/v1/';
export const examScales = { sat_erw: [200, 800], sat_math: [200, 800], sat_total: [400, 1600], act_composite: [1, 36] };
export const rates = ['admission','graduation_4','graduation_6','graduation_8','graduation_lt4_150','graduation_lt4_200'];
export const groups = ['students','majors'];
export const costs = ['annual_cost','net_price','tuition_in','tuition_out','room_board'];
export const teaching = ['retention_ft4','retention_pt4','retention_ft_lt4','retention_pt_lt4','student_faculty'];
const order = [...rates, ...Object.keys(examScales), ...groups, ...costs, ...teaching];
const positive = n => Number.isSafeInteger(n) && n > 0;
const decimal = (n, digits) => Number.isFinite(n) && n >= 0 && Number.isSafeInteger(Math.round(n * 10**digits))
  && Number(n.toFixed(digits)) === n;
const percent = n => decimal(n, 4) && n <= 100;
const languages = ['zh','en','ja'];
const letters = { zh: /\p{Script=Han}/u, en: /[a-z]/i, ja: /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u };
function label(s, language) {
  return typeof s === 'string' && s.length <= 120 && s.trim() === s && letters[language].test(s)
    && !/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}<>\x60]|(?:https?:|www\.|\[.*\]\(|\*\*|&#?\w+;|unitid|majornum|\.{3}$|…$)/iu.test(s);
}
function distribution({ denominator, items }) {
  if (!positive(denominator) || !Array.isArray(items) || !items.length || items.length > 80) return false;
  const field = items[0] && Object.hasOwn(items[0], 'count') ? 'count' : 'value';
  const maximum = field === 'count' ? denominator : 1000000;
  let total = 0, disclosed = false;
  const seen = new Set();
  for (const item of items) {
    if (!exact(item, ['label',field]) || !exact(item.label, languages)) return false;
    for (const lang of languages) {
      const text = item.label[lang];
      if (!label(text, lang)) return false;
      const key = lang + ':' + text.normalize('NFKC').toLowerCase().replace(/\s+/gu,' ');
      if (seen.has(key)) return false;
      seen.add(key);
    }
    const n = item[field];
    if (n === null) continue;
    if (field === 'count' ? !Number.isSafeInteger(n) || n < 0 : !percent(n)) return false;
    const quantity = field === 'count' ? n : Math.round(n * 10000);
    if (quantity > maximum - total) return false;
    total += quantity;
    disclosed = true;
  }
  return disclosed;
}
function validRow(row, id, now) {
  if (!row || row.school_qid !== id || row.reviewed !== true || !order.includes(row.kind)
    || !Number.isInteger(row.year) || row.year < 1900 || row.year > now) return false;
  const { kind, year, value, p25, p75 } = row;
  const fields = ['kind','year','school_qid','reviewed'];
  if (groups.includes(kind)) return exact(row, [...fields, 'denominator','items']) && distribution(row);
  const exam = Object.hasOwn(examScales, kind);
  if ((rates.includes(kind) || exam) && Object.hasOwn(row, 'n')) {
    if (!positive(row.n)) return false;
    fields.push('n');
  }
  if (exam) {
    const [low, high] = examScales[kind];
    return exact(row, [...fields,'p25','p75']) && Number.isInteger(p25) && Number.isInteger(p75)
      && low <= p25 && p25 <= p75 && p75 <= high;
  }
  if (!exact(row, [...fields,'value'])) return false;
  if (costs.includes(kind)) return decimal(value, 2);
  if (kind === 'student_faculty') return decimal(value, 4) && value > 0;
  const duration = { graduation_4: 4, graduation_6: 6, graduation_8: 8 }[kind] ?? (kind.startsWith('retention_') ? 1 : 0);
  return percent(value) && year + duration <= now;
}

// Validate the entire approved school snapshot, never merge two releases.
export function statsRows(data, id) {
  if (!exact(data, ['schema_version','publication','qid','school_verified','rows']) || data.schema_version !== 1
    || data.publication !== 'approved' || data.school_verified !== true || data.qid !== id
    || typeof id !== 'string' || !/^Q[1-9]\d{0,15}$/.test(id) || !Array.isArray(data.rows)
    || !data.rows.length || data.rows.length > 40) return [];
  const now = new Date().getUTCFullYear();
  if (!data.rows.every(row => validRow(row, id, now)) || new Set(data.rows.map(row => row.kind)).size !== data.rows.length) return [];
  return [...data.rows].sort((a,b) => order.indexOf(a.kind) - order.indexOf(b.kind));
}
const load = schoolReader(base);
export async function schoolStats(id) {
  return statsRows(await load(id), id);
}
