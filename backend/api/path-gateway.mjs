import {readFile} from 'node:fs';
import http from 'node:http';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { isTrustedPeer } from './province.mjs';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '127.0.0.1';
const NEWS_UPSTREAM = process.env.NEWS_UPSTREAM || 'http://unirank-news-api:8787';
const PROFILE_UPSTREAM = process.env.PROFILE_UPSTREAM || 'http://unirank-profile-api:8788';

const HOP_BY_HOP = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
]);

const routes = [
  [/^\/api\/v1\/site(?:\/[\w.-]+)*$/, 'site'],
  [/^\/api\/v1\/universities\/Q[1-9]\d*\/profile$/, 'profile'],
  [/^\/api\/v1\/universities\/Q[1-9]\d{0,14}\/(?:social|videos|video-series\/[\w:-]{1,128})$/, 'social'],
  [/^\/api\/v1\/status\/social-media$/, 'social'],
  [/^\/api\/v1\/geo\/province$/, 'profile'],
  [/^\/api\/v1\/schools\/Q[1-9]\d*\/news$/, 'news'],
  [/^\/api\/v1\/operations$/, 'status'],
];

function sendJson(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

export function gateway({
  news = NEWS_UPSTREAM,
  profile = PROFILE_UPSTREAM,
  social,
  origins = process.env.API_ORIGINS || '',
  status = process.env.STATUS_UPSTREAM || 'http://unirank-status-v1:8080',
  campus = process.env.CAMPUS_UPDATES_DIR || '/campus',
  trustedPeers = (process.env.GATEWAY_TRUSTED_PROXIES || '').split(',').map(s => s.trim()).filter(Boolean),
} = {}) {
  const upstreams = { news, profile, status, site: profile, social: profile };
  const allowed = new Set(origins.split(',').map(value => value.trim()).filter(Boolean));
  return http.createServer((req, res) => {
    const pathname = req.url.split('?')[0];
    const route = routes.find(([pattern]) => pattern.test(pathname))?.[1];
    const restricted = route === 'status' || route === 'social';
    if (restricted) {
      res.setHeader('X-Robots-Tag', 'noindex, nofollow');
      res.setHeader('Cache-Control', 'private, no-store');
    }
    if (!req.url.startsWith('/') || req.url.startsWith('//') || req.url.includes('\\')) {
      return sendJson(res, 400, {error:'bad_request'});
    }
    const album = /^\/api\/campus\/v1\/updates\/(Q[1-9]\d{0,14})$/.exec(pathname);
    if (!album && !route) return sendJson(res, 404, { error: 'not_found' });
    if (album) {
      res.setHeader('Access-Control-Allow-Origin', '*');
      res.setHeader('Cache-Control', 'no-store');
    }
    if (route === 'site') {
      res.setHeader('Cache-Control', 'private, no-store');
      if (pathname.split('/').some(part => part === '.' || part === '..')) return sendJson(res, 404, { error: 'not_found' });
    }
    if (route === 'social' && pathname !== req.url) return sendJson(res, 400, { error: 'invalid_request' });
    const preflight = route === 'profile' || route === 'site';
    if (!['GET','HEAD'].includes(req.method) && !(preflight && req.method === 'OPTIONS')) {
      res.setHeader('Allow', preflight ? 'GET, HEAD, OPTIONS' : 'GET, HEAD');
      return sendJson(res, 405, { error: album ? 'method' : 'method_not_allowed' });
    }
    if (route === 'social' && social) {
      res.setHeader('Vary', 'Origin');
      res.setHeader('X-Content-Type-Options', 'nosniff');
      res.setHeader('Referrer-Policy', 'no-referrer');
      if (allowed.has(req.headers.origin)) res.setHeader('Access-Control-Allow-Origin', req.headers.origin);
      return social(req, res, (status, body) => sendJson(res, status, body));
    }
    if (album) {
      return readFile(join(campus, album[1] + '.json'), 'utf8', (err, data) => {
        if (err) return sendJson(res, err.code === 'ENOENT' ? 404 : 503, { error: 'unavailable' });
        res.writeHead(200, {'Content-Type':'application/json; charset=utf-8','X-Content-Type-Options':'nosniff'});
        res.end(data);
      });
    }

    const headers = {};
    for (const key of ['origin', 'if-none-match']) {
      if (req.headers[key]) headers[key] = req.headers[key];
    }
    if (route === 'profile' && isTrustedPeer(req.socket.remoteAddress, trustedPeers)) {
      for (const key of ['cf-ipcountry', 'cf-region-code']) {
        if (req.headers[key]) headers[key] = req.headers[key];
      }
    }
    const target = new URL(req.url, upstreams[route]);
    const upstream = http.request(target, { method: req.method, headers, timeout: 10000 }, response => {
      const outgoing = {};
      for (const [key, value] of Object.entries(response.headers)) {
        if (HOP_BY_HOP.has(key)) continue;
        // Node normalizes upstream names to lowercase. Keep the gateway's status policy at every cache.
        if (restricted && (res.hasHeader(key) || key.endsWith('-cache-control')
            || key === 'surrogate-control' || key === 'expires')) continue;
        outgoing[key] = value;
      }
      res.writeHead(response.statusCode, outgoing);
      response.on('error', () => res.destroy());
      response.pipe(res);
    });
    upstream.on('timeout', () => upstream.destroy(Object.assign(Error('timeout'), {code:'ETIMEDOUT'})));
    upstream.on('error', error => {
      if (res.headersSent) return res.destroy();
      sendJson(res, error.code === 'ETIMEDOUT' ? 504 : 502, {error:'upstream_unavailable'});
    });
    res.on('close', () => upstream.destroy());
    upstream.end();
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const root = process.env.UNIRANK_SOCIAL_ROOT;
  const social = root ? (await import('./social.mjs')).socialHandler(root) : undefined;
  gateway({ social }).listen(PORT, HOST);
}
