import { siteSnapshots, digest } from './site-snapshot.mjs';

const endpoint = /^\/api\/v1\/site(?:\/([a-f0-9]{64})\/([\w./-]+))?$/;
const errors = { 400: 'invalid_request', 404: 'not_found', 409: 'version_changed', 503: 'unavailable' };

export function siteHandler(root, isolated = process.env.UNIRANK_ISOLATED_TEST === '1') {
  const query = root && siteSnapshots(root, isolated);
  return async function site(req, res, sendJson) {
    res.setHeader('Cache-Control', 'private, no-store');
    res.setHeader('Access-Control-Expose-Headers', 'ETag');
    const fail = status => sendJson(status, { error: errors[status] });
    if (!['GET', 'HEAD'].includes(req.method)) {
      res.setHeader('Allow', 'GET, HEAD, OPTIONS');
      return sendJson(405, { error: 'method_not_allowed' });
    }
    const [path, search, extra] = req.url.split('?');
    const match = endpoint.exec(path);
    if (!match || path.includes('..') || path.includes('//')) return fail(404);
    const [, version, route] = match;
    if (search !== undefined && (extra !== undefined || !/^universities\/Q[1-9]\d*\/profile$/.test(route)
        || !/^locale=(zh|en|ja)$/.test(search))) return fail(400);
    if (!query) return fail(503);
    try {
      const { status, result } = await query(version, route);
      if (status !== 200) return fail(status);
      const image = Buffer.isBuffer(result);
      const locale = search?.slice('locale='.length);
      const value = locale ? { ...result, locales: { [locale]: result.locales[locale] } } : result;
      const body = image ? result : Buffer.from(JSON.stringify(value));
      const etag = '"' + digest(body) + '"';
      if (!image) res.setHeader('Cache-Control', 'private, no-cache, must-revalidate');
      res.setHeader('ETag', etag);
      const matches = (req.headers['if-none-match'] ?? '').split(',').map(tag => tag.trim().replace(/^W\//, ''));
      if (matches.includes('*') || matches.includes(etag)) {
        res.writeHead(304);
        return res.end();
      }
      res.writeHead(200, {
        'Content-Type': image ? (route.endsWith('.png') ? 'image/png' : 'image/webp') : 'application/json; charset=utf-8',
        'Content-Length': body.length,
      });
      res.end(req.method === 'HEAD' ? undefined : body);
    } catch {
      fail(503);
    }
  };
}
