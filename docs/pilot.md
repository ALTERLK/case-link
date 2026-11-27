# Decision memo for a support lead

**Recommendation — run in shadow mode.** Compare the suggestions with existing triage before showing them to agents. Leave every customer ticket open. The first decision is whether a link saves a reviewer enough work to justify inspecting it.

## What we would change

Today a reviewer may search for an older issue after reading a new one. Case Link can put one possible reference next to the new title. A high similarity score alone can put many generic titles first. The proposed queue favours a clear lead over the runner-up. The reviewer retains the decision and can ignore or reject the link.

Consider two illustrative score pairs. A title scoring 0.94 and 0.93 may describe a common error with several causes. Another scoring 0.88 and 0.73 has a more distinctive match. With one review slot, the gap rule presents the second title. Neither score tells us that the fix still applies.

## Evidence for the decision

| Weekly capacity assumption | Slots across six archives | Matches by similarity | Matches by gap | Extra matches |
| --- | ---: | ---: | ---: | ---: |
| 1 in 100 | 70 | 58 | 62 | 4 |
| 1 in 20 | 360 | 197 | 239 | 42 |
| 1 in 10 | 722 | 311 | 396 | 85 |
| 1 in 5 | 1,447 | 484 | 605 | 121 |

The counts use the same 7,247 offline queries at every budget. Doubling the budget from 5% to 10% adds 362 reviews for 157 additional known links. The lead should ask whether those extra reviews beat ordinary search. This calculation gives no evidence of minutes or money saved.

**Reasons to limit exposure**

- Every benchmark query has at least one labelled match. When all labelled targets were deliberately hidden, 154 queries still cleared the gap thresholds from the original queues. An apparently clear winner can be wrong.
- Results vary by domain. At the 5% budget, the gain was one link in GIS and 23 in TeX. A method comparing seven neighbours found 246 links overall, seven more than the proposed default. The paired interval for that difference includes zero.
- In a separate chronological check on public SDK issues, 30 of 57 confirmed duplicates missed at rank one under both lexical and semantic retrieval. A duplicate title can describe a different version, platform or root cause.

## Proposed pilot

1. **Agree on the decision.** Support operations defines a useful link as one that points to the same underlying issue and a still-applicable explanation. Engineering records archive version and eligible groups. The data owner approves title handling, retention, access boundaries and the removal process before any customer data enters the service.
2. **Collect a prospective sample.** Use a single approved queue. Run raw similarity, top-two gap and the seven-neighbour comparison on identical incoming batches at the same capacity. Pool and deduplicate their suggestions. Add a random sample of skipped cases. Hide scores and methods from reviewers. Two reviewers independently mark useful, misleading, unresolved, or inaccessible. Adjudicate disagreements and report the undecided share. Count unresolved cases as misses in the conservative estimate.
3. **Decide whether to expose links.** Compare useful links per 100 slots with paired uncertainty by day and issue family. Require the lower 95% bound on improvement over the existing method to exceed zero. Examine excluded cases, language and version slices before expanding. Stop immediately for an inaccessible reference, a retired source that surfaces again or a write to the ticketing system.
4. **Measure actual impact.** If shadow review passes, randomise eligible cases between the normal workflow and optional suggestions, with repeat cases kept together. Predefine the observation window, sample size and acceptable change in reopen rate with support operations. Track active handling time including review cost, reopen and escalation rates, and weekly reuse by eligible reviewers. Keep the baseline if time saved is inconclusive or a quality guardrail fails.

**Rollback** — disable suggestions and continue normal triage. Retire affected references, verify the stale-review test, and replay the affected cohort before enabling the queue again. The reviewer never needs Case Link to finish a case.

These are proposed pilot criteria. The repository contains public-data experiments and a single-user local implementation. No customer pilot, handling-time improvement or adoption figure is claimed.
