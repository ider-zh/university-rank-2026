import {readFile} from 'node:fs';
import http from 'node:http';

const PORT = Number(process.env.PORT || 8787);
const HOST = process.env.HOST || '0.0.0.0';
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

function upstreamFor(pathname) {
  if (/^\/api\/v1\/universities(?:\/|$)/.test(pathname)
      || /^\/api\/v1\/geo(?:\/|$)/.test(pathname)) {
    return { base: PROFILE_UPSTREAM, clearProvinceHeader: true };
  }
  return { base: NEWS_UPSTREAM, clearProvinceHeader: false };
}

function sendJson(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

const server = http.createServer((req, res) => {
  let targetUrl;
  let route;
  try {
    const requestUrl = new URL(req.url, 'http://localhost');
    const album = /^\/api\/campus\/v1\/updates\/(Q[1-9]\d{0,14})$/.exec(requestUrl.pathname);
    if (album) {
      res.setHeader('Access-Control-Allow-Origin','*');
      res.setHeader('Cache-Control','no-store');
      if (!['GET','HEAD'].includes(req.method)) return sendJson(res,405,{error:'method'});
      return readFile('/campus/'+album[1]+'.json','utf8',(err,data)=>{
        if (err) return sendJson(res,err.code==='ENOENT'?404:503,{error:'unavailable'});
        res.writeHead(200,{'Content-Type':'application/json; charset=utf-8','X-Content-Type-Options':'nosniff'});
        res.end(data);
      });
    }
    route = upstreamFor(requestUrl.pathname);
    targetUrl = new URL(req.url, route.base);
  } catch {
    return sendJson(res, 400, { error: 'bad_request' });
  }

  const headers = { ...req.headers };
  headers.host = targetUrl.host;
  if (route.clearProvinceHeader) {
    // This path trusts Cloudflare's CF-* geo metadata only. Remove an inbound
    // custom province header so an unverified client header cannot force the
    // fail-closed custom-header branch; this gateway does not rewrite it.
    delete headers['x-unirank-province-code'];
  }

  const upstreamReq = http.request(
    targetUrl,
    {
      method: req.method,
      headers,
    },
    (upstreamRes) => {
      const responseHeaders = {};
      for (const [key, value] of Object.entries(upstreamRes.headers)) {
        if (!HOP_BY_HOP.has(key.toLowerCase())) {
          responseHeaders[key] = value;
        }
      }
      res.writeHead(upstreamRes.statusCode || 502, responseHeaders);
      upstreamRes.pipe(res);
    },
  );

  upstreamReq.on('timeout', () => {
    upstreamReq.destroy();
  });
  upstreamReq.on('error', (error) => {
    if (res.headersSent) {
      res.destroy();
      return;
    }
    const status = error.code === 'ETIMEDOUT' ? 504 : 502;
    sendJson(res, status, { error: 'upstream_unavailable' });
  });

  req.on('aborted', () => upstreamReq.destroy());
  req.pipe(upstreamReq);
});

server.on('clientError', (error, socket) => {
  if (socket.writable) {
    socket.end('HTTP/1.1 400 Bad Request\r\n\r\n');
  }
});

server.listen(PORT, HOST, () => {
  console.log(`unirank-path-gateway listening on ${HOST}:${PORT}`);
});
