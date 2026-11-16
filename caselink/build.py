"""Run the title-only benchmark and retain per-query scores locally."""

from __future__ import annotations

import argparse
from time import perf_counter
import numpy as np

from .config import SPLITS, WORK
from .corpus import load, truth
from .encode import TextModel, read_vectors
from .retrieve import DEPTH, POOL, KeywordIndex, best, fuse, priority, shortlist

METHODS = ("bm25", "bge", "rrf", "cross")


def score(domain: str, rerank: TextModel, batch_size: int):
    start = perf_counter()
    corpus, queries = load(domain, "corpus"), load(domain, "queries")
    documents = read_vectors(domain, "corpus", corpus)
    vectors = read_vectors(domain, "queries", queries)
    index = KeywordIndex(corpus.texts)
    links = truth(domain, corpus, queries)
    n = len(links)
    pools = []
    top1 = np.zeros((n, 4), dtype=bool)
    top5 = np.zeros((n, 4), dtype=bool)
    signals = np.empty((n, 4), dtype=np.float64)
    masked = np.empty((n, 2), dtype=np.float64)
    exact = np.zeros(n, dtype=bool)
    for offset in range(0, n, 64):
        end = min(offset + 64, n)
        kw = index.scores(queries.texts[offset:end])
        de = vectors[offset:end] @ documents.T
        for i in range(offset, end):
            lexical, cosine = kw[i - offset], de[i - offset]
            sparse = best(lexical, POOL)
            sparse = sparse[lexical[sparse] > 0]
            dense = best(cosine, POOL)
            fused = fuse(dense, sparse)
            pools.append(shortlist(dense, sparse, fused))
            signals[i] = [
                cosine[dense[0]],
                priority(cosine, dense),
                lexical[sparse[0]] if len(sparse) else 0.0,
                cosine[dense[0]] - cosine[dense[1:8]].mean(),
            ]
            # Grade only after the candidate set is final.
            for j, ranked in enumerate((sparse, dense, fused)):
                top1[i, j] = bool(len(ranked) and ranked[0] in links[i])
                top5[i, j] = any(idx in links[i] for idx in ranked[:5])
            exact[i] = any(
                queries.texts[i].casefold().strip()
                == corpus.texts[j].casefold().strip()
                for j in links[i]
            )
            # Counterfactual only. The unmodified scores above never see this mask.
            cosine[list(links[i])] = -np.inf
            other = best(cosine, 2)
            if any(j in links[i] for j in other):
                raise AssertionError("Exclusion failed")
            masked[i] = [cosine[other[0]], priority(cosine, other)]
    pairs = [
        (queries.texts[i], corpus.texts[j])
        for i, pool in enumerate(pools)
        for j in pool
    ]
    logits = rerank(pairs, batch_size).reshape(n, DEPTH)
    for i, pool in enumerate(pools):
        ordered = [pool[j] for j in best(logits[i], 5)]
        top1[i, 3] = ordered[0] in links[i]
        top5[i, 3] = any(idx in links[i] for idx in ordered)
    if not np.isfinite(signals).all() or not np.isfinite(masked).all():
        raise ValueError("Non-finite ranking")
    folder = WORK / "evaluations"
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        folder / f"{domain}.npz",
        top1=top1,
        top5=top5,
        signals=signals,
        masked=masked,
        size=len(corpus.ids),
        degree=list(map(len, links)),
        exact=exact,
    )
    print(f"{domain}: {len(links)} queries, {perf_counter() - start:.1f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--batch", default=128, type=int)
    args = parser.parse_args()
    rerank = TextModel(args.device, pair=True)
    for domain in SPLITS[args.split]:
        score(domain, rerank, args.batch)


if __name__ == "__main__":
    main()
