import { createHash } from 'node:crypto';
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { markdownIssues, validateSchoolProfile } from '../../src/lib/school-profile.mjs';

const QID_RE = /^Q[1-9]\d*$/;
const RELEASE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const DEFAULT_RELEASE = JSON.parse(
  readFileSync(new URL('../../src/data/catalog.json', import.meta.url), 'utf8'),
).release;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(moduleDir, '../..');

function sha256(value) {
  return createHash('sha256').update(value).digest('hex');
}

function canonical(value) {
  return JSON.stringify(value);
}

function safeJoin(root, ...parts) {
  const target = path.resolve(root, ...parts);
  if (target !== root && !target.startsWith(root + path.sep)) {
    throw new Error('unsafe profile path');
  }
  return target;
}

function readJson(file) {
  return JSON.parse(readFileSync(file, 'utf8'));
}

function publicProfile(validated) {
  // validateSchoolProfile returns a stripped object containing only the public
  // description/infobox contract. Never spread the raw source file here:
  // evidence, claims, quotes, revisions, sessions and hashes must not be served.
  return {
    schemaVersion: validated.schemaVersion,
    release: validated.release,
    qid: validated.qid,
    locales: validated.locales,
  };
}

function legacyProfile(value, expectedRelease, qid) {
  if (!value || typeof value !== 'object'
    || value.schemaVersion !== '1.0.0'
    || value.release !== expectedRelease
    || value.id !== qid
    || typeof value.introductions !== 'object'
    || value.introductions === null) {
    return null;
  }

  // Only use the previously source-grounded introduction contract. Do not
  // expose its source field list, URLs, model, usage or internal hashes.
  if (typeof value.status !== 'string' || !value.status.includes('source-grounded')) return null;

  const locales = {};
  for (const locale of ['zh', 'en']) {
    const text = value.introductions[locale]?.text;
    if (typeof text !== 'string' || !text.trim() || text.length > 6000) return null;
    if (markdownIssues(text.trim()).length) return null;
    locales[locale] = { descriptionMd: text.trim(), infobox: [] };
  }

  return {
    schemaVersion: 'school-profile-api-v1',
    profileVersion: 'legacy-introductions-v1',
    release: expectedRelease,
    qid,
    fallback: 'legacy-introductions',
    locales,
  };
}

export class ProfileStore {
  constructor(options = {}) {
    this.root = options.root || path.join(projectRoot, 'public');
    this.release = options.release || DEFAULT_RELEASE;
    this.cacheDir = options.cacheDir ?? process.env.PROFILE_LAST_GOOD_DIR ?? null;
    this.lastGood = new Map();
    if (!RELEASE_RE.test(this.release)) throw new Error('invalid default release');
  }

  static isValidQid(qid) {
    return typeof qid === 'string' && QID_RE.test(qid);
  }

  static isValidRelease(release) {
    return typeof release === 'string' && RELEASE_RE.test(release);
  }

  profileFile(release, qid) {
    return safeJoin(this.root, 'school-profiles', 'v1', release, `${qid}.json`);
  }

  legacyFile(release, qid) {
    return safeJoin(this.root, 'content', release, `${qid}.json`);
  }

  persistentCacheFile(release, qid) {
    if (!this.cacheDir) return null;
    return safeJoin(this.cacheDir, release, `${qid}.json`);
  }

  remember(release, qid, body, source) {
    const text = canonical(body);
    const entry = { body, text, etag: `"${sha256(text)}"`, source };
    this.lastGood.set(`${release}:${qid}`, entry);
    this.persistLastGood(release, qid, text);
    return entry;
  }

  persistLastGood(release, qid, text) {
    const file = this.persistentCacheFile(release, qid);
    if (!file) return;
    try {
      mkdirSync(path.dirname(file), { recursive: true });
      const temporary = `${file}.tmp-${process.pid}`;
      writeFileSync(temporary, text, { encoding: 'utf8', mode: 0o600 });
      renameSync(temporary, file);
    } catch {
      // A cache write failure must not turn a valid read into a 5xx. The
      // in-process last-good copy still protects this running instance.
    }
  }

  readPersistentLastGood(release, qid) {
    const file = this.persistentCacheFile(release, qid);
    if (!file || !existsSync(file)) return null;
    try {
      const value = readJson(file);
      const result = validateSchoolProfile(value, { release, qid });
      if (!result.ok) return null;
      return publicProfile(result.profile);
    } catch {
      return null;
    }
  }

  readCurrent(release, qid) {
    const file = this.profileFile(release, qid);
    if (!existsSync(file)) return { status: 'missing' };
    try {
      const raw = readJson(file);
      const result = validateSchoolProfile(raw, { release, qid });
      if (!result.ok) return { status: 'invalid' };
      return { status: 'valid', body: publicProfile(result.profile) };
    } catch {
      return { status: 'invalid' };
    }
  }

  previousReleases(currentRelease) {
    const base = safeJoin(this.root, 'school-profiles', 'v1');
    if (!existsSync(base)) return [];
    try {
      return readdirSync(base, { withFileTypes: true })
        .filter((entry) => entry.isDirectory()
          && RELEASE_RE.test(entry.name)
          && entry.name !== currentRelease)
        .map((entry) => entry.name)
        .sort()
        .reverse();
    } catch {
      return [];
    }
  }

  readPreviousRelease(qid, currentRelease) {
    for (const release of this.previousReleases(currentRelease)) {
      const result = this.readCurrent(release, qid);
      if (result.status === 'valid') {
        return { ...result, release };
      }
    }
    return null;
  }

  readLegacy(release, qid) {
    const file = this.legacyFile(release, qid);
    if (!existsSync(file)) return null;
    try {
      return legacyProfile(readJson(file), release, qid);
    } catch {
      return null;
    }
  }

  get(qid, options = {}) {
    if (!ProfileStore.isValidQid(qid)) {
      return { status: 400, code: 'invalid_qid' };
    }
    const release = options.release || this.release;
    if (!ProfileStore.isValidRelease(release)) {
      return { status: 400, code: 'invalid_release' };
    }

    const cacheKey = `${release}:${qid}`;
    const cached = this.lastGood.get(cacheKey);
    const current = this.readCurrent(release, qid);

    if (current.status === 'valid') {
      const entry = this.remember(release, qid, current.body, 'current');
      return { status: 200, ...entry, fallback: null };
    }

    // A failed replacement must not discard the last qualified response for
    // this release/QID while the process is still serving.
    // Pinned requests must revalidate the legacy file, even if an unpinned
    // lookup populated this key. Only actual profiles qualify as last-good.
    if (cached && !(options.release && cached.source === 'legacy-introductions')) {
      return { status: 200, ...cached, fallback: 'last-good' };
    }

    const persisted = this.readPersistentLastGood(release, qid);
    if (persisted) {
      const entry = this.remember(release, qid, persisted, 'last-good-persistent');
      return { status: 200, ...entry, fallback: 'last-good' };
    }

    // Explicit old-release fallback is only used for the default/current
    // request. A caller asking for a specific broken release should get the
    // error for that release rather than silently receiving another version.
    if (!options.release) {
      const previous = this.readPreviousRelease(qid, release);
      if (previous) {
        const entry = this.remember(previous.release, qid, previous.body, 'previous-release');
        return { status: 200, ...entry, fallback: 'previous-release' };
      }
    }

    if (!options.release || (release === this.release && current.status === 'missing')) {
      const legacy = this.readLegacy(release, qid);
      if (legacy) {
        const entry = this.remember(release, qid, legacy, 'legacy-introductions');
        return { status: 200, ...entry, fallback: 'legacy-introductions' };
      }
    }

    if (current.status === 'invalid') {
      return { status: 503, code: 'profile_unavailable' };
    }
    return { status: 404, code: 'not_found' };
  }
}

export function normalizeIfNoneMatch(value) {
  if (typeof value !== 'string') return null;
  const first = value.split(',')[0]?.trim();
  return first ? first.replace(/^W\//, '') : null;
}
