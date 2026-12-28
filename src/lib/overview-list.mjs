// Some older overview paragraphs flattened a whole list onto one line.
// Only accept repeated, explicit bullets. Never interpret the content as HTML.
export function overviewList(text) {
  if (!/^\s*\*\s+/.test(text)) return;
  const parts = text.trim().split(/(?:^|\s+)\*\s+/u).slice(1);
  if (parts.length < 2 || parts.some(part => part.includes('*') || !/\p{L}/u.test(part))) return;
  return parts;
}
