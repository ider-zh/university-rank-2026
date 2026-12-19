import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { openStore } from './store.mjs';

const origins = new Set([
  'https://www.unirank.net', 'https://unirank.net', 'https://university-rank-2026.pages.dev',
  ...(process.env.NEWS_ORIGINS || '').split(',').filter(Boolean),
]);

export function newsServer(store) {
  return createServer((req, res) => {
    res.setHeader('Vary', 'Origin');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    if (origins.has(req.headers.origin)) res.setHeader('Access-Control-Allow-Origin', req.headers.origin);
    function send(code, body) {
      res.writeHead(code, {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': code === 200 ? 'public, max-age=60, stale-if-error=86400' : 'no-store',
      });
      res.end(JSON.stringify(body));
    }
    const id = /^\/api\/v1\/schools\/(Q[1-9]\d*)\/news$/.exec(req.url.split('?')[0])?.[1];
    if (!store.has(id)) return send(404, { error: 'not_found' });
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      res.setHeader('Allow', 'GET, HEAD');
      return send(405, { error: 'method_not_allowed' });
    }
    try {
      send(200, store.list(id));
    } catch {
      send(503, { error: 'unavailable' });
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const store = openStore();
  const server = newsServer(store);
  server.listen(Number(process.env.PORT || 8787), process.env.HOST || '127.0.0.1');
  process.on('SIGTERM', () => server.close(() => store.close()));
}
