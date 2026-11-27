# Case Link

A support team can check **360 out of 7,247 questions**. Which ones should it review?

Case Link proposes one related discussion for a person to inspect. A local FastAPI service enforces a review budget, records feedback and invalidates stale suggestions. Nothing is posted to a support system.

[Decision memo](docs/pilot.md) · [Evaluation plan](docs/protocol.md) · [Reproduce the study](docs/reproduce.md) · [API and operations](docs/operations.md)

## The result that changed the queue

The nearest title can look very convincing even when several other titles score almost as well. So the main comparison holds the encoder, candidate and review capacity fixed. It changes only **which questions reach a person**.

| How to prioritise questions | Labelled links recovered | Share of 360 slots |
| --- | ---: | ---: |
| Highest cosine similarity | 197 | 54.7% |
| Highest BM25 score, using the BM25 candidate | 202 | 56.1% |
| **Gap between first and second place** | **239** | **66.4%** |
| First place minus the mean of ranks 2–8 | 246 | 68.3% |

The top-two gap recovered **42 more links** than raw similarity across six held-out communities. Each community improved. The paired 95% bootstrap interval for the difference was +6.11 to +16.11 percentage points. The last row beat the gap by seven links on this split. Its advantage was uncertain, and the top-two rule had won on the selection communities. Both deserve testing on new traffic.

[Full-sort audit](reports/audit.json) · [Benchmark results](reports/benchmark.json)

The two main queues shared 181 slots. Across the other 179, the gap rule gained 101 correct links and gave up 59. TeX accounted for 23 of the 42 net gains. The study uses **title-only public data** with at least one known duplicate per question. It cannot establish live precision or time saved.

## Try the results without installing a model

With Python 3.12, run this from the repository root.

```sh
python -m caselink.brief
```

Open `.work/brief.html` in a browser. Switch communities and budgets to compare the four queues. The exported page works offline and contains only aggregate counts.

## Run the review workbench

In a fresh Python 3.12 environment, install PyTorch for your platform. The following example uses the CPU build.

```sh
python -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python -m caselink.fetch demo
python -m caselink.serve --community wordpress
```

Open [the local workbench](http://127.0.0.1:8765/), select **Load examples**, then **Build queue**. Accept or reject a proposed link. The first start embeds the archive and may take several minutes on a CPU. The demo fetches one community and a small encoder, about 160 MB in total. No inference API key is needed.

The service uses a minimum gap as well as a capacity limit, so some slots can stay empty. The table above uses fixed budgets with no minimum. See the [integration guide](docs/operations.md) for a local JSON archive, retries and changes to the source collection.

## Two checks outside the main comparison

**Would it find an earlier issue?** A [chronological replay](reports/sdk.json) used 5,630 opening titles across eight public OpenAI SDK repositories. Of 87 issues marked as duplicates, 57 linked to an identifiable earlier issue in the same repository. BGE put that issue first on **25 of 57** versus **11 of 57** for BM25. The other tickets have incomplete labels. This comparison measures retrieval, independently of the review policy. It uses public history only and implies no affiliation or deployment.

**Would the workflow survive a retry?** A [local HTTP replay](reports/runtime.json) sent all 7,247 held-out questions through the workbench in 60 batches. All 60 immediate retries returned identical JSON. Each of six simulated withdrawals made the corresponding stale approval fail. With per-batch rounding and a minimum gap, 298 of 337 slots were used and 208 suggestions recovered a labelled link.

## Test without model downloads

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
ruff format --check .
```

The tests cover data boundaries, ranking and abstention, historical eligibility, paired resampling, concurrent submissions, conflicting reviews, withdrawal during inference, transaction rollback and HTTP behaviour. Inputs, checkpoints, caches and databases stay outside version control. See [sources and attribution](docs/reproduce.md#sources).
