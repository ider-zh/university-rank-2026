"""Read the authorized historical view only. Never execute an old job or load credentials."""

import gzip
import subprocess
import sys

from collect import Path, encode, json, put, utc
from snapshot import universe

COMMIT = "381c2911ea6be8d26c4faccb9425d771fc6abaf3"
SQL = """
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
WITH wanted(qid) AS (SELECT unnest(ARRAY[__IDS__]))
SELECT json_build_object(
 'qid',w.qid,'directory',d.qid IS NOT NULL,'version',i.data_version,
 'updated',i.updated_at,'social_media',i.social_media,
 'youtube_official',y.channel->>'official','bilibili_official',b.users->>'official',
 'weibo_official',s.users->>'official',
 'youtube_at',y.updated_at,'weibo_at',s.updated_at,'bilibili_at',b.updated_at,
 'course_count',jsonb_array_length(c.course_data->'course_youtube'),
 'main',m.social_media,'v20250601',v.social_media,
 'social_medias',r.social_medias,'modified',r.modified,
 'ranking_dev',rd.social_medias,'dev_modified',rd.modified)
FROM wanted w
LEFT JOIN dev.university_directory d ON d.qid=w.qid AND d.data_version='v20250601'
LEFT JOIN dev.university_information i ON i.qid=d.qid AND i.data_version=d.data_version
LEFT JOIN dev.university_youtube_link y ON y.qid=d.qid AND y.data_version=d.data_version
LEFT JOIN dev.university_weibo_link s ON s.qid=d.qid AND s.data_version=d.data_version
LEFT JOIN dev.university_bilibili_link b ON b.qid=d.qid AND b.data_version=d.data_version
LEFT JOIN dev.university_course c ON c.qid=d.qid AND c.data_version=d.data_version
LEFT JOIN main.university_information m ON m.qid=w.qid
LEFT JOIN v20250601.university_information v ON v.qid=w.qid
LEFT JOIN ranking_data_v1.wikidata_universities r ON r.qid=w.qid
LEFT JOIN ranking_dev_v1.wikidata_universities rd ON rd.qid=w.qid
ORDER BY w.qid;
ROLLBACK;
"""


def export(cache):
    ids = [r["id"] for r in universe(cache)]
    sql = SQL.replace("__IDS__", ",".join(map(repr, ids)))
    cmd = ["psql", "-X", "-q", "-w", "-v", "ON_ERROR_STOP=1", "-At"]
    result = subprocess.run(
        cmd, input=sql.encode(), stdout=subprocess.PIPE, timeout=90, check=True
    )
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    if sorted(ids) != sorted(r["qid"] for r in rows):
        raise ValueError("Ambiguous historical rows")
    put(
        cache / "legacy.gz",
        gzip.compress(encode(dict(captured_at=utc(), ref=COMMIT, rows=rows))),
    )
    print(len(rows), "queried", sum(x["directory"] for x in rows), "in directory")


if __name__ == "__main__":
    export(Path(sys.argv[1]))
