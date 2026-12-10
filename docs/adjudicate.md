# Optional second opinion on a shortlist

A support lead may want to check a small set of ambiguous titles without giving the model authority to act. This separate CLI can nominate one earlier issue for a person to inspect, or abstain. It never edits a queue, posts a comment or closes an issue. Keep its output away from reviewers during a blind study.

## Preview offline

Use the live shortlist file at `.work/live/candidates.jsonl`, or try this single invented record in a local JSONL file. Each line has a question and its eligible candidates. The upstream exporter owns chronological eligibility and access checks.

```json
{"key":"project/issues#12","title":"Uploads hang when streaming","pool":[{"key":"project/issues#5","title":"Streaming stalls on upload","methods":["lexical"]}]}
```

```sh
python -m caselink.adjudicate --repo project/issues --model MODEL --input .work/live/candidates.jsonl
```

Replace the repository and model arguments with an exact public repository name and a Responses model that supports Structured Outputs. The preview works without a key. It prints the local ID map, the generation payload and a digest of the plan, including the model, data, endpoint and budget. Treat this output as sensitive because it contains titles.

The command selects the first matching nonempty pools in file order, up to half the HTTP request cap. All pool members are eligible for this separate check, including skipped controls. A fixed hash order prevents the incoming ranking from determining which candidate is first. Each pool permits up to 20 distinct references from the same repository. Self-links, mixed repositories within a selected pool and empty or nonprintable titles fail validation. The title limit is 512 characters.

## What leaves the machine

Only an explicit `--send-public-titles PLAN_SHA256` on the same command enables network access. Replace the placeholder with the full preview digest after checking every selected title and confirming permission to share it. Changed input to a selected request or a changed budget invalidates approval. The flag is the operator's public-data attestation. The CLI cannot verify repository visibility, detect every secret in a title or grant permission. Never pass the digest automatically from a pipeline.

Live mode requires `OPENAI_API_KEY` in the runtime and can incur charges. It sends the question and aliased candidate titles, instructions, model and schema to the OpenAI API. Policy names, issue keys, bodies, scores and comments are excluded. A preflight [input count](https://developers.openai.com/api/reference/resources/responses/subresources/input_tokens/methods/count/) also sends the titles, even if it prevents generation. Generation sets `store=false`. Review the provider's [data controls](https://developers.openai.com/api/docs/guides/your-data) before use.

| Option | Default | Per invocation |
| --- | ---: | --- |
| `--max-requests` | 2 | Even number from 2 to 20, including one count and up to one generation per pool |
| `--max-tokens` | 4096 | Total reservation for generation inputs plus maximum outputs, up to 65536 |
| `--max-output-tokens` | 512 | Maximum per generation, 64 to 4096 and below the total budget |

Each generation reserves the full preflight count plus its output allowance. Unused reservation stays unavailable for that invocation. No automatic retries or redirects occur. Limits reset on each run, including repeat runs of the same plan. These checks cannot guarantee a currency limit or resolve unknown charges after a timeout.

## Interpret a result

The generation uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) with a per-request enum of allowed aliases and an abstention option. Titles appear only in the user data. No tools are provided. Local checks require one completed assistant message and two supporting verbatim spans for a nomination. These checks establish textual provenance. A misleading title or an incorrect semantic match can still pass.

- `review` returns a candidate key and two half-open ranges in Unicode code points. Look up `title[start:end]` in Python on the exact preview snapshot. Recheck access, availability and applicability before relying on it.
- `abstain` returns no candidate. Keep ordinary triage available. Neither outcome counts as a human label.
- Refusal, incomplete output, transport failure, malformed evidence, mismatched token usage or a budget stop ends the run. The affected row has no nomination. The CLI returns 1 for partial runs and 2 for invalid arguments or plans. Preserve the plan and investigate before manually repeating any request.

The live summary reports the plan digest, requests attempted, reserved and observed tokens, elapsed milliseconds per attempted pool, and the stage and outcome. It omits raw model text and provider error bodies. Observed totals can omit unreported usage on failures.

## Verification boundary

`python -m pytest -q tests/test_adjudicate.py` checks the request shape, output validation, failure paths and budget logic with an in-process HTTP transport. There is no live-model accuracy or cost claim. Before testing a model, freeze the shortlist and blind labels. Compare useful links per fixed review budget, wrong nominations, abstentions and total cost on the same pools, including unmatched controls. Keep the incumbent workflow unless the comparison justifies a change.
