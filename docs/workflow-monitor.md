# UniRank workflow monitor

An agent needs one public, credential-free, read-only request per sample.

    curl -fsS https://api.unirank.net/api/v1/operations

Keep the existing v1 data object. workflowVersion 1 adds workflows, scope and window. Check each state before reading counters. missing indicates no usable snapshot, stale suppresses expired values, unconnected indicates no feed. An absent counter or null token value means unknown. Do not substitute zero.

- recent lists up to three finished tasks newest first including blocked and failed tasks. current and queued preview up to three tasks each. active and backlog are counts. completed includes failures. at is Unix seconds. School names come only from the public catalog. seq is the global pilot's local ordinal.
- hours counts finished records across 24 hourly bins, oldest first including the current partial hour. tokenHours uses the same window. tokens sums input and output of recorded calls in these bins. calls counts unique call IDs across the sampled batch. This is partial attribution. Do not add these figures to the shared gateway. data.model.d0 is today's shared usage in Beijing time. Compare h1 and h2 for closed hours.
- Discovery is its own workflow, separate from translation. It reads the ranked catalog queue in `discovery.sqlite`, so total is the ranked catalog pool and is read every sample from the release manifest (`selection.qualityPassedCount`), never hardcoded; enqueued is how many of those schools are already seeded in the queue. completed counts universities with an attempt, not finished ones. failed counts quarantined rows. backlog counts rows with no lease whose retry is already due, and retries counts rows still waiting for a later retry. tokens stays null: the news side records no per-call token usage, so there is nothing to attribute. Do not fill it with a gateway figure.
- Ranking covers the global trial and pilot deduplicated by school, with pilot taking precedence. Profiles cover the fixed validation cohort. Website research has no independent feed. Translation history includes titles and summaries, active slots show task type, and queue previews cover eligible titles. Campus tracks the temporary fill run, inferring the current school from single-lane batch order. photos counts candidates, dailyFailed is separate from this run.
- Update batch roots in backend/status/workflows.py when rotating cohorts. The sampler only reads existing local evidence. The public handler projects approved fields and checks the catalog digest. It never triggers inference.

Run python -B tests/test_workflow_monitor.py. Generate workflow-labels.json alongside the snapshot using Python from the repository root, and verify LABEL_HASH before switching catalog versions.

    import json, hashlib
    from pathlib import Path
    r=json.loads(next(Path('public/data').glob('catalog-*/ranking.json')).read_bytes())['universities']
    raw=json.dumps({x['id']:[x['names'].get('zh',''),x['names']['en']] for x in r},sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
    print(hashlib.sha256(raw).hexdigest())
    Path('workflow-labels.json').write_bytes(raw)

Back up the sampler, handler and snapshot. Install workflows.py before collect.py, check the next sample, then replace serve.py and restart only the status container. Verify the GET before deploying static assets. Roll back by restoring the handler and collector and restarting that container. Legacy clients ignore extra fields.
