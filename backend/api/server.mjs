import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { ProfileStore, normalizeIfNoneMatch } from './profiles/store.mjs';
import { provinceResponse } from './province.mjs';
import { siteHandler } from './site.mjs';
import { socialHandler } from './social.mjs';

const DEFAULT_ORIGINS = new Set([
  'https://www.unirank.net',
  'https://unirank.net',
  'https://university-rank-2026.pages.dev',
]);

function allowedOrigin(origin, configured) {
  if (!origin) return null;
  if (DEFAULT_ORIGINS.has(origin) || configured.has(origin)) return origin;
  return null;
}

export function createApiServer(options = {}) {
  const profiles = options.profiles || new ProfileStore(options.profile || {});
  const geo = options.geo || {};
  const site = siteHandler(options.siteRoot ?? process.env.UNIRANK_SITE_ROOT, options.isolated);
  const social = socialHandler(options.socialRoot ?? process.env.UNIRANK_SOCIAL_ROOT, options.isolated);
  const configuredOrigins = new Set(
    (options.origins || process.env.API_ORIGINS || '').split(',').map((value) => value.trim()).filter(Boolean),
  );

  return createServer((req, res) => {
    const origin = allowedOrigin(req.headers.origin, configuredOrigins);
    res.setHeader('Vary', 'Origin');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    if (origin) res.setHeader('Access-Control-Allow-Origin', origin);

    function sendJson(status, body, headers = {}) {
      if (res.headersSent) return;
      res.writeHead(status, {
        'Content-Type': 'application/json; charset=utf-8',
        ...headers,
      });
      if (req.method !== 'HEAD') res.end(JSON.stringify(body));
      else res.end();
    }

    if (/^\/api\/v1\/(?:status\/social-media|universities\/[^/]+\/(?:social|videos|video-series))(?:[/?]|$)/.test(req.url)) {
      return social(req, res, sendJson);
    }

    if (req.method === 'OPTIONS') {
      res.setHeader('Access-Control-Allow-Methods', 'GET, HEAD, OPTIONS');
      res.setHeader('Access-Control-Allow-Headers', 'If-None-Match, Content-Type');
      res.setHeader('Access-Control-Max-Age', '600');
      return sendJson(204, {});
    }

    if (/^\/api\/v1\/site(?:[/?]|$)/.test(req.url)) return site(req, res, sendJson);

    let url;
    try {
      url = new URL(req.url, 'http://localhost');
    } catch {
      return sendJson(400, { error: 'invalid_request' }, { 'Cache-Control': 'no-store' });
    }

    const pathname = url.pathname;
    const profileMatch = /^\/api\/v1\/universities\/(Q[1-9]\d*)\/profile$/.exec(pathname);

    if (profileMatch) {
      if (req.method !== 'GET' && req.method !== 'HEAD') {
        res.setHeader('Allow', 'GET, HEAD');
        return sendJson(405, { error: 'method_not_allowed' }, { 'Cache-Control': 'no-store' });
      }

      let release;
      try {
        release = url.searchParams.get('release') || undefined;
      } catch {
        release = undefined;
      }

      const result = profiles.get(profileMatch[1], { release });
      if (result.status !== 200) {
        return sendJson(result.status, { error: result.code }, { 'Cache-Control': 'no-store' });
      }

      const headers = {
        ETag: result.etag,
        'Cache-Control': 'public, max-age=60, stale-if-error=86400',
      };
      if (result.fallback) headers['X-Profile-Fallback'] = result.fallback;

      const ifNoneMatch = normalizeIfNoneMatch(req.headers['if-none-match']);
      if (ifNoneMatch && (ifNoneMatch === result.etag || ifNoneMatch === result.etag.replace(/^"|"$/g, ''))) {
        return sendJson(304, {}, headers);
      }
      return sendJson(200, result.body, headers);
    }

    if (pathname === '/api/v1/geo/province') {
      if (req.method !== 'GET' && req.method !== 'HEAD') {
        res.setHeader('Allow', 'GET, HEAD');
        return sendJson(405, { error: 'method_not_allowed' }, { 'Cache-Control': 'no-store' });
      }
      const trustedProxies = geo.trustedProxies
        || (process.env.GEO_TRUSTED_PROXIES || '').split(',').map((value) => value.trim()).filter(Boolean);
      const gatewayRewriteVerified = geo.gatewayRewriteVerified
        ?? /^(1|true|yes)$/i.test(process.env.GEO_GATEWAY_REWRITES_PROVINCE || '');
      const body = provinceResponse(req.headers, {
        remoteAddress: req.socket.remoteAddress,
        trustedProxies,
        customHeader: geo.customHeader,
        gatewayRewriteVerified,
      });
      return sendJson(200, body, {
        // Geo result is request-specific and must not be shared by caches. No
        // IP address or forwarding chain is logged or copied into the body.
        'Cache-Control': 'no-store',
      });
    }

    return sendJson(404, { error: 'not_found' }, { 'Cache-Control': 'no-store' });
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const server = createApiServer();
  const port = Number(process.env.PROFILE_API_PORT || process.env.PORT || 8788);
  const host = process.env.HOST || '127.0.0.1';
  server.listen(port, host, () => {
    // Do not log request URLs, QIDs are public but socket addresses are not.
    console.log(`profile api listening on ${host}:${port}`);
  });
  process.on('SIGTERM', () => server.close());
}
