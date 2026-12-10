# Observing a local review queue

Start the [review service](operations.md) and query the same loopback address as the board. The probes do not run a model, create batches or write to the tracker.

```sh
curl -fsS http://127.0.0.1:8765/healthz
curl -fsS http://127.0.0.1:8765/readyz
curl -fsS http://127.0.0.1:8765/metrics
```

| Request | Meaning | Operator response |
| --- | --- | --- |
| `GET /healthz` | The application answered an HTTP request. | If unreachable, check the process and port before checking the model. |
| `GET /readyz` | A read-only SQLite check found the intended archive signature and at least two non-retired references. SQLite waits up to 200 ms for a lock. | On 503, keep cases in ordinary triage. Check the configured volume, snapshot, lock contention and withdrawals. Never re-enable a withdrawn source to clear a probe. |
| `GET /metrics` | Process-local counters and histograms in Prometheus text format 0.0.4, served independently of SQLite. | Scrape from the same trusted host using the loopback address. |
| `GET /v1/metrics` | Persistent JSON counts of batches, decisions, active feedback and retired references. | Inspect queue composition and compare feedback separately from request retries. |
| `GET /evidence` | Offline studies rendered from aggregate reports, independent of the current queue. | Review evaluations before changing a policy. |

Readiness cannot certify model quality, a writable disk or successful future inference. If readiness passes but batch submissions fail, check the model runtime and storage separately. Retry a 503 with the same batch ID and identical payload after the advertised delay. For an unexpected 500, inspect the batch before attempting a new submission. Preserve a reproducer with synthetic titles.

## Interpret the scrape

- `caselink_start_time_seconds` records application initialisation. Each process starts fresh counters. Run a single worker or scrape each instance independently.
- `caselink_http_requests_total` counts responses by method, registered route template and HTTP status. Retries count as additional requests. A repeated 409 signals stale or conflicting operations. A 422 indicates an invalid payload.
- `caselink_http_request_duration_seconds` counts elapsed time from entry to response headers, including queue work. It excludes client networking and body transfer. Buckets are cumulative. The histogram includes responses of all statuses. Compare it with the error counter when investigating latency.

For example, inspect the proportion of server errors on submissions over five minutes, then the estimated 95th percentile of submission duration. These are diagnostic queries. Set thresholds only after observing representative traffic.

```promql
sum(rate(caselink_http_requests_total{method="POST",route="/v1/batches",status=~"5.."}[5m]))
/
sum(rate(caselink_http_requests_total{method="POST",route="/v1/batches"}[5m]))
```

```promql
histogram_quantile(0.95,
  sum by (le) (rate(caselink_http_request_duration_seconds_bucket{method="POST",route="/v1/batches"}[5m]))
)
```

Series appear on first observation. An absent series can mean no observations. Check scrape health and traffic before interpreting an empty result. Sparse traffic makes quantiles unstable.

## Data boundary

The scrape records only registered templates such as `/v1/batches/{batch}`, the fallback `unmatched`, fixed method categories and status codes. It excludes successful scrape traffic, raw paths, identifiers, query strings, issue text, headers and exception details. Unrecognised HTTP methods map to `OTHER`. Unexpected exceptions before response headers produce a generic 500. The existing JSON metrics include the collection name, so keep them local. Neither endpoint implements access control.

The [loopback tests](../tests/test_telemetry.py) cover missing or changed storage, source retirement, invalid and unavailable requests, unexpected exceptions and cumulative bucket boundaries under concurrent updates.
