// Privacy-preserving visitor province resolution.
//
// The service never derives geography from an IP itself and never persists the
// address. It only reads CDN/gateway headers after verifying that the direct
// peer is an explicitly trusted proxy. Unknown or untrusted input becomes
// `province: null`; it is never echoed back.

export const CHINA_PROVINCES = Object.freeze([
  { adcode: '11', iso: 'BJ', name: '北京' },
  { adcode: '12', iso: 'TJ', name: '天津' },
  { adcode: '13', iso: 'HE', name: '河北' },
  { adcode: '14', iso: 'SX', name: '山西' },
  { adcode: '15', iso: 'NM', name: '内蒙古' },
  { adcode: '21', iso: 'LN', name: '辽宁' },
  { adcode: '22', iso: 'JL', name: '吉林' },
  { adcode: '23', iso: 'HL', name: '黑龙江' },
  { adcode: '31', iso: 'SH', name: '上海' },
  { adcode: '32', iso: 'JS', name: '江苏' },
  { adcode: '33', iso: 'ZJ', name: '浙江' },
  { adcode: '34', iso: 'AH', name: '安徽' },
  { adcode: '35', iso: 'FJ', name: '福建' },
  { adcode: '36', iso: 'JX', name: '江西' },
  { adcode: '37', iso: 'SD', name: '山东' },
  { adcode: '41', iso: 'HA', name: '河南' },
  { adcode: '42', iso: 'HB', name: '湖北' },
  { adcode: '43', iso: 'HN', name: '湖南' },
  { adcode: '44', iso: 'GD', name: '广东' },
  { adcode: '45', iso: 'GX', name: '广西' },
  { adcode: '46', iso: 'HI', name: '海南' },
  { adcode: '50', iso: 'CQ', name: '重庆' },
  { adcode: '51', iso: 'SC', name: '四川' },
  { adcode: '52', iso: 'GZ', name: '贵州' },
  { adcode: '53', iso: 'YN', name: '云南' },
  { adcode: '54', iso: 'XZ', name: '西藏' },
  { adcode: '61', iso: 'SN', name: '陕西' },
  { adcode: '62', iso: 'GS', name: '甘肃' },
  { adcode: '63', iso: 'QH', name: '青海' },
  { adcode: '64', iso: 'NX', name: '宁夏' },
  { adcode: '65', iso: 'XJ', name: '新疆' },
]);

const BY_ADCODE = new Map(CHINA_PROVINCES.map((item) => [item.adcode, item]));
const BY_ISO = new Map(CHINA_PROVINCES.map((item) => [item.iso, item]));
const NAME_ALIASES = new Map();
for (const item of CHINA_PROVINCES) {
  for (const name of [item.name, `${item.name}省`, `${item.name}市`, `${item.name}自治区`,
    `${item.name}壮族自治区`, `${item.name}回族自治区`, `${item.name}维吾尔自治区`]) {
    NAME_ALIASES.set(name, item);
  }
}

function normalizeCountry(value) {
  if (typeof value !== 'string') return null;
  const country = value.trim().toUpperCase();
  return /^[A-Z]{2}$/.test(country) ? country : null;
}

/**
 * Normalize only known Chinese first-level subdivisions. Returns null for
 * foreign regions, malformed values and free text that is not an exact alias.
 */
export function normalizeChinaProvince(value, countryCode = 'CN') {
  if (countryCode && countryCode !== 'CN') return null;
  if (typeof value !== 'string') return null;
  const raw = value.trim();
  if (!raw || raw.length > 40 || /[\x00-\x1f]/.test(raw)) return null;

  const upper = raw.toUpperCase();
  const codePart = upper.startsWith('CN-') ? upper.slice(3) : upper;

  if (/^\d{2}$/.test(codePart)) {
    const item = BY_ADCODE.get(codePart);
    return item ? { ...item } : null;
  }
  if (/^[A-Z]{2,3}$/.test(codePart)) {
    const item = BY_ISO.get(codePart);
    return item ? { ...item } : null;
  }

  const named = NAME_ALIASES.get(raw);
  return named ? { ...named } : null;
}

function ipv4Bytes(address) {
  const match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(address);
  if (!match) return null;
  const bytes = match.slice(1).map(Number);
  if (bytes.some((byte) => byte > 255)) return null;
  return bytes;
}

function isIpInCidr(address, cidr) {
  const [network, prefixText] = cidr.split('/');
  const prefix = prefixText === undefined ? (network.includes(':') ? 128 : 32) : Number(prefixText);
  if (!Number.isInteger(prefix)) return false;

  // The deployment contract uses exact addresses or IPv4 CIDRs. IPv6 exact
  // matches are supported; broad IPv6 prefix parsing is intentionally absent.
  if (prefixText === undefined) return address.toLowerCase() === network.toLowerCase();

  const addrBytes = ipv4Bytes(address);
  const networkBytes = ipv4Bytes(network);
  if (!addrBytes || !networkBytes || prefix < 0 || prefix > 32) return false;

  const fullBytes = Math.floor(prefix / 8);
  const remainingBits = prefix % 8;
  for (let i = 0; i < fullBytes; i += 1) {
    if (addrBytes[i] !== networkBytes[i]) return false;
  }
  if (remainingBits) {
    const mask = (0xff << (8 - remainingBits)) & 0xff;
    if ((addrBytes[fullBytes] & mask) !== (networkBytes[fullBytes] & mask)) return false;
  }
  return true;
}

export function isTrustedPeer(remoteAddress, trustedProxies) {
  if (typeof remoteAddress !== 'string' || !Array.isArray(trustedProxies)) return false;
  const normalized = remoteAddress.replace(/^::ffff:/, '');
  return trustedProxies.some((cidr) => typeof cidr === 'string' && isIpInCidr(normalized, cidr.trim()));
}

function header(headers, name) {
  if (!headers || typeof headers !== 'object') return undefined;
  const value = headers[name.toLowerCase()] ?? headers[name];
  return Array.isArray(value) ? value[0] : value;
}

/**
 * Resolve a province from trusted gateway metadata. `remoteAddress` is the
 * direct TCP peer only; X-Forwarded-For is deliberately not parsed because the
 * trusted proxy must already have validated and replaced any client-supplied
 * forwarding chain.
 */
export function provinceFromGateway(headers, options = {}) {
  const {
    remoteAddress = '',
    trustedProxies = [],
    customHeader = process.env.GEO_PROVINCE_HEADER || 'x-unirank-province-code',
    gatewayRewriteVerified = false,
  } = options;

  if (!isTrustedPeer(remoteAddress, trustedProxies)) {
    return { province: null, source: 'untrusted_peer' };
  }

  const country = normalizeCountry(header(headers, 'cf-ipcountry')
    ?? header(headers, 'x-vercel-ip-country')
    ?? header(headers, 'x-unirank-country-code'));

  const customValue = header(headers, customHeader);
  if (customValue !== undefined && customValue !== '' && !gatewayRewriteVerified) {
    // A trusted TCP peer alone does not prove that the gateway stripped an
    // inbound same-name header. Until that rewrite is explicitly configured
    // and verified, fail closed instead of accepting the supplied value.
    return { province: null, source: 'gateway_unverified' };
  }

  const candidates = [
    ['custom_gateway', customValue],
    ['x-vercel-ip-country-region', header(headers, 'x-vercel-ip-country-region')],
    ['cf-region-code', header(headers, 'cf-region-code')],
  ];

  for (const [sourceKind, value] of candidates) {
    if (value === undefined || value === '') continue;
    const province = normalizeChinaProvince(value, country);
    if (province) {
      return {
        provinceId: province.adcode,
        provinceCode: province.adcode,
        isoCode: `CN-${province.iso}`,
        name: province.name,
        countryCode: 'CN',
        source: sourceKind === 'custom_gateway' ? 'trusted_gateway' : 'trusted_cdn',
      };
    }
    // The first configured/CDN geo header is authoritative. Do not let a
    // client-controlled fallback header fill a rejected value.
    return { province: null, source: 'unavailable' };
  }

  return { province: null, source: 'unavailable' };
}

export function provinceResponse(headers, options = {}) {
  const result = provinceFromGateway(headers, options);
  if (!result.provinceId) {
    return { province: null, provinceId: null, source: 'unavailable' };
  }
  return {
    province: result.name,
    provinceId: result.provinceId,
    provinceCode: result.provinceCode,
    isoCode: result.isoCode,
    countryCode: result.countryCode,
    source: result.source,
  };
}
