import { catalogUniversities } from './catalog';
import { readPublicSocial } from './school-social-node.mjs';

export const socialCatalog = readPublicSocial(
  process.env.UNIRANK_SOCIAL_DIR,
  new Set(catalogUniversities.map(school => school.id)),
);
export const socialVersions = Object.fromEntries(
  Array.from(socialCatalog, ([id, record]) => [id, record.version]),
);
