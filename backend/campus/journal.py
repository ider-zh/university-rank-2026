"""PostgreSQL audit journal. Imported only for a database run."""

import json

from . import db


def census():
    rows = db.query_all(
        "ro",
        """
        SELECT qid, sha256 AS hash, commons_page AS source, evidence->>'sha1' AS sha1,
               evidence->>'pageid' AS pageid, (evidence->>'dhash')::numeric AS dhash,
               publish_status FROM campus.photos""",
    )
    for row in rows:
        if row["dhash"] is not None:
            row["dhash"] = int(row["dhash"])
    return rows


def begin(args, qids):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO campus.collection_runs
            (run_id,trigger_kind,scope,qids,limit_count,max_concurrency,status,params,started_at)
            VALUES (%s,%s,%s,%s,%s,%s,'running',%s,now())
            ON CONFLICT(run_id) DO UPDATE SET status='running',finished_at=NULL,error=NULL
            WHERE %s RETURNING run_id""",
            (
                args.run_id,
                args.trigger,
                args.scope,
                json.dumps(qids),
                args.per_qid_limit,
                args.max_concurrency,
                json.dumps({"staging": True}),
                args.resume,
            ),
        )
        if not cur.fetchone():
            raise ValueError("existing run requires --resume")
        cur.executemany(
            """INSERT INTO campus.run_items(run_id,qid,status)
            VALUES (%s,%s,'pending') ON CONFLICT DO NOTHING""",
            [(args.run_id, q) for q in qids],
        )


def record(run_id, result, names):
    q = result["qid"]
    detail = result["detail"]
    photos = {p["source"]: p for p in detail["photos"]}
    with db.connect() as conn, conn.cursor() as cur:
        for item in detail["decisions"]:
            photo = photos.get(item["source"], {})
            cur.execute(
                """INSERT INTO campus.candidates
                (run_id,qid,provider,source_url,title,metadata,decision,decision_reason,sha256,selected_at)
                VALUES (%s,%s,'commons-wikimedia',%s,%s,%s,%s,%s,%s,
                    CASE WHEN %s='selected' THEN now() END)
                ON CONFLICT(run_id,qid,source_url) DO UPDATE SET
                    decision=excluded.decision,decision_reason=excluded.decision_reason,
                    metadata=excluded.metadata,sha256=excluded.sha256,selected_at=excluded.selected_at""",
                (
                    run_id,
                    q,
                    item["source"],
                    item["title"],
                    json.dumps(item),
                    item["decision"],
                    item["reason"],
                    photo.get("hash"),
                    item["decision"],
                ),
            )
        if photos:
            cur.execute(
                """INSERT INTO campus.albums(qid,names,school_name,publish_status,rights_status)
                VALUES (%s,%s,%s,'draft','unknown') ON CONFLICT(qid) DO NOTHING""",
                (q, json.dumps(names), names["en"]),
            )
            for p in photos.values():
                # candidate is outside export_manifest.PUBLISHABLE. Never reassign a SHA.
                cur.execute(
                    """INSERT INTO campus.photos
                    (album_id,qid,sha256,original_format,width,height,bytes,storage_backend,
                     storage_key,rights_status,publish_status,title,commons_page,source_url,
                     author,license,license_url,run_id,evidence)
                    SELECT album_id,qid,%s,'jpeg',%s,%s,%s,'local-cache',%s,'licensed',
                           'candidate',%s,%s,%s,%s,%s,%s,%s,%s FROM campus.albums WHERE qid=%s
                    ON CONFLICT(sha256) DO NOTHING RETURNING photo_id""",
                    (
                        p["hash"],
                        p["width"],
                        p["height"],
                        p["bytes"],
                        f"webp/{q}/{p['hash']}.webp",
                        p["title"],
                        p["source"],
                        p["download"],
                        p["author"],
                        p["license"],
                        p["licenseUrl"],
                        run_id,
                        json.dumps(p),
                        q,
                    ),
                )
                row = cur.fetchone()
                if row:
                    cur.execute(
                        """INSERT INTO campus.sources
                        (photo_id,provider,source_url,commons_page,author,license,license_url,
                         original_url,metadata)
                        VALUES (%s,'commons-wikimedia',%s,%s,%s,%s,%s,%s,%s)""",
                        (
                            row[0],
                            p["source"],
                            p["source"],
                            p["author"],
                            p["license"],
                            p["licenseUrl"],
                            p["original"],
                            json.dumps(p),
                        ),
                    )
        cur.execute(
            """UPDATE campus.run_items SET status=%s,attempts=attempts+1,detail=%s,
            error=%s,finished_at=now() WHERE run_id=%s AND qid=%s""",
            (result["status"], json.dumps(detail), "\n".join(detail["errors"]) or None, run_id, q),
        )


def finish(report):
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE campus.collection_runs SET status=%s,stats=%s,finished_at=now(),
            duration_ms=%s,error=%s WHERE run_id=%s""",
            (
                report["status"],
                json.dumps(report["totals"]),
                report["duration_ms"],
                report.get("error"),
                report["run_id"],
            ),
        )
