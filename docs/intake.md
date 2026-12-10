# Read-only intake for a public GitHub repository

Use this connector to refresh a local reference set for shadow review. GitHub receives only GET requests. No app installation, token, comment, label change or ticket closure is involved. The [GitHub issues API](https://docs.github.com/en/rest/issues/issues#list-repository-issues) includes both tickets and pull requests. The adapter keeps open and closed issues and skips every row with a `pull_request` field.

## Start small

Install the core requirements. Pick a recent UTC start time for a first import. The bound applies to **last update time**, so older issues can appear if they changed recently. Replace the date below for a busy repository. Increase the page limit only if the quota permits it.

```sh
python -m pip install -r requirements-core.txt
python -m caselink.intake sync openai/openai-python --since 2026-12-15T00:00:00Z --max-pages 3
python -m caselink.intake sync openai/openai-python --max-pages 3
```

Each run prints counts and a UTC cursor. The page limit applies to issue pages of up to 100 records each. Each run also reads repository metadata. A page limit error discards all staged pages. Retry a failed first import with a narrower window or a larger budget. Rerun successful imports **without** `--since`. The local connector stores its own cursor.

For a full refresh, omit the date and allow enough pages. This replaces a bounded sample with **all** accessible history. An unauthenticated request budget may be too small for a large repository. If requests are limited, allow the rate limit to reset before retrying.

```sh
python -m caselink.intake sync openai/openai-ruby --full
```

## Read the snapshot

```python
from caselink.intake import load_snapshot

issues = load_snapshot("openai", "openai-python")
print(len(issues))
```

Each repository has a separate local directory under `.work/intake/<owner>/<repo>/`. A committed SQLite checkpoint contains the current records, cursor, repository identity and any withheld issue numbers. The connector exports `issues.json` in ascending order by creation time and number. Rows have this shape, shown with invented text.

```json
[
  {
    "number": 12,
    "created": "2026-05-12T12:00:00Z",
    "updated": "2026-05-13T13:00:00Z",
    "subject": "Page numbers reset after exporting",
    "body": ""
  }
]
```

The checkpoint is authoritative. `load_snapshot` reads it without network calls and repairs a missing or stale JSON export. It returns an empty list if the source is paused or has never been pulled. A local read cannot establish that GitHub still exposes the same records.

Titles are **current** and may include edits made after triage. Never use this snapshot to simulate the text available at opening time. Use the [separate chronological replay](../caselink/temporal.py) for that comparison.

## Apply an event locally

For lower latency between polls, feed one previously verified GitHub [Issues event](https://docs.github.com/en/webhooks/webhook-events-and-payloads#issues) as JSON on standard input. Use the original repository and issue, including the `repository_url`, for a transfer. The adapter assumes a trusted local file. It has no HTTP listener and cannot authenticate senders.

```sh
python -m caselink.intake event example/tools < trusted-event.json
```

In PowerShell, pipe `Get-Content -LiteralPath trusted-event.json -Raw -Encoding utf8` into the same command without the input redirect, using UTF-8 for the pipeline. Events never advance the REST cursor.

| Condition | Result |
| --- | --- |
| Duplicate or older event | Keeps the existing issue. |
| New title or body | Replaces the text when the edit timestamp advances. |
| Conflicting event with identical second | Holds the issue out until REST can resolve it. |
| Deletion or transfer | Withdraws the source and keeps a tombstone even if later responses return a stale copy. |
| Issue absent from a completed full refresh | Removes the issue until REST sees it again. Incremental polling alone cannot infer a deletion. |
| Repository moved, unavailable, archived, private or replaced | Suppresses the active snapshot. Verify the source before a full refresh. A different repository ID cannot inherit the checkpoint. |
| Overlapping event and poll | Rejects a stale commit if the stored revision changed. Retry the affected operation. |
| Rate limit, timeout, malformed page or incomplete pagination | Keeps the last checkpoint. Treat the snapshot as stale until a refresh succeeds. |
| Crash during JSON export | The next local read regenerates the projection from SQLite. |

## Operating limits

- **Freshness.** The adapter uses the server clock from the preflight response and overlaps polls by two minutes. It deduplicates by repository and issue number. GitHub can change records during pagination. Deleted issues can disappear from the stream, so reconcile periodically with a complete refresh. A busy repository can still require another sweep.
- **Downstream copies.** Recheck that both source and incoming ticket are current before displaying or accepting a link. An existing index or exported ballot does not change automatically. Invalidate affected links, retire removed references and rebuild changed indexes. See [queue operations](operations.md).
- **Data minimisation.** Local titles are capped at 512 characters. `--bodies` explicitly enables snippets up to 1,500 characters. Keep that option consistent across polls or use `--full` to change it. The filter drops common contact strings, URLs, fenced code and selected configuration lines. It cannot guarantee anonymity. Review free text before use. Keep data, backups and event files out of source control and dispose of them according to the approved retention period.
- **Scale.** A refresh stages records in memory and commits the repository as one local snapshot. Use it for bounded, single-machine work. It offers no multi-user access control or service availability guarantee.

Run `python -m pytest -q tests/test_intake.py` for offline checks using invented fixtures. These exercise interrupted exports, concurrent edits, partial pagination, rate limits, destructive source events, scope isolation and body retention without contacting GitHub.
