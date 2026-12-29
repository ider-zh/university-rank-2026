import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);
const MAX_BYTES = 3 * 1024 ** 2;

export function retryAfterMs(value, now = Date.now()) {
  const text = String(value ?? '').trim();
  if (/^\d+$/.test(text)) return Math.min(8e15, Number(text) * 1000);
  // Ignore ambiguous numeric dates, including signed and fractional seconds.
  if (!/^[A-Za-z]{3}/.test(text)) return 0;
  const parsed = Date.parse(text);
  return Number.isFinite(parsed) ? Math.max(0, parsed - now) : 0;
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
  onResponse = () => {},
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
        '--disable', '--silent', '--show-error', '--globoff', '--proto', '=https',
        '--write-out', '\\n%{http_code}\\t%header{retry-after}',
        '--max-time', String(Math.ceil(timeoutMs / 1000)),
        '--max-filesize', String(maxBytes),
        '-A', 'UniversityRankNews/1.0 (+aggregate-discovery)',
        '-H', 'Accept: application/rss+xml, application/json, text/xml, */*;q=0.8',
        url,
      ], { env, timeout: timeoutMs + 2000, maxBuffer: maxBytes + 1024, windowsHide: true });
      const cut = stdout.lastIndexOf('\n');
      const [code, retry] = stdout.slice(cut + 1).split('\t');
      const status = Number(code);
      onResponse({status, retryAfterMs: retryAfterMs(retry)});
      if (status !== 200) throw Object.assign(Error('Aggregator HTTP error'), {
        status, retryAfterMs: retryAfterMs(retry), category: `http-${status}`,
      });
      if (cut < 1 || cut > maxBytes) throw Object.assign(Error('Invalid aggregator response'), {
        status, category: cut === 0 ? 'empty-body' : 'response-limit',
      });
      return stdout.slice(0, cut);
    } catch (error) {
      if (error.status) throw error;
      throw Object.assign(Error('Aggregator request failed'), {
        category: error.code === 28 || error.killed ? 'network-timeout' : 'network-error',
      });
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      signal: controller.signal,
      redirect: 'manual',
      headers: {
        'User-Agent': 'UniversityRankNews/1.0 (+aggregate-discovery)',
        Accept: 'application/rss+xml, application/json, text/xml, */*;q=0.8',
      },
    });
    onResponse({status:response.status, retryAfterMs:retryAfterMs(response.headers.get('retry-after'))});
    if (response.status !== 200) {
      throw Object.assign(Error(`Aggregator HTTP ${response.status}`), {
        status: response.status,
        retryAfterMs: retryAfterMs(response.headers.get('retry-after')),
        category: `http-${response.status}`,
      });
    }
    const body = await response.text();
    if (!body || body.length > maxBytes) throw Object.assign(Error('Aggregator response size invalid'), {
      status:response.status, category: body ? 'response-limit' : 'empty-body',
    });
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
