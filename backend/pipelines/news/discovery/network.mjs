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
  if (/<title[^>]*>\s*(Just a moment|Access denied|Attention Required|Robot Check|Pardon Our Interruption)/i.test(body)) {
    throw Object.assign(Error('Restricted'), { status: 403 });
  }
  return body;
}

// Conservative handling of public robots rules for dynamically discovered paths.
// Do not turn arbitrary server strings into regular expressions.
export function crawlRules(body, path) {
  let applies = false, directives = false, delay = 1200;
  for (const raw of body.split(/\r?\n/)) {
    const line = raw.split('#')[0].trim();
    const index = line.indexOf(':');
    if (index < 1) continue;
    const key = line.slice(0, index).toLowerCase();
    const value = line.slice(index + 1).trim();
    if (key === 'user-agent') {
      if (directives) applies = false;
      applies ||= value === '*' || /^universityranknews$/i.test(value);
      directives = false;
    } else {
      directives = true;
      if (!applies) continue;
      if (key === 'crawl-delay' && Number(value) > 0) delay = Math.max(delay, Number(value) * 1000);
      if (key !== 'disallow' || !value) continue;
      const exact = value.endsWith('$');
      const parts = value.replace(/\$$/, '').split('*');
      if (!path.startsWith(parts[0])) continue;
      let pos = parts[0].length;
      for (const part of parts.slice(1)) {
        const at = path.indexOf(part, pos);
        if (at < 0) { pos = -1; break; }
        pos = at + part.length;
      }
      if (pos >= 0 && (!exact || pos === path.length || (parts.length > 1 && path.endsWith(parts.at(-1))))) {
        throw Object.assign(Error('Disallowed by robots.txt'), { status: 403 });
      }
    }
  }
  if (delay > 10000) throw Error('Crawl delay exceeds budget');
  return delay;
}

// Only bounded labels go to state and logs. Never record URLs, headers or remote messages.
export function failureCode(error) {
  if (error.category) return error.category;
  if (error.message === 'Disallowed by robots.txt') return 'robots-denied';
  if (error.message === 'Crawl delay exceeds budget') return 'robots-delay';
  if (error.message === 'Host in backoff') return 'host-backoff';
  if (error.message === 'Request budget exhausted') return 'request-budget';
  if (error.message === 'Non-public DNS address') return 'dns-blocked';
  if (error.message === 'Unsafe URL') return 'unsafe-url';
  if (error.message === 'Homepage redirect limit') return 'redirect-limit';
  if (error.message === 'News response too large') return 'response-limit';
  if (error.message === 'Invalid response') return 'invalid-response';
  if (error.message === 'Restricted') return 'restricted';
  if (error.status >= 300 && error.status <= 599) return 'http-' + error.status;
  if (error.name === 'AbortError' || error.code === 'ETIMEDOUT') return 'network-timeout';
  if (['ENOTFOUND','EAI_AGAIN','ECONNRESET','ECONNREFUSED','EHOSTUNREACH'].includes(error.code))
    return error.code.toLowerCase();
  if (/TLS|CERT|SSL/.test(error.code)) return 'tls';
  if (/^Backoff/.test(error.message)) return 'cache-backoff';
  return 'parse-or-request';
}

export function downloader(state, budget = 14) {
  async function load(url, delay = 1200) {
    const u = safeURL(url);
    if (!u) throw Error('Unsafe URL');
    const cached = state.cached(url);
    if (cached !== undefined) return cached;
    if (--budget < 0) throw Error('Request budget exhausted');
    await sleep(state.reserve(u.hostname, Date.now(), delay));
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
  }
  async function robots(u) {
    const file = new URL('/robots.txt', u);
    try {
      return await load(file.href);
    } catch (error) {
      if (error.status === 404) return '';
      const next = safeURL(error.location, file);
      if (next && [301, 302, 307, 308].includes(error.status) && !next.search && next.pathname === file.pathname
        && next.hostname.replace(/^www\./, '') === u.hostname.replace(/^www\./, '')) return load(next.href);
      throw error;
    }
  }
  load.discovered = async url => {
    const u = safeURL(url);
    if (!u) throw Error('Unsafe URL');
    let rules;
    try { rules = await robots(u); }
    catch (error) {
      throw Object.assign(Error('Robots check failed'), { status: error.status,
        retryAfterMs: error.retryAfterMs, category: 'robots-' + failureCode(error) });
    }
    if (u.pathname === '/robots.txt') return rules;
    return load(url, crawlRules(rules, decodeURIComponent(u.pathname)));
  };
  return load;
}
