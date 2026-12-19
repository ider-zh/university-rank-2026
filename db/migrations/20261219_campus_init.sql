-- Campus gallery backend MVP: independent `campus` schema on university_rank.
-- Idempotent: safe to replay. Does NOT touch public/ranking_data_v1/main/prod.
--
-- Roles: campus_ro (read-only, API), campus_rw (worker: select/insert/update,
-- no drop/truncate/delete). Passwords are provisioned outside this file by
-- backend/campus/provision_db.py and stored chmod 600, never committed.

BEGIN;

-- ---------------------------------------------------------------------------
-- Schema
-- ---------------------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS campus;

-- ---------------------------------------------------------------------------
-- Roles (login granted here; password injected by provisioning step)
-- ---------------------------------------------------------------------------
DO $$
DECLARE
  r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['campus_ro', 'campus_rw'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I LOGIN', r);
    END IF;
  END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- collection_runs: one discovery / backfill / retry run
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.collection_runs (
  run_id           TEXT PRIMARY KEY,
  trigger_kind     TEXT NOT NULL CHECK (trigger_kind IN ('manual', 'timer', 'retry', 'backfill')),
  scope            TEXT NOT NULL CHECK (scope IN ('core', 'catalog', 'all', 'qids')),
  qids             JSONB NOT NULL DEFAULT '[]'::jsonb,
  limit_count      INTEGER,
  max_concurrency  INTEGER NOT NULL DEFAULT 1,
  status           TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed', 'no_candidate')),
  stats            JSONB NOT NULL DEFAULT '{}'::jsonb,
  params           JSONB NOT NULL DEFAULT '{}'::jsonb,
  evidence         JSONB NOT NULL DEFAULT '{}'::jsonb,
  error            TEXT,
  started_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at      TIMESTAMPTZ,
  duration_ms      BIGINT,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- run_items: per-school status within a run (resume / retry)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.run_items (
  id          BIGSERIAL PRIMARY KEY,
  run_id      TEXT NOT NULL REFERENCES campus.collection_runs(run_id) ON DELETE CASCADE,
  qid         TEXT NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'no_candidate', 'failed')),
  attempts    INTEGER NOT NULL DEFAULT 0,
  error       TEXT,
  detail      JSONB NOT NULL DEFAULT '{}'::jsonb,
  started_at  TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  UNIQUE (run_id, qid)
);

-- ---------------------------------------------------------------------------
-- albums: one per university, aggregate publish/rights state
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.albums (
  album_id          BIGSERIAL PRIMARY KEY,
  qid               TEXT NOT NULL UNIQUE,
  names             JSONB NOT NULL DEFAULT '{}'::jsonb,
  school_name       TEXT,
  publish_status    TEXT NOT NULL CHECK (publish_status IN ('draft', 'publishable', 'published', 'empty')),
  rights_status     TEXT NOT NULL CHECK (rights_status IN ('licensed', 'pending-rights', 'unknown')),
  current_export_version TEXT,
  latest_run_id     TEXT REFERENCES campus.collection_runs(run_id),
  generated_at      TIMESTAMPTZ,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- photos: recovered / discovered image records
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.photos (
  photo_id          BIGSERIAL PRIMARY KEY,
  album_id          BIGINT REFERENCES campus.albums(album_id) ON DELETE SET NULL,
  qid               TEXT NOT NULL,
  sha256            TEXT NOT NULL UNIQUE,
  original_format   TEXT,
  processed_format  TEXT NOT NULL DEFAULT 'webp',
  width             INTEGER,
  height            INTEGER,
  bytes             BIGINT,
  storage_backend   TEXT NOT NULL CHECK (storage_backend IN ('git-static-export', 'seaweed', 'local-cache', 'unknown')),
  storage_key       TEXT,
  cdn_url           TEXT,
  caption           JSONB NOT NULL DEFAULT '{}'::jsonb,
  features          JSONB NOT NULL DEFAULT '[]'::jsonb,
  score             JSONB,
  rights_status     TEXT NOT NULL CHECK (rights_status IN ('licensed', 'pending-rights', 'unknown')),
  publish_status    TEXT NOT NULL CHECK (publish_status IN ('candidate', 'downloaded', 'processed', 'rights_pending', 'publishable', 'published', 'failed')),
  title             TEXT,
  commons_page      TEXT,
  source_url        TEXT,
  author            TEXT,
  license           TEXT,
  license_url       TEXT,
  run_id            TEXT REFERENCES campus.collection_runs(run_id),
  evidence          JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (qid, sha256)
);

-- ---------------------------------------------------------------------------
-- sources: provider / page / author / license metadata for a photo or candidate
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.sources (
  source_id     BIGSERIAL PRIMARY KEY,
  photo_id      BIGINT REFERENCES campus.photos(photo_id) ON DELETE CASCADE,
  candidate_id  BIGINT,
  provider      TEXT NOT NULL,
  source_url    TEXT,
  commons_page  TEXT,
  author        TEXT,
  license       TEXT,
  license_url   TEXT,
  upload_time   TIMESTAMPTZ,
  original_url  TEXT,
  fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  metadata      JSONB NOT NULL DEFAULT '{}'::jsonb,
  note          TEXT
);

-- ---------------------------------------------------------------------------
-- candidates: every discovery hit, with selected/rejected/duplicate/failed
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.candidates (
  candidate_id   BIGSERIAL PRIMARY KEY,
  run_id         TEXT NOT NULL REFERENCES campus.collection_runs(run_id) ON DELETE CASCADE,
  qid            TEXT NOT NULL,
  provider       TEXT NOT NULL,
  source_url     TEXT NOT NULL,
  title          TEXT,
  metadata       JSONB NOT NULL DEFAULT '{}'::jsonb,
  decision       TEXT NOT NULL CHECK (decision IN ('selected', 'rejected', 'duplicate', 'failed')),
  decision_reason TEXT,
  sha256         TEXT,
  http_status    INTEGER,
  error          TEXT,
  selected_at    TIMESTAMPTZ,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (run_id, qid, source_url)
);

-- ---------------------------------------------------------------------------
-- status_events: append-only audit trail
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS campus.status_events (
  event_id     BIGSERIAL PRIMARY KEY,
  run_id       TEXT,
  qid          TEXT,
  entity_type  TEXT,
  entity_id    TEXT,
  from_status  TEXT,
  to_status    TEXT,
  message      TEXT,
  evidence     JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_run_items_run ON campus.run_items(run_id);
CREATE INDEX IF NOT EXISTS idx_run_items_qid ON campus.run_items(qid);
CREATE INDEX IF NOT EXISTS idx_photos_qid ON campus.photos(qid);
CREATE INDEX IF NOT EXISTS idx_photos_status ON campus.photos(publish_status);
CREATE INDEX IF NOT EXISTS idx_sources_photo ON campus.sources(photo_id);
CREATE INDEX IF NOT EXISTS idx_candidates_run ON campus.candidates(run_id);
CREATE INDEX IF NOT EXISTS idx_candidates_qid ON campus.candidates(qid);
CREATE INDEX IF NOT EXISTS idx_events_run ON campus.status_events(run_id);
CREATE INDEX IF NOT EXISTS idx_events_qid ON campus.status_events(qid);

-- ---------------------------------------------------------------------------
-- updated_at trigger
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION campus.touch_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_albums_touch ON campus.albums;
CREATE TRIGGER trg_albums_touch BEFORE UPDATE ON campus.albums
  FOR EACH ROW EXECUTE FUNCTION campus.touch_updated_at();

DROP TRIGGER IF EXISTS trg_photos_touch ON campus.photos;
CREATE TRIGGER trg_photos_touch BEFORE UPDATE ON campus.photos
  FOR EACH ROW EXECUTE FUNCTION campus.touch_updated_at();

-- ---------------------------------------------------------------------------
-- Grants: campus_ro read-only; campus_rw select/insert/update (no DDL/drop)
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA campus TO campus_ro, campus_rw;
GRANT SELECT ON ALL TABLES IN SCHEMA campus TO campus_ro;

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA campus TO campus_rw;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA campus TO campus_rw;

ALTER DEFAULT PRIVILEGES IN SCHEMA campus GRANT SELECT ON TABLES TO campus_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA campus GRANT SELECT, INSERT, UPDATE ON TABLES TO campus_rw;

COMMIT;
