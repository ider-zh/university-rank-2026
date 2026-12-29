// Pins authorize an exact release, school, image, work, author, license and URL.
// No candidate identifiers or unapproved targets are embedded in the bundle.
const approved = new Set([
  "2c718aefd5e395cf81ac7c82948dd0184ac8ebb248810a3b21fc0b400209ab60",
  "168a69efbc228b64f78c2c4b1243426f461fa63121f3afa56e6b828b40076084"
]);

export async function originalFor(delta, photo) {
  const [credit] = photo.credits;
  const extra = credit?.originalPhoto;
  if (!extra || photo.credits.length !== 1 || !globalThis.crypto?.subtle) return;
  const { pageid, url } = extra;
  if (!Number.isSafeInteger(pageid) || pageid <= 0 || typeof url !== 'string') return;
  const match = /^https:\/\/www\.flickr\.com\/photos\/[A-Za-z0-9_@-]+\/([1-9]\d*)\/?$/.exec(url);
  if (!match || match[0] !== url || new URL(url).href !== url) return;
  const rows = delta.photos.filter(p => p?.hash === photo.hash);
  if (rows.length !== 1 || rows[0].credits?.[0] !== credit) return;
  for (const obj of [rows[0], credit]) {
    if (Object.hasOwn(obj, 'pageid') && obj.pageid !== pageid && obj.pageid !== String(pageid)) return;
  }
  const fields = ['original-photo-v1', delta.release, delta.id, photo.hash, pageid,
    credit.title, credit.source, credit.author, credit.license, credit.licenseUrl, match[1], url];
  const input = new TextEncoder().encode(JSON.stringify(fields));
  try {
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', input));
    const pin = Array.from(digest, b => b.toString(16).padStart(2, '0')).join('');
    if (approved.has(pin)) return url;
  } catch { /* The existing credit remains available. */ }
}
