import { readFile } from 'node:fs/promises';

const origin = 'https://api.unirank.net';
const operations = '/api/v1/operations';
const socialStatus = '/api/v1/status/social-media';
const monitor = [operations, socialStatus];
const privateHeaders = { 'cache-control': 'private, no-store', 'x-robots-tag': 'noindex, nofollow' };
// Match the raw target before constructing an upstream URL. Only the two
// query parameters used by the frontend are accepted, with encoding intact.
const reads = [
  /^\/api\/v1\/universities\/Q[1-9]\d{0,14}\/(?:social|videos|video-series\/[\w:-]{1,128})$/,
  /^\/api\/v1\/site(?:\/[a-f0-9]{64}\/(?!.*\.\.)[\w./-]+)?$/,
  /^\/api\/v1\/schools\/Q[1-9]\d{0,14}\/news(?:\?cursor=(?:[\w.+*-]|%[\da-fA-F]{2}){1,2048})?$/,
  /^\/api\/v1\/universities\/Q[1-9]\d{0,14}\/profile(?:\?release=[A-Za-z0-9][\w.-]{0,63})?$/,
  /^\/api\/campus\/v1\/updates\/Q[1-9]\d{0,14}$/,
  /^\/api\/v1\/geo\/province$/,
];
const responseHeaders = ['content-type', 'cache-control', 'etag', 'last-modified',
  'x-profile-fallback', 'x-robots-tag', 'x-content-type-options', 'allow', 'retry-after'];

export async function readPreviewApi(req, res, next) {
  if (!req.url.startsWith('/api/')) return next();
  const policy = monitor.includes(req.url.split('?')[0]) ? privateHeaders : {};
  if (!monitor.includes(req.url) && !reads.some(route => route.test(req.url))) {
    return res.writeHead(404, { 'cache-control': 'no-store', ...policy }).end();
  }
  if (!['GET', 'HEAD'].includes(req.method)) {
    return res.writeHead(405, { Allow: 'GET, HEAD', ...policy }).end();
  }
  // Never forward browser cookies, authorization, host or IP/geo headers.
  const headers = {};
  for (const key of ['if-none-match', 'if-modified-since']) {
    if (req.headers[key]) headers[key] = req.headers[key];
  }
  try {
    const response = await fetch(origin + req.url, {
      method: req.method, headers, redirect: 'error', signal: AbortSignal.timeout(7500),
    });
    const outgoing = {};
    for (const key of responseHeaders) {
      if (response.headers.has(key)) outgoing[key] = response.headers.get(key);
    }
    const body = response.body ? Buffer.from(await response.arrayBuffer()) : undefined;
    res.writeHead(response.status, { ...outgoing, ...policy }).end(body);
  } catch (error) {
    res.writeHead(error.name === 'TimeoutError' ? 504 : 502, { 'cache-control': 'no-store', ...policy }).end();
  }
}

export function previewApi(root) {
  return {
    name: 'unirank-preview-api',
    configureServer(server) {
      server.middlewares.use(schoolRoute);
      server.middlewares.use(readPreviewApi);
      // Public files bypass Vite transforms. Keep the production panel intact
      // and mirror its extensionless URL on the development server.
      server.middlewares.use(async (req, res, next) => {
        const path = req.url.split('?')[0];
        if (path !== '/system/panel.js' || !['GET', 'HEAD'].includes(req.method)) return statusRoute(req, res, next);
        try {
          const panel = await readFile(new URL('public/system/panel.js', root), 'utf8');
          res.writeHead(200, { 'Content-Type': 'text/javascript; charset=utf-8', 'Cache-Control': 'no-store' });
          res.end(panel.replaceAll(origin + operations, operations).replaceAll(origin + socialStatus, socialStatus));
        } catch (error) {
          next(error);
        }
      });
    },
  };
}

export function schoolRoute(req, _res, next) {
  req.url = req.url.replace(/^(\/(?:zh|ja|en)\/university\/)Q[1-9]\d*\/?(?=\?|$)/, '$1');
  next();
}

export function statusRoute(req, res, next) {
  const path = req.url.split('?')[0];
  if (path === '/system/status' || path === '/system/status.html') {
    if (!['GET', 'HEAD'].includes(req.method)) return res.writeHead(405, { Allow: 'GET, HEAD', ...privateHeaders }).end();
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Robots-Tag', 'noindex, nofollow');
    req.url = '/system/status.html';
  }
  next();
}
