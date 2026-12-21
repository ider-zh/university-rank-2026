import { readFileSync, existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { profileUrl, validateSchoolProfile } from './school-profile.mjs';

// Site root for profile JSON. The backend exports
// backend/public/school-profiles/v1/<release>/<QID>.json, which the site serves
// from its own public/ at the identical path, so `public` is the default root.
export const schoolProfileRoot = resolve(
  process.cwd(),
  process.env.SCHOOL_PROFILE_ROOT || 'public',
);

export type ProfileLookup =
  | { status: 'ok'; profile: import('./school-profile-types').SchoolProfile; warnings: unknown[] }
  | { status: 'missing'; file: string }
  | { status: 'invalid'; file: string; issues: { code: string; path: string; detail: string }[] };

/** Reads and validates one profile at build time. Never throws. */
export function schoolProfileFor(release: string, qid: string): ProfileLookup {
  let file = '';
  try {
    file = join(schoolProfileRoot, profileUrl(release, qid).slice(1));
  } catch {
    return { status: 'invalid', file, issues: [{ code: 'invalid-id', path: '', detail: `${release}/${qid}` }] };
  }
  if (!existsSync(file)) return { status: 'missing', file };
  let value: unknown;
  try {
    value = JSON.parse(readFileSync(file, 'utf8'));
  } catch (error) {
    return {
      status: 'invalid',
      file,
      issues: [{ code: 'parse-error', path: '', detail: (error as Error).message.slice(0, 120) }],
    };
  }
  const result = validateSchoolProfile(value, { release, qid }) as
    | { ok: true; profile: import('./school-profile-types').SchoolProfile; warnings: unknown[] }
    | { ok: false; issues: { code: string; path: string; detail: string }[] };
  if (!result.ok) return { status: 'invalid', file, issues: result.issues };
  return { status: 'ok', profile: result.profile, warnings: result.warnings };
}