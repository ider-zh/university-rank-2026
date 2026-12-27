// Bare digits, even 1959 or 2091 (tie), are ranks. Move only explicit dates.
const rankToken = /^(?:并列\s*|=)?\d+(?:\s*[-–—]\s*\d+)?[=+]?\s*(?:名|\(tie\))?$/i;
const suffix = /^(.+?)\s*(?:（([^（）]+)）|\(([^()]+)\))$/;
const prefix = /^((?:19|20)\d{2})年\s*(.+)$/;
const edition = /^((?:19|20)\d{2})(?:[-–/](\d{2}|\d{4}))?年?$/;

export function externalRank({ rank, year }) {
  const original = { rank, year: year || null };
  const text = rank.trim();
  const tail = text.match(suffix);
  const head = text.match(prefix);
  const date = tail?.[2] ?? tail?.[3] ?? head?.[1];
  const value = tail?.[1] ?? head?.[2];
  const match = date?.match(edition);
  if (!match || !rankToken.test(value)) return original;
  // Consecutive editions stay together. Never select a year out of a list.
  if (match[2] && String(+match[1] + 1).slice(-match[2].length) !== match[2]) return original;
  const explicit = date.replace(/年$/, '');
  if (year && year !== explicit) return original;
  return { rank: value, year: explicit };
}
