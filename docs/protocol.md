# Evaluation plan

## Decision

For a queue of possible duplicate questions, a reviewer can inspect **one proposed link for 5% of the incoming titles**. Which titles should get those slots? A link means a pointer for a person to inspect. Nobody closes a case automatically.

The 5% budget is an operating assumption for this study. It is not a measured staffing level. Count a match only if the single candidate is in the query's relevance set. An unlisted candidate can still be useful. The labels measure link recovery, not resolution or staff time.

## Selection and test

Use the [BEIR release of CQADupStack](https://huggingface.co/datasets/BeIR/cqadupstack) and its [links](https://huggingface.co/datasets/BeIR/cqadupstack-qrels). Each community has its own index. Input is a title on both sides. Do not read bodies or tags. They can contain duplicate notices. The archived corpus is static and carries no time-order guarantee.

| Role | Communities | Queries |
| --- | --- | ---: |
| Method development | Android, English, Programmers, Webmasters | 3,651 |
| Policy selection | Gaming, Stats | 2,247 |
| Final evaluation | GIS, Mathematica, Physics, TeX, Unix, WordPress | 7,247 |

Initial exploration included a lexical ranker, reciprocal rank fusion, two cross-encoders, logistic models on candidate scores and a correction for densely populated parts of the index. The shipped policy needs no fitted classifier. Treat all six development and selection communities as seen. The other six are held out from policy selection. The encoders are public pretrained checkpoints. Training-set overlap with public posts is unknown.

**Primary comparison.** Keep the top BGE title the same. Sort queries within each community by the cosine gap between first and second instead of sorting by the highest cosine. Take the first floor(n / 20) in each queue. Sum correct links and slots across communities. Break ties by saved input order. Also report 1%, 10% and 20%, plus the best score minus the mean of ranks two through eight. Run a paired bootstrap with 5,000 resamples stratified by community. In each resample rebuild both queues at the same budget. Report percentile intervals for the difference. Repeated references to a single canonical title can create dependence. The interval describes uncertainty over these queries under this fixed mix.

**Retrieval controls.** Report top-one and top-five hit counts for BM25, BGE-small-en-v1.5, reciprocal rank fusion (k = 20, depth 60 per channel) and a Quora DistilRoBERTa cross-encoder over ten candidates. That pool reserves the first three from each channel and fills remaining slots by fusion. No model is selected on the final communities. Include a sensitivity check without exact title pairs and without queries with more than ten target links.

**Missing evidence.** Hide all labelled targets for each query and recompute the two best remaining matches. For each method, use the cutoff that selected the original 5% in that community. Report how often a candidate still clears this fixed cutoff. Also report a 50/50 paired stress mix of full and masked rows. Masked rows receive no match credit. These are simulations of missing history, not independent observations or proof that all other titles are irrelevant.

**Operating mode.** The service also supports an absolute minimum gap to leave slots empty. Set its default to the 90th percentile of gaps on the two selection communities, pooled and rounded to six decimal places. Keep the pure, fixed-budget comparison separate from this stricter queue. Leave final review with the operator.

## External check

Use the issue tracker for the official Python, Node, Go, Java, .NET, Ruby and two Agents SDKs under the OpenAI organisation. Include issues created before 2026-12-22 UTC. Use the opening title (first rename event's previous title when available). A candidate must be in the same repository and **strictly earlier** than the query. No issue text, labels, links, author IDs, comments or later edits enter retrieval. Count only explicit duplicate closures that link to a resolvable earlier issue. Report missing targets, self or later targets, and the number of known matches recovered at ranks one and five. Measure all other issues only as traffic. They are not verified negatives. The live API can change after collection. Use the frozen model and no SDK-specific adjustments.

This is a retrospective study of public data. No requests are sent to an issue tracker to post, change or close anything.
