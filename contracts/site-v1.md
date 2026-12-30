# Site API v1

The existing profile server and path gateway serve GET, HEAD and OPTIONS under `/api/v1/site`. Set `UNIRANK_SITE_ROOT` on the profile server to the **read-only parent directory** of the published snapshots. Keep its existing `UNIRANK_DATA_ROOT` mount for legacy routes. For Compose, add `backend/api/compose.site.yaml` to the profile service configuration.

## Snapshot

The trusted publisher validates the complete batch before replacing `current.json` atomically with `{"version":"<digest>"}`. The digest is the lowercase SHA-256 of the exact bytes of `releases/<digest>/manifest.json`. All files in this directory are immutable. Each manifest contains these fields.

| Field | Constraint |
| --- | --- |
| schema, scope | 1, `public` in production. `UNIRANK_ISOLATED_TEST=1` accepts only `isolated` |
| rights, review | Both `approved` for public snapshots |
| catalog, sample | Release labels matching `src/data/catalog.json` and `src/data/release.json` |
| withdrawalWatermark, withdrawn | Nonnegative integer and cumulative list of withdrawn SHA-256 digests |
| restricted | Current restricted SHA-256 digests, required in public snapshots. Only isolated fixtures may omit this array. Any change requires a higher withdrawalWatermark |
| files | Array of unique `{name,size,sha256}` records relative to the release directory, under `src/data/` or `public/`. Regular files only, up to 64 MiB per file |

The publisher must persist the latest rights decisions and watermark across rollbacks and restarts. A match in either list blocks the entire snapshot, regardless of file name or media role. Only restrictions can be lifted. The server checks the pointer on each request, validates the inventory and core indexes at activation, and verifies other members on demand. Never edit a release in place. Reissue a rollback with current rights decisions applied.

## Requests

Start with `GET /api/v1/site`. The response has `version`, `release` (catalog), `sample`, `universityCount`, `excludedCount`, `subjects` (id, name, count, url), `years`, `coverId`, `alumniIds`, `display` (school → photo hash → mode), `nearby` and `streamBase` for existing campus updates. Resolve relative subject and media URLs against the API origin. Use the same version for all sections of a page.

| Path relative to `/api/v1/site/{version}/` | Response |
| --- | --- |
| `rankings` | `{release,universities,logos,featured}`. Rows include id, names, countryCode, continent, sourceRank, siteRank when present, sourceScore and five metrics. Search, filters, custom weights and comparison use this same population |
| `subjects/{id}` | `{release,source,rows:[{id,rank,score}]}` for a listed subject |
| `universities/{Qid}` | `{release,university,profiles}` with language keys as published |
| `universities/{Qid}/profile` | Validated school-profile-v1. Optional `?locale=zh`, `en` or `ja` selects one key within locales. All other query parameters and duplicates are invalid |
| `universities/{Qid}/{section}` | `media` for logo and hero, `campus` for photos with credits, `overview` for paragraphs, `content` for introductions, `us` for institution outcomes and safety records, `alumni` for approved people and an optional versioned sprite |
| `admissions/{schools,links,campus-codes}` | School directory, catalog links or campus codes |
| `gaokao/{year}/{file}` | index.json, school-provinces.json or an indexed province shard using the columns in gaokao.mjs |
| `credits` | `{names,articles,media,campusIds,news,alumni}`. Fetch each campus album separately |
| Media URL supplied by the API or approved news image path | WebP or PNG checked against the corresponding metadata and inventory |

JSON uses `private, no-cache, must-revalidate`. Send `If-None-Match` with the ETag for the same URL to receive 304 when unchanged. Media and errors use `private, no-store`. The profile API origin allowlist applies, including `API_ORIGINS`. Missing resources return 404, invalid queries 400, unsupported methods 405. A 409 requires reading the site version again and refreshing the page data as a unit. Invalid or unavailable snapshots return 503. The gateway may return 502 or 504 if it cannot reach the server.

## Alumni

The optional manifest member `src/data/alumni.json` contains `{schema:1,release,schools}`. The release is the catalog label. Each school key is a ranked university QID. See `alumni.mjs` for the exact school, credit and tile checks. The publisher verifies approval, licensing, order and decoded WebP before activation. It maps every withdrawal or restriction to all affected sprite digests and applies the current rights policy to every rollback.

Use `alumniIds` to select schools. Missing partitions and legacy samples contribute no entries. A text-only school returns `{release,universityId,sprite:null,people}` with 1–16 distinct `{id,names,relationshipVerified:true}` records. Its stored row requires empty `credits` and an integer `reviewedThrough` at least as large as the roster. This review position stays internal.

An illustrated school returns `{release,universityId,sprite:{url,width,height},people}`. Each of 1–16 people has `id`, localized `names`, `descriptions` in zh/en/ja, `rect` in pixels, `relationshipVerified:true` and `creditId`. The flat `credits.alumni` list includes `universityId,personId,names,creditId,title,sourceUrl,author,license,licenseUrl,modifications` in ranking and roster order. Join by school and credit ID.

Resolve the supplied `media/alumni/{Qid}/{sha256}.webp` path under the same site version. Mount the private reader's socket directory read-only at `/run/unirank-alumni`. The API sends only GET `/alumni/v1/{Qid}/{sha256}.webp` over `s3.sock` (override path with `UNIRANK_ALUMNI_SOCKET`). The reader owns S3 authorization. Missing objects return 404. Reader failures and invalid bytes return 503 for that image. An unreadable partition suppresses alumni IDs and credits while other site sections stay available.
