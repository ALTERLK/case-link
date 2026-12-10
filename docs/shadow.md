# From a public issue queue to a blind review

The connector keeps one current snapshot per public repository. This is a local, read-only evaluation. Polling is manual. No customer data or live ticket mutation is needed. Use a trusted workstation, authorised reviewers and a dedicated local working copy.

## Freeze two queues

Install the model dependencies as in the [quick start](../README.md). Replace the date with a short recent window if the public API cannot return the full range. An error ends that refresh without committing partial pages. An existing checkpoint accepts subsequent syncs without the date. Use an unused output directory for each plan and ballot set.

```sh
python -m caselink.fetch encoder
python -m caselink.intake sync openai/openai-agents-python --since 2026-11-22T00:00:00Z --max-pages 10 --bodies
python -m caselink.shadow openai/openai-agents-python --baseline gap --challenge context --out .work/plan
python -m caselink.pilot prepare .work/plan .work/ballots
python -m caselink.pilot check .work/plan .work/ballots
```

Omit `--bodies` and use `--challenge neighbours` to compare the two margins with titles alone. The `lexical` and `hybrid` policies support a BM25 versus learned ranking study. Pick one primary comparison before looking at ratings. Use the default `.work/live` path for the [offline model request preview](adjudicate.md). Checkpoint state and local ballots can contain public issue text. Do not add them to version control.

1. **Restrict retrieval.** The system indexes one repository. For each query it considers only earlier creation times, excluding same-second issues. An append-only index updates document frequency and length statistics on the eligible prefix. Current titles and bodies can include later edits. Use [opening-title replay](experiments.md) for historical evidence.
2. **Propose.** Score each earlier title using lexical and dense retrieval. Merge candidates for the learned scorer. Context scoring requires usable text throughout the shortlist. Its weights transfer from human-judged lists to a different domain and are experimental. The snapshot can include closed issues as references or retrospective queries.
3. **Budget.** Each policy receives floor(N / 20) slots by default or an explicit `--slots N`. Fail if a policy cannot fill its allocation. Pool exact pairs. Sample up to `--controls 8` extra questions without replacement among those skipped by both queues but eligible for the challenger. These controls probe missed opportunities in that stratum only.
4. **Check.** Each review packet contains titles and issue keys, no bodies or policy scores. Distinct permutations, a private manifest and a frozen source digest bind the review to its plan. The digest catches accidental changes, with no protection against deliberate local tampering. Blocks group query creation by UTC date within the repository. Dependencies across dates can invalidate the interval.

## Collect judgements

Recheck permissions and freshness before distribution. Give one authorised reviewer each of `review-a.html` and `review-b.html` in separate workspaces. The [review guide](trial.md) defines labels and disagreements. No real votes ship with this project. The custodian holds the manifest, plan and scope information. Use a third reviewer if a tie-break packet is produced.

```sh
python -m caselink.pilot score .work/plan .work/ballots ratings-a.json ratings-b.json
python -m caselink.pilot score .work/plan .work/ballots ratings-a.json ratings-b.json --adjudication ratings-c.json
```

Use the second command only if disagreement requires adjudication. `pilot` wraps the standalone ballot tool with source and manifest checks before and after scoring. It compares the **local** checkpoint and cannot discover a remote removal by itself. Refresh the checkpoint before review and scoring. Use the [event adapter and full reconciliation](intake.md) for withdrawals. Newer arrivals and metadata-only changes do not interrupt the study. A removal, late addition or changed model input through the frozen creation time invalidates it. Stop, discard obsolete copies and create a new plan. Already exported files cannot be recalled automatically.

The minimum is 20 blocks per policy by default. The [connector example](../reports/intake.json) exercises packet creation with only ten slots per queue and must remain on hold. Longer studies need an agreed collection window and enough independent blocks. A passing review allows a human to consider a controlled pilot. It never runs one automatically.
