# A review button has a cost

A support lead can afford to inspect one proposed reference on five tickets per hundred. Which five, how often should a neural pair model run and what must be true before showing anything? The unit of work is one human inspection. There is no automatic closure.

## Evaluation contract

* Fit a regularised logistic scorer on the ten retrieved candidates per question in the four original development communities. Never insert an omitted positive. Known links are positives. Remaining candidates are weak negatives, so use the result to rank, not as a calibrated probability.
* Learn review order on the two original selection communities from the maximum logit and the lead over the runner-up and next seven. Fit before evaluating. Keep the six original evaluation communities separate. Their earlier results are public, so this is a follow-up on a known split. No globally untouched holdout is implied.
* Compare a low-cost scorer with a version that adds one cross-encoder pass on every shortlisted pair. Baselines use top cosine, top-two margin or the pair model alone. Report rank-one recovery across all queries and matches at a fixed 5% review budget within each community. Resample whole queries within each community, rebuilding queues. Intervals describe those communities, conditional on frozen training. Repeated topics may be correlated.
* Check transfer to the **published** Ask Ubuntu test lists with independent human relevance judgements, including empty-positive lists. Evaluate all methods over the same candidate set, never compare these percentages to retrieval from a full archive. For contextual scoring, fit only on the provided development lists. Check paired differences at the question level. Never treat the labels as resolutions of real support tickets.
* For public GitHub history, treat unlabelled tickets as unknown. Only use strictly earlier opening titles for chronological scoring. The current editable snapshot from the REST connector is a different input for shadow reviews, with no label-based performance claims.

## Operational choice

Prefer the low-cost scorer in shadow mode while the added value of the expensive pass is uncertain. Escalate to a human for decisions. A higher offline score alone cannot trigger deployment. A second-person review, no adverse access events and a prospective workflow test are separate gates. See the [pilot](pilot.md).
