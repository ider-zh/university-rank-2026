import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const MAX_BYTES = 3 * 1024 ** 2;

function retryAfterMs(value) {
  if (!value) return 0;
  if (/^\d+$/.test(value)) return Number(value) * 1000;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? Math.max(0, parsed - Date.now()) : 0;
}

function statusFromError(error) {
  const match = /\b(4\d\d|5\d\d)\b/.exec(error?.message || '');
  return match ? Number(match[1]) : (error?.status || 0);
}

/**
 * Aggregator-only HTTP client. Credentials are read from the operator's
 * runtime environment and passed to curl; they are never logged or copied.
 * No proxy URL is embedded in source control.
 */
export async function aggregateFetchText(url, {
  timeoutMs = 10000,
  maxBytes = MAX_BYTES,
  proxyEnv = process.env,
} = {}) {
  if (!URL.canParse(url) || new URL(url).protocol !== 'https:') {
    throw Object.assign(Error('Unsafe aggregator URL'), { category: 'unsafe-url' });
  }
  const explicitProxy = proxyEnv.NEWS_HTTPS_PROXY || proxyEnv.NEWS_HTTP_PROXY;
  if (explicitProxy || proxyEnv.HTTPS_PROXY || proxyEnv.https_proxy || proxyEnv.HTTP_PROXY || proxyEnv.http_proxy) {
    const env = { ...proxyEnv };
    if (explicitProxy) {
      env.HTTPS_PROXY = explicitProxy;
      env.https_proxy = explicitProxy;
    }
    try {
      const { stdout } = await execFileAsync('curl', [
        '--silent', '--show-error', '--fail', '--location',
        '--max-time', String(Math.ceil(timeoutMs / 1000)),
        '--max-filesize', String(maxBytes),
        '-A', 'UniversityRankNews/1.0 (+aggregate-discovery)',
        '-H', 'Accept: application/rss+xml, application/json, text/xml, */*;q=0.8',
        url,
      ], { env, timeout: timeoutMs + 2000, maxBuffer: maxBytes, windowsHide: true });
      if (typeof stdout !== 'string' || !stdout) throw Error('Empty aggregator response');
      return stdout;
    } catch (error) {
      const status = statusFromError(error);
      throw Object.assign(Error(status ? `Aggregator HTTP ${status}` : 'Aggregator request failed'), {
        status, retryAfterMs: status === 429 || status === 503 ? 60000 : 0,
        category: status ? `http-${status}` : 'network-timeout',
      });
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      signal: controller.signal,
      redirect: 'follow',
      headers: {
        'User-Agent': 'UniversityRankNews/1.0 (+aggregate-discovery)',
        Accept: 'application/rss+xml, application/json, text/xml, */*;q=0.8',
      },
    });
    if (!response.ok) {
      throw Object.assign(Error(`Aggregator HTTP ${response.status}`), {
        status: response.status,
        retryAfterMs: retryAfterMs(response.headers.get('retry-after')),
        category: `http-${response.status}`,
      });
    }
    const body = await response.text();
    if (!body || body.length > maxBytes) throw Error('Aggregator response size invalid');
    return body;
  } catch (error) {
    if (error.status) throw error;
    throw Object.assign(Error('Aggregator request failed'), {
      category: error.name === 'AbortError' ? 'network-timeout' : 'network-error',
      cause: error.code || error.name,
    });
  } finally {
    clearTimeout(timer);
  }
}
