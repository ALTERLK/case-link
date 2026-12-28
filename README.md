# Case Link

Case Link finds pairs of GitHub issues that may describe the same problem and queues them for a maintainer to confirm or discard. It reads public issues. It cannot comment on them or close them.

[Try it in the browser](https://alterlk.github.io/case-link/) with three invented pairs, or enter a public repository to compare its recent issue titles. [docs/preview.md](docs/preview.md) explains how the pairs are chosen and what happens to your answers.

A team can only check a few suggestions, so the order of the queue matters. On 7,247 held-out Stack Exchange questions with time for 360 reviews, adding a cross-encoder to the learned ranker raised first-place matches from 1,242 to 1,253 but cut the labelled links found from 229 to 220. Sorting by the gap between the top two scores found 239, and that is the default. The [decision memo](docs/results.md) has the full comparison, [docs/experiments.md](docs/experiments.md) the steps to reproduce it.

[![Review capacity, ranking alternatives and the deployment decision](docs/evidence.png)](docs/results.md)

## What changed after testing

| Question | Measured result | Decision |
| --- | --- | --- |
| Should we run a cross-encoder on every shortlist? | With 360 reviews on 7,247 holdout questions, the learned model with a pair encoder found 220 labelled links. A simple top-two margin found 239, raw similarity 197 and a neighbourhood margin 246. | Keep the cheap margin as the service default. Test the other margin in shadow. |
| Is it worth reading the body? | On 200 human-judged Ask Ubuntu lists, the contextual ranker put a relevant entry first on 139, versus 129 for title embeddings and 100 for the supplied Lucene order. | The title comparison remains uncertain. Keep body ingestion opt-in. |
| What happens when a client retries before inference finishes? | In an eight-client CPU drill, coalescing simultaneous duplicate requests cut encoder calls from 128 to 64. Median run p95 fell from 613 to 371 ms. All 64 batches survived reopening in every run. | Keep the per-key lock and the durable database check. Measure again at the actual retry rate. |

A [chronological replay](reports/transfer.json) tested 5,630 public issues across eight SDK repositories. A separate [connector check](reports/intake.json) read 208 public issues and produced 26 distinct pairs for blind review. These are engineering tests. No customer adoption, ticket resolution or labour savings are inferred.

## Explore without an account

Try one suggestion on an invented example or load issues from a public repository you know. The [browser preview](https://alterlk.github.io/case-link/) uses a local title search for recent issues. It can also display a selected shortlist. You decide whether to share feedback. No repository changes or sign-in are required to review.

Open [docs/evidence.html](docs/evidence.html) locally after cloning, or [download it](https://github.com/ALTERLK/case-link/raw/refs/heads/main/docs/evidence.html). Everything the interactive report uses is embedded in the file. Switch budget, domain, model and replay depth. To try a ballot using invented tickets, install the core dependencies in a Python 3.12 environment and run the following command.

```sh
python -m pip install -r requirements-core.txt
python -m caselink.trial demo .work/practice
```

Open `.work/practice/review-a.html`. Save a rating and resume it. The ballot hides scores and method names, so they cannot influence the rating. Practice cannot authorise a pilot.

## Run the local queue

```sh
python -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python -m caselink.fetch demo
python -m caselink.serve --community wordpress
```

Open [the workbench](http://127.0.0.1:8765/), choose **Load examples** and **Build queue**. The first launch embeds a public archive. Fetching data and weights requires about 160 MB of downloads. The server is single-user and loopback-only by default. It needs no inference key.

## How the pieces connect

```mermaid
flowchart LR
  A[Public GitHub issues] --> B[Versioned local snapshot]
  B --> C[Earlier issues in same repo]
  C --> D[Lexical and dense retrieval]
  D --> E[Two fixed review budgets]
  E --> F[Blind ballots and skipped controls]
  F --> G[Disputes and release checks]
  D --> H[Optional title-only model review]
  I[Static archive] --> J[FastAPI workbench]
  J --> K[SQLite decisions and withdrawals]
```

The shadow study reads current issue snapshots. The workbench exercises interactive feedback on a fixed archive. The [optional second opinion](docs/adjudicate.md) previews a bounded Responses API request offline. Sending requires separate explicit approval. Optional model outputs stay out of the blind ballots.

| For | Start here |
| --- | --- |
| Support lead | [Pilot design](docs/pilot.md) and [operator decision](docs/results.md) |
| Evaluator | [Frozen policies](docs/design.md), [reproduction](docs/experiments.md) and [review rules](docs/trial.md) |
| Engineer | [Read-only intake](docs/intake.md), [snapshot checks](docs/shadow.md) and [queue API](docs/operations.md) |
| Operator | [Docker](docs/container.md), [health and metrics](docs/telemetry.md) and [fault drill](caselink/drill.py) |

## Check the implementation

```sh
python -m pip install -r requirements-dev.txt
python scripts/ci_check.py
```

CI checks the code, local HTTP behaviour, model-independent fixtures and report consistency. The heavier [reproduction runs](docs/experiments.md) require separate downloads. Public source data, issue bodies, models, ballots and databases remain outside version control. See [data and model credits](docs/reproduce.md#sources) and the [Ask Ubuntu source](https://github.com/taolei87/askubuntu).

## Licence

[MIT](LICENSE) for the code. The public issues and question archives belong to their authors, see [the sources](docs/reproduce.md#sources).
