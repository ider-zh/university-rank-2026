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
    const separator = req.url.indexOf('?');
    const query = new URLSearchParams(separator < 0 ? '' : req.url.slice(separator + 1));
    const cursors = query.getAll('cursor');
    function send(code, body) {
      res.writeHead(code, {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': code === 200 && !cursors.length ? 'public, max-age=60, stale-if-error=86400' : 'no-store',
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
      const page = cursors.length > 1 ? null : store.list(id, cursors[0]);
      if (!page) return send(400, { error: 'invalid_cursor' });
      send(200, page);
    } catch {
      send(503, { error: 'unavailable' });
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (!process.env.NEWS_DB) throw new Error('NEWS_DB is required');
  const store = openStore(process.env.NEWS_DB, undefined, { readOnly: true });
  const server = newsServer(store);
  server.listen(Number(process.env.PORT || 8787), process.env.HOST || '127.0.0.1');
  process.on('SIGTERM', () => server.close(() => store.close()));
}
