# Reproduce the decision

Use a clean Python 3.12 checkout. Keep model caches, local issue snapshots and study folders under `.work/`. The numerical paths do not require an inference API. They write to the corresponding reports and replace fitted model JSON, so use a separate checkout for each device.

```sh
python -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt -r requirements-dev.txt
python scripts/ci_check.py
```

## Human relevance and body context

```sh
python -m caselink.fetch models
python -m caselink.context --device cpu
```

The [Ask Ubuntu corpus](https://github.com/taolei87/askubuntu/tree/4d0a9169ef0bfa4c93ff1aa9f25bc426a7fa559e) by Lei and collaborators provides tokenised user questions, development and test relevance labels and a supplied Lucene order. The fetcher checks three pinned file digests. Data originates from Ask Ubuntu contributors. See the source for attribution and terms. This repository distributes no question text from that dataset.

Each question has 20 candidates, ordered by the source search engine. The experiment reranks fixed pools, never retrieving from a larger archive. Fit individual logistic models on all 4,000 development pairs. Inputs include cosine between the two titles, body vectors and cross-field comparisons, title token overlap, version mismatch and code-token overlap. The title-only control uses only title-derived features. A final variant adds a title-pair logit. Scaling uses development data only. Coefficients fold the standardisation into a linear weight vector and intercept so deployments need no serialised training objects.

The encoder reads up to 64 tokens per field. The implementation removes long numeric IDs and truncates before common duplicate notices and URL prefixes, including tokenised variants. It substitutes the title for empty cleaned bodies in this benchmark. These heuristics do not establish the text as it appeared at posting time. Live context ranking instead skips incomplete shortlists. The supplied 20 and the live top ten are different candidate distributions.

Report top-one hits across all 200 test queries and mean average precision on the 186 answerable pools. The supplied ordering breaks exact ties. Resample 200 whole questions with replacement 10,000 times for paired percentile intervals. [The output](../reports/context.json) counts duplicate document IDs across splits, reversed pairs and a sensitivity subset. The supplemental threshold and overlap checks were added after an initial evaluation. Treat them as diagnostics. A median-of-development-maxima threshold probes willingness to abstain when there is no labelled answer. The fixed-capacity comparisons do not apply this threshold.

## Weakly supervised reranking and the review budget

```sh
python -m caselink.fetch
python -m caselink.encode --split all --device cpu
python -m caselink.mining --split all --device cpu
python -m caselink.learn
```

[Mining](../caselink/mining.py) searches the full title collection in each community. Shortlists preserve up to three dense and three lexical results and fill remaining places with reciprocal rank fusion. Models see ten candidates. The ranker uses title similarity, BM25 strength, inverse ranks, bidirectional term coverage, token overlap, length ratio, versions and technical terms. The full variant adds the pair logit. No supplied duplicate link enters candidate generation. Positive labels may be missing from a shortlist.

Fit two fixed regularised logistic models per policy. The first scores pairs on 36,510 mined examples including 2,220 labelled links. The second scores questions on 2,247 separate selection examples. The unlabelled pairs serve as weak negatives. Order by the second score and spend 5% per community, rounding down. On each of 5,000 paired draws, resample questions inside communities and rebuild queues. Counts and paired intervals are in [learning.json](../reports/learning.json). The [initial benchmark, exact audit and model sources](reproduce.md) provide the prior comparisons. This follow-up reuses its published evaluation split. Scores can shift slightly with hardware or floating point ties.

## Public issue history

```sh
python -m caselink.fetch encoder
python -m caselink.github_source
python -m caselink.temporal --device cpu
python -m caselink.transfer --device cpu
```

The historical reader uses the GitHub CLI with read access. [Original eligibility rules](reproduce.md#real-issue-histories) apply. The transfer replay uses [the shadow engine](../caselink/shadow.py) with original titles and no body. Prefix BM25 updates incrementally. Only the grader receives duplicate labels. [Counts](../reports/transfer.json) include workload and verified recoveries. For a separate current-snapshot integration run see the [shadow guide](shadow.md). The public service and labels change over time. The connector summary records a dated run and does not serve as a stable accuracy benchmark.

## Concurrent retry drill

```sh
python -m caselink.fetch demo
python -m caselink.drill --device cpu
```

Use a warm encoder and eight loopback HTTP workers. Every run submits the first 512 WordPress queries as paired copies of 64 batches of eight. Both paths check the database before and after inference. The independent path bypasses just the per-batch lock. Alternate the order AB, BA, AB. The p95 is over all 128 submissions per run, including waits and retries. Compare the median of three run-level p95 values. Exclude initial indexing, conflict probes, restart and withdrawal checks from timing. A clean reopen creates a new queue and server in the same process. It does not simulate abrupt power loss. The [report](../reports/drill.json) records counts as well as timing.

The reference CPU drill ran on Windows with Python 3.12.3, PyTorch 2.7.1 CPU, OMP threads 4, MKL and OpenBLAS threads 2. Ranking reports used an RTX 3060 Laptop GPU, PyTorch 2.3.0 with CUDA 12.1, Transformers 4.48.3, NumPy 1.26.3 for GPU inference and 1.26.4 for the CPU fitting pass. Install the PyTorch version appropriate to your accelerator and replace the device argument to repeat the ranking runs on GPU.

## Inspect the results

```sh
python -m caselink.evidence
```

This reads the checked-in aggregate reports and writes the self-contained [dashboard](evidence.html). For a refreshed comparison, first regenerate the [initial reports](reproduce.md), the follow-up ranking and context reports on a consistent device. The dashboard rejects incompatible baselines. Regression tests pin the published snapshot, so review changed results before updating any expectations.
