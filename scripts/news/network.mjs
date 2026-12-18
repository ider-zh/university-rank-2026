import { get } from 'node:https';
import { lookup } from 'node:dns';
import { BlockList, isIP } from 'node:net';
import { setTimeout as sleep } from 'node:timers/promises';

const forbidden = new BlockList();
for (const range of ['0/8', '10/8', '100.64/10', '127/8', '169.254/16', '172.16/12',
  '192.0.0/24', '192.0.2/24', '192.88.99/24', '192.168/16', '198.18/15', '198.51.100/24',
  '203.0.113/24', '224/3']) {
  const [prefix, bits] = range.split('/');
  forbidden.addSubnet((prefix + '.0.0.0').split('.').slice(0, 4).join('.'), +bits);
}
export const publicIP = ip => isIP(ip) === 4 && !forbidden.check(ip);

export function safeURL(value, base) {
  if (typeof value !== 'string' || !value || value.length > 2048 || /[\x00-\x20\\]/.test(value)
    || !URL.canParse(value, base)) return;
  const u = new URL(value, base);
  if (u.protocol !== 'https:' || u.port || u.username || u.password || isIP(u.hostname)
    || !/^[\w.-]+\.[a-z]{2,}$/.test(u.hostname) || /\.(localhost|internal|local|home|lan|test)$/.test(u.hostname)
    || /%(?:2e|2f|5c|00|25)/i.test(u.pathname)) return;
  u.hash = '';
  return u;
}

// Validate the actual address used by TLS, without a separate lookup at connection time.
function resolve(host, options, callback) {
  lookup(host, { family: 4, all: true }, (err, addresses) => {
    if (err || !addresses.length || addresses.some(a => !publicIP(a.address))) {
      return callback(err || Error('Non-public DNS address'));
    }
    callback(null, addresses[0].address, 4);
  });
}

async function request(url) {
  const res = await new Promise((ok, fail) => get(url, {
    agent: false, family: 4, lookup: resolve, signal: AbortSignal.timeout(8000),
    headers: { 'User-Agent': 'UniversityRankNews/1.0', 'Accept-Encoding': 'identity' },
  }, ok).on('error', fail));
  if (res.statusCode !== 200) {
    res.destroy();
    const retry = res.headers['retry-after'];
    const delay = /^\d+$/.test(retry) ? Number(retry) * 1000 : Date.parse(retry) - Date.now();
    throw Object.assign(Error('HTTP ' + res.statusCode), {
      status: res.statusCode, location: res.headers.location, retryAfterMs: Math.max(0, delay || 0),
    });
  }
  const chunks = [];
  let bytes = 0;
  for await (const chunk of res) {
    bytes += chunk.length;
    if (bytes > 3 * 1024 ** 2) throw Error('News response too large');
    chunks.push(chunk);
  }
  const body = Buffer.concat(chunks).toString();
  if (!body || /\x00/.test(body)) throw Error('Invalid response');
  if (/<title[^>]*>\s*(Just a moment|Access denied|Attention Required|Robot Check)/i.test(body)) {
    throw Object.assign(Error('Restricted'), { status: 403 });
  }
  return body;
}

export function downloader(state, budget = 14) {
  return async url => {
    const u = safeURL(url);
    if (!u) throw Error('Unsafe URL');
    const cached = state.cached(url);
    if (cached !== undefined) return cached;
    if (--budget < 0) throw Error('Request budget exhausted');
    await sleep(state.reserve(u.hostname, Date.now()));
    let body;
    try {
      body = await request(u);
    } catch (error) {
      // Only a validated homepage redirect can be handled by discovery.
      if (!error.location) state.remember(url, null, error);
      throw error;
    }
    state.remember(url, body);
    return body;
  };
}

