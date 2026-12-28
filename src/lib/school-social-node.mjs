import { createHash } from 'node:crypto';
import { lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { validSocialLinks } from './school-social.mjs';

/** @typedef {{qid:string, version:string, links:import('./school-social.mjs').SocialLink[]}} SchoolSocial */

/**
 * Build-only. Read exactly the approved projection, outside the public tree.
 * Omitted input is normal. Reject a malformed handoff instead of guessing
 * which of two conflicting records was approved.
 * @param {string|undefined} directory
 * @param {Set<string>} catalog
 * @returns {Map<string, SchoolSocial>}
 */
export function readPublicSocial(directory, catalog) {
  const schools = new Map();
  if (!directory) return schools;
  const file = join(directory, 'social-public.json');
  const stat = lstatSync(file, { throwIfNoEntry: false });
  if (!stat) return schools;
  if (!stat.isFile() || stat.size > 2_000_000) throw Error('Invalid social-public.json file');
  const data = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  if (data?.schema_version !== 1 || Object.keys(data).length !== 2 || !data.by_qid
    || Array.isArray(data.by_qid) || typeof data.by_qid !== 'object') throw Error('Invalid public social schema');
  const accounts = new Set();
  for (const [qid, links] of Object.entries(data.by_qid)) {
    if (!/^Q[1-9]\d*$/.test(qid) || !catalog.has(qid) || !validSocialLinks(links))
      throw Error('Invalid school or conflicting platform in social-public.json');
    for (const {canonical_url} of links) {
      const account = canonical_url.toLowerCase();
      if (accounts.has(account)) throw Error('Shared social account in social-public.json');
      accounts.add(account);
    }
    const version = createHash('sha256').update(JSON.stringify(links)).digest('hex').slice(0, 16);
    schools.set(qid, { qid, version, links });
  }
  return schools;
}
