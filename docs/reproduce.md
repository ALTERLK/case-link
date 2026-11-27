# Reproducing the experiments

The [evaluation plan](protocol.md) sets the community split, primary comparison, sensitivity analyses and public issue cohort. The [decision memo](pilot.md) translates these into a proposed pilot. No step needs a hosted model, an external inference account or access to private tickets.

## Environment

Run commands from the repository root in a new Python 3.12 environment. Install PyTorch for your device, then `python -m pip install -r requirements.txt`. The [README](../README.md) includes a CPU example. Use `--device cuda` only with a compatible installation. The offline results here used Python 3.12.3, PyTorch 2.3.0+cu121, a GeForce RTX 3060 Laptop GPU, Transformers 4.48.3 and the pinned scientific stack on Windows. The embedding model uses the normalised CLS vector, a 64-token title limit and no prompt prefix. The pair scorer truncates at 128 tokens. CUDA inference uses half precision. The cache stores float16 and scoring uses float32.

Allow several gigabytes for the environment and local files. Run different devices in separate working copies. The cache key covers ordered IDs, titles, encoder revision, pooling and title limit. It intentionally does not distinguish the device. Small numerical changes can move tied titles or borderline scores. The tables in `reports/` are the reference run. Reproduction commands replace the corresponding reports in the working copy.

## Main comparison

```sh
python -m caselink.fetch
python -m caselink.encode --split all --device cpu
python -m caselink.build --split all --device cpu
python -m caselink.metrics
python -m caselink.audit
```

1. The fetcher checks downloaded files against [49 pinned digests](../caselink/checksums.json). It reuses verified files. The full study fetches all twelve question archives, relevance labels and two checkpoints. `fetch demo` restricts the inputs to WordPress and BGE. `fetch encoder` gets BGE only.
2. The encoder creates per-community vectors. The builder computes top-one and top-five matches for BM25, BGE, reciprocal rank fusion and a cross-encoder. It also records the signals used to allocate review slots. Signals never cross community boundaries.
3. The metrics pass derives the default gap floor from the two selection communities. It computes the [main results](../reports/benchmark.json), including 5,000 paired resamples with the review queue rebuilt on each draw. The interval assumes resampling questions within this fixed collection mix. Related questions about one target need not be independent.
4. The [audit](../caselink/audit.py) independently reads the raw labels and fully sorts the title scores. It shares the vector cache but bypasses the primary ranking code, saved query scores and reranker. It checks every community against the main report before writing [the decomposition](../reports/audit.json).

**Shorter path.** To check the two priority rules without computing the controls, use `fetch data`, `fetch encoder` and `encode --split holdout`, then `python -m caselink.audit`. Its comparison to the checked-in report is strict. A different device can change individual counts. To audit that device against its own result, run the full pipeline in a fresh working copy first.

## Real issue histories

```sh
python -m caselink.fetch encoder
python -m caselink.github_source
python -m caselink.temporal --device cpu
```

This optional step uses an authenticated [GitHub CLI](https://cli.github.com/) to read public issue metadata. The source code contains the [exact GraphQL selection](../caselink/github_source.py) and repository list. It reads no bodies, author profiles or comments. It uses opening titles, replacing the current title with the earliest recorded previous title for 532 renamed issues. The time cutoff concerns issue creation. Closure state, rename history and duplicate links reflect what was visible at collection, and can change on a later fetch. Local snapshots are reused and excluded from Git.

The [replay](../caselink/temporal.py) searches only strictly earlier issues from the same repository, including earlier issues that might later close. It refits BM25 document frequencies on the eligible prefix. A same-second issue is excluded even if its number is smaller. The final duplicate link is the grading key. Of 87 marked duplicates, 27 lacked a resolvable same-repository issue link and three pointed to an issue that was not strictly earlier.

| Rank-one recovery on 57 eligible issues | BM25 hit | BM25 miss |
| --- | ---: | ---: |
| BGE hit | 9 | 16 |
| BGE miss | 2 | 30 |

At rank five, BGE recovered 36 and BM25 recovered 26. On all 5,630 issues, the retrospective top 5% queues contained only seven verified correct links for the gap method and six for raw similarity. Unlabelled issues cannot be counted as negatives. The selected 57 are a small, non-random subset. See [per-repository counts](../reports/sdk.json).

## Local HTTP replay

```sh
python -m caselink.replay --device cpu
```

Run after the main benchmark. Each community starts a loopback server with an isolated temporary database. The client sends sequential batches of up to 128 titles, keeps each ticket in its original order and asks for floor(batch size / 20) slots. It retries each batch, checks all ticket IDs, removes one suggested source per community and tries the invalidated approval. First-request timing includes HTTP, query encoding, ranking, persistence and serialisation. It excludes startup, archive indexing, retries and feedback. The reference GPU run reported 211.0 ms median and 266.8 ms p95 for 60 first submissions. This limited [local measurement](../reports/runtime.json) does not predict tail latency under load.

## Sources

- Hoogeveen, Verspoor and Baldwin, [CQADupStack](https://github.com/D1Doris/CQADupStack), derived from Stack Exchange communities. This study uses the [BEIR](https://github.com/beir-cellar/beir) conversion by Thakur and colleagues, its [question archives](https://huggingface.co/datasets/BeIR/cqadupstack) and [relevance judgements](https://huggingface.co/datasets/BeIR/cqadupstack-qrels). The two dataset cards list [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Refer to the original sources for redistribution terms and attribution.
- [BGE-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) from BAAI and the [Quora DistilRoBERTa cross-encoder](https://huggingface.co/cross-encoder/quora-distilroberta-base) from the Sentence Transformers community. The fetcher uses Safetensors, with no remote model code.
- Public GitHub issues in the [OpenAI organisation](https://github.com/openai), obtained through the read-only queries in this repository. No raw issue snapshots, question text, checkpoints or per-ticket predictions are distributed here.
