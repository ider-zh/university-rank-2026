# Internal December replay

Run from wiki-extract with Python 3 and jsonschema. The projection is internal only.
The audited 20261207 manifest and completion report digests are pinned in live/export_snapshot.py.
On 229, with the code and parts map present, run python3 -B live/export_snapshot.py --december
and compare the parsed, sorted JSON SHA256 with DECEMBER_PROJECTION. The parts map was
located using entity_id and filename in batches/part-*/entities/*.parquet for the same
34 IDs as pilot/snapshot.json. The exporter checks each matched statement against
entities.raw_json and keeps references separately from the contract claim fields.
16 statements have no qualifiers. One reference is retained. Dates remain unverified.

Run python -B -m pilot.december offline to recreate this directory's JSON files.
Compare against reports/pilot-31-review. All 93 decisions, evidence states and Wikipedia
citations are unchanged. The replay checks the saved evidence and positive Chinese subjects,
without retrieving articles, calling a model or sending events. No publication is authorized.

The pilot-31 bindings already include reused calls. Counting five-bindings again adds
an unrelated call. The 42 unique IDs comprise 31 facts and 11 tags. Of these, 23 CLI
texts were compared directly, 5 historical calls had event types only and verified exports,
and 14 missing CLI texts (10 facts, 4 tags) were recovered from verified session exports.
The receipts summarize prior attestations. They do not recreate CLI events.

For tests, extract backend/status and schemas/status-v1.json from commit 3402663
into a temporary directory and set PYTHONPATH to that directory.
Run python -B -m unittest discover -s tests. 48 passed, one optional private
WIKI_AUDIT_OUTBOX check skipped. No private outbox or production receiver was used.
