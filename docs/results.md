# Should a support lead turn on suggested links?

**Decision · Keep ordinary triage in place.** Run a side-by-side study with two reviewers first. A suggestion should save search time without leading a reviewer towards the wrong fix. Even a perfect match on a historic discussion cannot authorise closing a new request.

[Interactive report](https://github.com/ALTERLK/case-link/raw/refs/heads/main/docs/evidence.html) · [Check the experiments](experiments.md) · [Run a review](shadow.md)

## 1. Spend the review budget where ranking is decisive

Suppose the best title scores 0.94 and the runner-up 0.93. Another scores 0.88 against 0.73. Ranking by the gap prioritises the second case. Both are still proposals. A high score on a vague error message can be a poor use of time.

| Policy on six evaluation communities | Matches in 360 reviews | Matched slots |
| --- | ---: | ---: |
| Raw cosine | 197 | 54.7% |
| BM25 using its own candidate | 202 | 56.1% |
| Top-two margin | 239 | 66.4% |
| Top score minus mean of next seven | 246 | 68.3% |
| Learned pair and queue scoring | 229 | 63.6% |
| Learned scoring with cross-encoder | 220 | 61.1% |

The top-two queue replaced 179 of the raw queue's slots, gained 101 links and gave up 59. Its 42 additional links correspond to **11.7 percentage points** with a paired 95% interval of +6.11 to +16.11. TeX contributed 23 of those 42. The neighbourhood score lost in selection and won here. The gap-versus-neighbour interval includes zero. [Full-sort audit](../reports/audit.json) · [Benchmark](../reports/benchmark.json)

A more expensive scorer can improve global ranking and still hurt the queue. Adding a cross-encoder to the learned model increased total first-place matches from 1,242 to 1,253 but reduced matches under the cap by nine. Worse, only **2,659 of 7,247** shortlists included a labelled answer at all. Reranking alone cannot recover the other 4,588. This is a reason to test better candidate generation before buying more pair inference. [Learned policy report](../reports/learning.json)

## 2. Is the text worth collecting?

On independent [Ask Ubuntu relevance judgements](https://github.com/taolei87/askubuntu), the body-aware model put a relevant result first for 139/200 questions. The supplied Lucene order achieved 100, title vectors 129, a fitted title-only model 132, and the body model with a pair encoder 141. A relevant discussion may still need a different resolution.

The gain over Lucene was 19.5 points (paired 95% interval +11.5 to +27.5). Against the fitted title model, the gain was 3.5 points (−2.5 to +9.5). The latter comparison isolates the extra context more closely. It does not establish a reliable win. Excluding queries whose ID or normalised title appeared anywhere in development left 190 questions and 132 versus 125 hits. Candidate documents can still overlap.

A development-derived threshold suggested 98 links and matched 82, including one erroneous suggestion among the 14 queries with no relevant candidate. When every known relevant entry was removed, **43 of 193** lists with negatives still produced a suggestion. This stress test fixes the surviving entries rather than retrieving replacements. Keep the human decision and the option to skip. [Context report](../reports/context.json)

## 3. Would these results transfer?

A public issue replay used 5,630 opening titles from eight OpenAI SDK repositories. Only 57 duplicate links could be graded against a strictly earlier issue in the same repository. Dense retrieval and the learned hybrid each recovered 25 at rank one, versus 11 for BM25. Under a retrospective 5% budget, the margin queue recovered seven verified targets and the learned hybrid four. Unlabelled cases have unknown relevance, so dividing by all slots would misstate precision. [Chronological report](../reports/transfer.json)

A separate read-only import from the public Agents Python repository retained 208 issues and excluded 661 pull requests. Ten slots per method produced 18 distinct proposals, plus eight sampled controls. No one has rated these packets. The sample also cannot meet the 20-block minimum. Its purpose is to check that the integration works. [Connector run](../reports/intake.json)

## 4. A performance change worth keeping

An early retry could pass the database lookup before the first request had committed. The transaction prevented duplicate writes, yet both calls could run the encoder. A per-batch lock now lets followers reread committed results. The database still arbitrates independent processes. A withdrawal during inference can invalidate a reference before it reaches the response.

| Eight-client loopback drill | Independent requests | Coalesced retries |
| --- | ---: | ---: |
| Encoder calls per run | 128 | 64 |
| Median of per-run p95 latencies | 613.1 ms | 370.7 ms |
| Median elapsed time | 8.95 s | 5.00 s |

Each run submitted 64 batches of eight WordPress titles twice, with an intentionally extreme retry rate. Across six runs the decisions were identical, all batches survived a server and database reopen, changed payloads were rejected and no withdrawn suggestion could be approved. Forcing one review per batch exercised withdrawals. These CPU results are specific to the local workload. [Raw run summaries](../reports/drill.json) · [Service](../caselink/service.py)

## What would change the decision?

Freeze the baseline before collecting reviewer judgements. Check coverage by version, language and queue. Require a positive lower bound for useful links, no increase in misleading suggestions and no access incidents. Only then test optional suggestions against ordinary search. Include review time, reopen rates, escalations and repeat usage. Disable suggestions immediately if a withdrawn source appears. [Pilot protocol](pilot.md)
