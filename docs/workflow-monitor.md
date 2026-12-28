# UniRank workflow monitor

An agent needs one public, credential-free, read-only request per sample.

    curl -fsS https://api.unirank.net/api/v1/operations

Keep the existing v1 data object. workflowVersion 1 adds workflows, scope and window. Check each state before reading counters. missing indicates no usable snapshot, stale suppresses expired values, unconnected indicates no feed. An absent counter or null token value means unknown. Do not substitute zero.

- recent lists up to three finished tasks newest first including blocked and failed tasks. current and queued preview up to three tasks each. active and backlog are counts. completed includes failures. at is Unix seconds. School names come from the digest-pinned public catalog or the private roster allowlist described below. seq is the global pilot's local ordinal.
- hours counts finished records across 24 hourly bins, oldest first including the current partial hour. tokenHours uses the same window. tokens sums input and output of recorded calls in these bins. Ranking and profile calls count unique IDs across the sampled batch. Discovery uses the event window below. This is partial attribution. Do not add these figures to the shared gateway. data.model.d0 is today's shared usage in Beijing time. Compare h1 and h2 for closed hours.
- Discovery is a separate workflow. The current sampler reads discovery_coverage, discovery_roster, discovery_queue and discovery_events in one SQLite mode=ro, query_only transaction. total matches the unique roster count, completed counts schools ever checked, sources counts schools with a configured or verified source, backlog counts schools ready for dispatch and retries counts schools in backoff. These populations can overlap. coverageAt is the scheduler update in Unix seconds. data.discovery uses the same sample for tasks, ok, backlog, anomalies and heartbeat respectively mapped from completed, sources, backlog, failed and coverageAt.
- Discovery recent orders terminal events by finishedAt DESC, id DESC. active counts unexpired running event leases, rechecked at HTTP response time. current and queued show at most three each. Queue order is the scheduler position. The newest three results may predate the 24 bins. failed is a count of quarantined, deferred or interrupted checks in the bins. calls sums actual calls of checks finished in these bins. meteredCalls counts calls with both input and output recorded. Each tokenHours entry sums complete pairs only. An hour with no complete pair is null. tokens is the sum of known hours, null if none were measured. A measured zero is retained.
- The pre-migration discovery table supports the legacy 570800a response while the new schema is absent. Its enqueued counts seeded rows and its queue estimate comes from due retries. The four-table reader does not use that estimate. A partial schema or inconsistent coverage fails closed. No per-call usage is inferred from the old table or shared gateway.
- Ranking covers the global trial and pilot deduplicated by school, with pilot taking precedence. Profiles cover the fixed validation cohort. Website research is projected as `workflows.website`; it currently reports `unconnected`, with task counters left unavailable until a feed is connected. The status panel labels this row Research Agent Workflow and renders its received state rather than supplying placeholder counts. Translation history includes titles and summaries, active slots show task type, and queue previews cover eligible titles. Campus tracks the temporary fill run, inferring the current school from single-lane batch order. photos counts candidates, dailyFailed is separate from this run.
- Update batch roots in backend/status/workflows.py when rotating cohorts. The sampler only reads existing local evidence. The public handler projects approved fields and checks the catalog digest. It never triggers inference.

Run python -B tests/test_workflow_monitor.py. Generate the static fallback workflow-labels.json alongside the snapshot using Python from the repository root, and verify LABEL_HASH before switching catalog versions.

    import json, hashlib
    from pathlib import Path
    r=json.loads(next(Path('public/data').glob('catalog-*/ranking.json')).read_bytes())['universities']
    raw=json.dumps({x['id']:[x['names'].get('zh',''),x['names']['en']] for x in r},sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
    print(hashlib.sha256(raw).hexdigest())
    Path('workflow-labels.json').write_bytes(raw)

The sampler writes a limited news-labels.json beside snapshot.json using only roster rows for current, queued and recent discovery or translation tasks. The private snapshot contains its SHA256. Only the fixed internal path with the matching digest is read. Untrusted task names, URLs, QIDs, controls, lease deadlines and arbitrary event fields are never copied into public task names. A missing or mismatched sidecar falls back to the original labels. English names are used for Japanese where the roster contains only English and Chinese. The API container still needs only the read-only snapshot directory, serve.py and modules.json.

See [the isolated verification and cutover notes](news-status-cutover.md) before changing the running services.
