"""Body-aware reranking on human-labelled Ask Ubuntu pools. Labels never go into encoders."""

from __future__ import annotations

import argparse
import gzip
import re
import numpy as np
from .config import OUTPUT, WORK
from .encode import TextModel
from .fetch import download
from .metrics import write
from .ranker import Linear, cues, ratio
from .retrieve import select

SOURCE = "https://raw.githubusercontent.com/taolei87/askubuntu/4d0a9169ef0bfa4c93ff1aa9f25bc426a7fa559e/"
FILES = {
    "dev.txt": "5c478af0db8998fd9517788c18f84bca96d0f79141cf80504544635f2c3437e0",
    "test.txt": "5d659c24836bd8ad0a486d353386f1ca3780191e2df6abd58accbfcbb726c4ad",
    "text_tokenized.txt.gz": "f4af6d14f91727d822cfd0ef847591fa8be72efb2c467e6ff1e828e93fa11920",
}
HOME = WORK / "ask"
FIELDS = (
    "title_similarity",
    "body_similarity",
    "title_to_body",
    "body_to_title",
    "title_overlap",
    "version_conflict",
    "code_overlap",
    "cross_logit",
)


def lists(path):
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        key, good, pool, scores = line.split("\t")
        ids = pool.split()
        relevant = set(good.split())
        bm = np.array(scores.split(), dtype=float)
        if (
            len(ids) != 20
            or len(set(ids)) != 20
            or key in ids
            or relevant - set(ids)
            or bm.shape != (20,)
            or not np.isfinite(bm).all()
        ):
            raise ValueError("Bad candidate list")
        out.append((key, ids, bm, [i in relevant for i in ids]))
    if len(set(r[0] for r in out)) != len(out):
        raise ValueError("Repeated question")
    return out


def inputs():
    for name, expected in FILES.items():
        download((SOURCE + name, HOME / name), {SOURCE + name: expected})
    dev = lists(HOME / "dev.txt")
    test = lists(HOME / "test.txt")
    if {r[0] for r in dev} & {r[0] for r in test}:
        raise ValueError("Overlapping query identifiers")
    needed = {k for q, ids, _, _ in dev + test for k in [q, *ids]}
    docs = {}
    with gzip.open(HOME / "text_tokenized.txt.gz", "rt", encoding="utf-8") as f:
        for row in f:
            key, t, body = row.rstrip("\n").split("\t")
            if key in needed:
                docs[key] = (t, clean(body))
    if set(docs) != needed:
        raise ValueError("Incomplete document table")
    return docs, dev, test


def clean(body):
    # Prevent the most obvious link/closure shortcuts. This is a static relevance study.
    text = re.split(
        r"(?i)\b(?:possible duplicate|duplicate of|already has an answer|https?\s*:)",
        body,
        maxsplit=1,
    )[0]
    return re.sub(r"(?i)https?://\S+|(?<!\w)#?\d{5,}\b", " ", text).strip()[:1500]


def compare_text(q, candidate, q_vectors, c_vectors):
    qt, qb = q_vectors
    tt, tb = c_vectors
    a, av, ac = cues(q[0])
    b, bv, bc = cues(candidate[0])
    return [
        float(qt @ tt),
        float(qb @ tb),
        float(qt @ tb),
        float(qb @ tt),
        ratio(a, b),
        float(bool(av and bv and not av & bv)),
        ratio(ac, bc),
    ]


def matrices(rows, docs, vectors, cross):
    pairs = []
    x = []
    for key, ids, _, _ in rows:
        for j in ids:
            x.append(compare_text(docs[key], docs[j], vectors[key], vectors[j]))
            pairs.append((docs[key][0], docs[j][0]))
    logits = cross(pairs, 64)
    return (
        np.column_stack([x, logits]).reshape(len(rows), 20, -1),
        np.stack([r[2] for r in rows]),
        np.stack([r[3] for r in rows]),
    )


def grade(scores, y):
    n = len(y)
    order = np.argsort(-scores, axis=1, kind="stable")
    labels = np.take_along_axis(y, order, axis=1)
    hit = labels[:, 0]
    positive = y.any(axis=1)
    total = y.sum(axis=1)
    ap = (np.cumsum(labels, axis=1) / np.arange(1, labels.shape[1] + 1) * labels).sum(
        axis=1
    ) / np.maximum(1, total)
    metric = {
        "top1": int(hit.sum()),
        "map_answerable": round(float(ap[positive].mean()), 5)
        if positive.any()
        else None,
    }
    for percentage in (25, 50, 75):
        chosen = select(scores.max(axis=1), n * percentage // 100)
        metric[str(percentage)] = {
            "useful": int(hit[chosen].sum()),
            "empty_pool_shown": int((~positive[chosen]).sum()),
            "reviews": len(chosen),
        }
    return metric, hit


def paired(a, b):
    diff = a.astype(int) - b.astype(int)
    sel = np.random.default_rng(2749).integers(len(diff), size=(10000, len(diff)))
    draws = 100 * diff[sel].mean(axis=1)
    return {
        "gained": int((diff == 1).sum()),
        "lost": int((diff == -1).sum()),
        "delta_pp": round(float(diff.mean() * 100), 3),
        "interval_pp": np.percentile(draws, [2.5, 97.5]).round(3).tolist(),
    }


def model_for(x, y):
    return Linear.fit(x.reshape(-1, x.shape[-1]), y.ravel())


def overlap(dev, test, docs):
    queries = {r[0] for r in dev}
    candidates = {idx for r in dev for idx in r[1]}
    edges = {(r[0], idx) for r in dev for idx in r[1]}

    def norm(q):
        return " ".join(docs[q][0].casefold().split())

    seen_titles = {norm(q) for q in queries | candidates}
    mask = np.array(
        [q not in queries | candidates and norm(q) not in seen_titles for q, *_ in test]
    )
    return mask, {
        "pools_with_shared_candidate": sum(
            bool(candidates.intersection(r[1])) for r in test
        ),
        "test_queries_in_dev_candidates": sum(r[0] in candidates for r in test),
        "reversed_pairs": sum((idx, r[0]) in edges for r in test for idx in r[1]),
        "query_id_and_title_new": int(mask.sum()),
    }


def threshold_check(train, scores, y):
    # Median of the per-question maxima, estimated only on the development set.
    floor = float(np.median(train.max(axis=1)))
    shown = scores.max(axis=1) >= floor
    hit = y[np.arange(len(y)), scores.argmax(axis=1)]
    empty = ~y.any(axis=1)
    keep = (~y).any(axis=1)
    masked = np.where(y, -np.inf, scores)
    return {
        "floor": round(floor, 6),
        "suggested": int(shown.sum()),
        "top1": int(hit[shown].sum()),
        "natural_empty": int(empty.sum()),
        "natural_empty_suggested": int((empty & shown).sum()),
        "negative_only_pools": int(keep.sum()),
        "negative_only_suggested": int((masked.max(axis=1) >= floor).sum()),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = cli.parse_args()
    docs, dev, test = inputs()
    embed = TextModel(args.device)
    cross = TextModel(args.device, pair=True)
    vectors = embed(
        [s for title, body in docs.values() for s in (title, body or title)], 96
    ).reshape(len(docs), 2, -1)
    mapping = dict(zip(docs, vectors, strict=True))
    x, _, train_y = matrices(dev, docs, mapping, cross)
    short = model_for(x[:, :, [0, 4, 5, 6]], train_y)
    context = model_for(x[:, :, :-1], train_y)
    full = model_for(x, train_y)
    write(
        OUTPUT.parent / "caselink" / "context_policy.json",
        {"features": FIELDS[:-1], "model": context.dump()},
    )
    z, bm, y = matrices(test, docs, mapping, cross)
    methods = {
        "lucene": bm,
        "title": z[:, :, 0],
        "title_fit": short(z[:, :, [0, 4, 5, 6]]),
        "cross": z[:, :, -1],
        "context": context(z[:, :, :-1]),
        "context_cross": full(z),
    }
    scored = {k: grade(v, y) for k, v in methods.items()}
    report = {
        "dev_queries": len(dev),
        "test_queries": len(y),
        "test_pairs": y.size,
        "empty_pools": int((~y.any(axis=1)).sum()),
        "test_relevant_pairs": int(y.sum()),
        "same_candidates_as_dev": len(
            {j for r in dev for j in r[1]} & {j for r in test for j in r[1]}
        ),
        "measures": {k: v[0] for k, v in scored.items()},
        "paired_by_query": {
            a + "_vs_" + b: paired(scored[a][1], scored[b][1])
            for a, b in [
                ("context", "title"),
                ("context", "title_fit"),
                ("context", "lucene"),
                ("context_cross", "context"),
            ]
        },
    }
    mask, shared = overlap(dev, test, docs)
    report["overlap"] = shared
    report["new_query_sensitivity"] = {
        name: int(result[1][mask].sum()) for name, result in scored.items()
    }
    report["threshold_check"] = threshold_check(
        context(x[:, :, :-1]), methods["context"], y
    )
    write(OUTPUT / "context.json", report)
    print({k: v[0]["top1"] for k, v in scored.items()})


if __name__ == "__main__":
    main()
