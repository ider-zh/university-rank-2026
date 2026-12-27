export const limit = 128 * 1024;
const qid = /^Q[1-9][0-9]{0,15}$/;
const digest = /^[0-9a-f]{64}$/;
const object = v => !!v && typeof v === 'object' && !Array.isArray(v);
export const exact = (v, keys) => object(v) && Object.keys(v).length === keys.length && keys.every(k => Object.hasOwn(v, k));
const matches = (v, pattern) => typeof v === 'string' && pattern.test(v);

// JSON.parse checks syntax but keeps only the last duplicate property. Scan
// complete string tokens in validated JSON, decoding escapes for key equality.
export function parseProjection(bytes) {
  if (bytes.byteLength > limit) throw new SyntaxError('Oversized projection');
  const source = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  const value = JSON.parse(source);
  const stack = [];
  for (const [token] of source.matchAll(/[{}]|"(?:[^"\\]|\\.)*"\s*:?/g)) {
    if (token === '{') stack.push(new Set());
    else if (token === '}') stack.pop();
    else if (token.endsWith(':')) {
      const key = JSON.parse(token.slice(0, -1));
      const keys = stack[stack.length - 1];
      if (keys.has(key)) throw new SyntaxError('Repeated property');
      keys.add(key);
    }
  }
  return value;
}

export function validIndex(index) {
  return exact(index, ['schema_version','by_qid']) && index.schema_version === 1 && object(index.by_qid)
    && Object.entries(index.by_qid).every(([id, hash]) => qid.test(id) && matches(hash, digest));
}

async function read(base, name, expectedHash) {
  const response = await fetch(base + name, {
    signal: AbortSignal.timeout(8000), credentials: 'omit', redirect: 'error', cache: 'no-store',
  });
  if (!response.ok || !/^application\/json(?:;|$)/i.test(response.headers.get('content-type') || '')
    || Number(response.headers.get('content-length')) > limit) return null;
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength > limit) return null;
  if (expectedHash) {
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    const hex = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
    if (hex !== expectedHash) return null;
  }
  return parseProjection(bytes);
}

// One snapshot per document and projection. Failed requests are shared too.
// A reload reads the current index even after a withdrawal.
export function schoolReader(base) {
  let index;
  const requests = new Map();
  return async id => {
    if (!matches(id, qid)) return null;
    index ??= read(base, 'index.json', undefined).then(value => validIndex(value) ? value.by_qid : {}).catch(() => ({}));
    const hash = (await index)[id];
    if (!hash) return null;
    if (!requests.has(id)) {
      requests.set(id, read(base, id + '-' + hash + '.json', hash).catch(() => null));
    }
    return requests.get(id);
  };
}
