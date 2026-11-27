# Integrating the review queue

The application is a **single-user reference implementation**. It binds to loopback and uses one immutable collection per SQLite database. A reviewer can inspect a link without triggering a write to the external ticket system.

## Start from a local archive

Use an approved, de-identified JSON array with at least two earlier tickets. Save it under `.work/history.json` to keep it out of version control.

```json
[
  {"id":"a1","title":"How do I reset the page counter after export?"},
  {"id":"a2","title":"Does the invoice include shipping?"}
]
```

```sh
python -m caselink.fetch encoder
python -m caselink.serve --archive .work/history.json --database .work/state/demo.sqlite
```

The public WordPress demo is described in the [README](../README.md). For an SDK archive, fetch a public history with `python -m caselink.github_source --repo openai-python` and run `python -m caselink.serve --repo openai-python`. The workbench treats the selected archive as past history. The separate retrospective experiment enforces chronological eligibility per issue.

The UI submits up to 256 incoming titles, each up to 512 characters. Keys allow ASCII letters, numbers, dots, dashes and underscores. Start with a letter or digit and keep IDs to 64 characters. Use opaque local IDs that reveal no customer information. The encoder truncates long titles. Supply one access-authorised archive per process, keep incoming and reference cases separate and remove restricted cases from the index before startup.

## Contract

A minimal sample request uses a stable batch ID across retries.

```python
import httpx

client = httpx.Client(base_url="http://127.0.0.1:8765/v1/", trust_env=False, timeout=60)
request = {
    "batch": "day1",
    "capacity": 1,
    "tickets": [{"key":"t1","title":"Resetting the page count after export"}],
}
response = client.post("batches", json=request).raise_for_status()
print(response.json())
```

| Endpoint | Behaviour |
| --- | --- |
| `POST /v1/batches` | Runs the encoder and returns one status per ticket. Capacity ranges from 0 to the smaller of 128 and batch size. Only reviewable items carry reference text. |
| `GET /v1/batches/{batch}` | Reads current decisions, including intervening reviews and withdrawals. |
| `POST /v1/batches/{batch}/feedback` | Accepts a body such as `{"ticket":"t1","source":"a1","outcome":"reject"}`. The human chooses `accept` or `reject` for the exact reference shown. |
| `POST /v1/retire` | Supply `{"source":"a1"}` to disable the source for future queues and invalidate past suggestions. |
| `GET /v1/metrics` | Returns the policy, floor, status counts, active feedback and retired count. Acceptance measures reviewer choice. It does not establish successful resolution. |
| `GET /study` | Opens the separate public benchmark explorer. It reads no local tickets. |

The client can safely repeat an unchanged request after a timeout. A repeated ID with different payload or a stale decision returns 409. A missing item returns 404. Invalid input returns 422 without repeating the input. For a 503, honour `Retry-After` and retry with the same key or continue normal triage. If there is any doubt, read the batch again before showing a suggestion. The OpenAPI schema is at `/openapi.json`.

## What can go wrong

- **A close pair or too little history.** If fewer than two live references exist, return `insufficient_history`. If the lead is below 0.080221, return `ambiguous`. If it clears the floor but cannot fit, return `over_capacity`. Every such case stays in ordinary triage.
- **A retry races with withdrawal.** The encoder runs outside the write lock. A transaction then checks the batch key again, reads retirements, ranks only active sources and saves all decisions together. Withdrawal nulls previous references and excludes old votes from active metrics. Concurrent duplicate requests can repeat inference but commit only once.
- **A reviewer acts on an old screen.** Feedback verifies the active ticket, source and earlier decision inside a transaction. Repeating an identical vote succeeds. A conflicting vote or expired link requires a refresh.
- **The reference set changes.** A fingerprint covers the collection, ordered input, encoder revision, policy and threshold. A different snapshot requires a new database. Apply the removal list to the next archive before reindexing. Old feedback does not transfer automatically.

## Data boundaries

The database retains batch IDs, ticket IDs, a request digest, source keys, scores, statuses, timestamps and votes. It omits title text. Input archives and model vectors are separate files. Only named public benchmark communities receive an automatic embedding cache. A digest can still be sensitive. Retirement prevents further use within the current snapshot. Full deletion requires a clean archive, fresh index and appropriate disposal of old storage, backups and audit records.

Keep this service off shared networks. Before a team pilot, add authenticated identities, permission checks before retrieval and at display time, retention controls, a reviewed export path, bounded work queues, tested restore procedures and an owner for alerts. A single SQLite writer and serialised encoder constrain throughput. The [pilot plan](pilot.md) describes the additional evidence needed before any workflow change.
