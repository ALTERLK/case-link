"""Harvest retrieved negatives and score bounded shortlists. Raw titles stay local."""

from __future__ import annotations
import argparse
from time import perf_counter
import numpy as np

from .config import WORK, SPLITS
from .corpus import load, truth
from .encode import TextModel, read_vectors
from .retrieve import KeywordIndex, DEPTH
from .ranker import features


def mine(domain, model):
    started = perf_counter()
    docs = load(domain, "corpus")
    qs = load(domain, "queries")
    archive = read_vectors(domain, "corpus", docs)
    vectors = read_vectors(domain, "queries", qs)
    bm = KeywordIndex(docs.texts)
    rows = []
    chosen = []
    for start in range(0, len(qs.ids), 64):
        lexical = bm.scores(qs.texts[start : start + 64])
        dense = vectors[start : start + 64] @ archive.T
        for j, cos in enumerate(dense):
            ids, vals = features(qs.texts[start + j], docs.texts, cos, lexical[j])
            chosen.append(ids)
            rows.append(vals)
    feat = np.stack(rows)
    pairs = [
        (q, docs.texts[j]) for q, ids in zip(qs.texts, chosen, strict=True) for j in ids
    ]
    pre = perf_counter()
    cross = model(pairs, 96).reshape(len(qs.ids), DEPTH, 1)
    elapsed = perf_counter() - pre
    # Only now may the grader see labels. Missing positives stay missing.
    links = truth(domain, docs, qs)
    y = np.asarray(
        [[j in valid for j in ids] for valid, ids in zip(links, chosen, strict=True)]
    )
    path = WORK / "mined"
    path.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path / (domain + ".npz"), x=np.concatenate([feat, cross], axis=-1), y=y
    )
    print(
        domain,
        len(qs.ids),
        "total seconds",
        round(perf_counter() - started, 2),
        "pair pass",
        round(elapsed, 2),
        flush=True,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    cli.add_argument("--split", choices=SPLITS, default="all")
    a = cli.parse_args()
    model = TextModel(a.device, pair=True)
    for domain in SPLITS[a.split]:
        mine(domain, model)


if __name__ == "__main__":
    main()
