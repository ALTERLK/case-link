# Would a maintainer use the link?

The offline [pilot plan](pilot.md) starts with independent judgments. This tool
compares two frozen queues at equal review capacity. It produces HTML packets
for two reviewers, a third packet for disagreements and a local aggregate report.
No account, model or ticketing connection is needed to run the ballots.

## Practice in one minute

Install the core dependencies and run this command from the project root.

```sh
python -m caselink.trial demo .work/example
```

Open `.work/example/review-a.html` in a browser. Rate a pair, save the JSON,
reopen the same packet and choose **Resume**. Five pairs use invented titles.
No ratings come with the example. Practice always returns `hold`.

## Freeze the review

Before reading any outcomes, agree on the review budget, primary methods,
sampling window, control selection, independent blocks, stopping rules and
minimum sample size. Assign reviewers with permission to see **every** included
reference. Keep each access boundary in a separate study. Exclude retired
sources and do not include real user identifiers or sensitive titles.

```sh
python -m caselink.trial prepare .work/live/candidates.jsonl .work/study --baseline lexical --challenge hybrid --clusters 20
```

Use a new output directory each time. Input is UTF-8 JSON Lines, one object
per query. Here are two illustrative rows.

```json
{"key":"demo/desk#20","title":"Export lost accents","cluster":"desk-01","pool":[{"key":"demo/desk#6","title":"CSV encoding","methods":["lexical","hybrid"]}]}
{"key":"demo/desk#22","title":"Filter ignores timezone","cluster":"desk-02","pool":[{"key":"demo/desk#9","title":"Wrong local date","methods":[]}]}
```

- Give each issue a stable key and a consistent title. Include only eligible earlier
  targets from the approved archive. The upstream selector enforces chronology.
- Put **all** proposals for one query in its pool. Each policy can select one
  target at most. The exporter merges repeated pairs, even across policies.
- A target with `methods: []` is a control. Sample at least one query skipped by
  every policy, then supply a plausible candidate for review. An empty pool
  contributes no ratings. Keep the sampling frame and inclusion probabilities
  separately. The count of input queries can exclude unsampled traffic.
- A cluster should keep dependent cases together. Repository and UTC day are a
  starting point. Group repeat incidents across days if needed. The CLI checks
  block counts but cannot establish independence.

## Conduct independent reviews

The study owner keeps `manifest.json` private. Give `review-a.html` to one reviewer
and `review-b.html` to another. Each packet contains the same pairs in independently
shuffled order. Reviewers see titles and source keys. Method names, control flags,
scores and the other reviewer's judgments are hidden. The analyst knows the
comparison. The tool cannot attest to reviewer identity or independence.

Check source evidence through approved channels. A matching title alone rarely
settles a case. Each reviewer decides independently.

| Key | Rating | Evidence |
| --- | --- | --- |
| 1 | Useful | Same underlying issue and still applicable guidance |
| 2 | Misleading | Different cause, incompatible version or stale fix |
| 3 | Unresolved | Available evidence is insufficient |
| 4 | Inaccessible | Missing or restricted source. Stop and alert the owner |

Arrow keys move between pairs. **Save ratings** downloads a JSON file containing
opaque IDs and labels. Save before closing. Keep only the latest file for each
packet. The page makes no network requests. HTML packets include all issue
titles and keys in plain text, even when navigation stops. They cannot be
remotely revoked. If access changes, stop all reviews, retire the copies and
regenerate the study. Keep the manifest, ballots and returns off Git and apply
the agreed retention period.

## Resolve disagreements

Place the returned files in the study directory, then run the comparison.

```sh
python -m caselink.trial score .work/study .work/study/ratings-a.json .work/study/ratings-b.json
```

The CLI prints JSON. `incomplete_primary_ratings` keeps the decision on hold.
When complete ballots disagree and no access stop occurred, the command emits
`review-c.html` containing the disputed pairs. An independent adjudicator sees
neither original vote. Their decision resolves each dispute. Return that packet's
ratings and run the following command.

```sh
python -m caselink.trial score .work/study .work/study/ratings-a.json .work/study/ratings-b.json --adjudication .work/study/ratings-c.json --report .work/study/result.json
```

Omit `--adjudication` if all judgments agree. The optional `--report` creates a new
aggregate file and refuses to overwrite an existing file. Changing the manifest
invalidates the ballots. Changing primary votes invalidates earlier adjudication.
Keep the study owner and reviewers separate until adjudication finishes.

## Read the decision

- **Agreement** uses the two original votes on jointly rated pairs. Inspect
  `votes_a_by_b` for disagreement patterns. A missing vote stays pending.
- **Useful per 100** counts only agreed or adjudicated useful links, divided by
  all slots used by that policy. Unresolved cases and pending pairs earn zero.
  A shared pair is rated once per reviewer and credited to both methods.
  Controls appear separately. Useful links among skipped controls signal
  possible missed opportunities. They cannot establish overall recall.
- **Difference** is the challenge rate minus the baseline rate, in percentage
  points. Only this preselected contrast is tested. Other queues are descriptive.
  A paired block bootstrap draws the same blocks with replacement for both
  methods, recomputes each ratio and reports the 2.5th and 97.5th percentiles
  across 5,000 draws with seed 4917. It conditions on the frozen recommendations.
  It omits uncertainty from tuning, reviewer selection and reranking future queues.
- **Hold** applies for practice, missing ballots or adjudication, any inaccessible
  item, absent skipped controls, unequal or empty primary budgets, missing block IDs
  or insufficient blocks per policy. The default minimum of 20 is an operational
  screen. Determine power and representativeness separately. Fewer than 99% valid
  draws, a degenerate interval, a lower bound at or below zero, or a higher
  misleading count for the challenge also trigger a hold.
- **Eligible for pilot review** (`eligible_for_pilot_review`) invites a human
  decision on a limited trial. Review missed cases, unresolved rates, reviewer
  agreement and per-group outcomes first. No ticket is updated. Measuring
  handling time, reopen rates, reuse or business value requires a separate
  prospective trial with the operating team.
