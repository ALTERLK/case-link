"""Fit on four communities, learn a review order on two others, score six unseen by fitting."""

from __future__ import annotations

import numpy as np

from .config import CAL, FIT, HOLDOUT, WORK, OUTPUT
from .ranker import Linear, Policy, POLICY_PATH
from .retrieve import select
from .metrics import write


def load(domains):
    result = []
    for name in domains:
        with np.load(WORK / "mined" / (name + ".npz"), allow_pickle=False) as rows:
            result.append((rows["x"], rows["y"]))
    return tuple(np.concatenate(part, axis=0) for part in zip(*result, strict=True))


def fit(train, cal, rich=False):
    x, y = train
    cx, cy = cal
    if not rich:
        x = x[:, :, :-1]
        cx = cx[:, :, :-1]
    ranker = Linear.fit(x.reshape(-1, x.shape[-1]), y.ravel())
    scores, inputs = Policy(ranker, Linear((), 0)).scores(cx)
    labels = cy[np.arange(len(cy)), scores.argmax(axis=1)]
    return Policy(ranker, Linear.fit(inputs, labels))


def compare(x, y, policies):
    result = {}
    top = x[:, :, 0]
    dense = top.argmax(axis=1)
    gap = np.sort(top, axis=1)
    for name, (idx, signal) in {
        "cosine": (dense, gap[:, -1]),
        "gap": (dense, gap[:, -1] - gap[:, -2]),
        "cross": (x[:, :, -1].argmax(axis=1), x[:, :, -1].max(axis=1)),
    }.items():
        result[name] = (y[np.arange(len(x)), idx], signal)
    for name, policy in policies.items():
        logits, signal = policy.rank(x[:, :, : len(policy.pair.weights)])
        result[name] = (y[np.arange(len(x)), logits.argmax(axis=1)], signal)
    return result


def counts(results):
    n = len(results["gap"][0])
    return {
        "queries": n,
        "slots": n // 20,
        **{
            name: {
                "hit1": int(hit.sum()),
                "queue_hits": int(hit[select(signal, n // 20)].sum()),
            }
            for name, (hit, signal) in results.items()
        },
    }


def paired(groups, challenger, reference, reps=5000):
    rng = np.random.default_rng(3721)
    draws = np.zeros((reps, 2), dtype=np.int64)
    wins = losses = matched = budget = n = 0
    for g in groups:
        a, sa = g[challenger]
        b, sb = g[reference]
        size = len(a)
        wins += int((a & ~b).sum())
        losses += int((b & ~a).sum())
        matched += int(a.sum() - b.sum())
        n += size
        k = size // 20
        budget += k
        for start in range(0, reps, 100):
            r = rng.integers(size, size=(min(100, reps - start), size))
            draws[start : start + len(r), 0] += (a[r].astype(int) - b[r]).sum(axis=1)
            for sign, hit, sig in [(1, a, sa), (-1, b, sb)]:
                # Primary ordering by score, then original query position, including bootstrap repeats.
                ranked = np.lexsort((r, -sig[r]), axis=1)[:, :k]
                draws[start : start + len(r), 1] += sign * hit[
                    np.take_along_axis(r, ranked, axis=1)
                ].sum(axis=1)
    ci = np.percentile(100 * draws / [n, budget], [2.5, 97.5], axis=0)
    return {
        "challenger": challenger,
        "reference": reference,
        "gains": wins,
        "losses": losses,
        "hit1_delta": matched,
        "hit1_pp_interval": ci[:, 0].round(3).tolist(),
        "queue_pp_interval": ci[:, 1].round(3).tolist(),
        "paired_draws": reps,
    }


def main():
    if set(FIT) & set(CAL) or set(CAL + FIT) & set(HOLDOUT):
        raise ValueError("Communities must be disjoint")
    train, cal = load(FIT), load(CAL)
    policies = {
        key: fit(train, cal, rich=(key == "full")) for key in ("hybrid", "full")
    }
    write(POLICY_PATH, {k: v.dump() for k, v in policies.items()})
    # Freeze parameters before opening the evaluation archives.
    groups = {}
    ceilings = {}
    for domain in HOLDOUT:
        x, y = load([domain])
        groups[domain] = compare(x, y, policies)
        ceilings[domain] = int(y.any(axis=1).sum())
    parts = {k: counts(v) for k, v in groups.items()}
    names = next(iter(groups.values())).keys()
    total = {
        "queries": sum(s["queries"] for s in parts.values()),
        "slots": sum(s["slots"] for s in parts.values()),
    }
    for name in names:
        total[name] = {
            k: sum(s[name][k] for s in parts.values()) for k in ("hit1", "queue_hits")
        }
    print(total, flush=True)
    write(
        OUTPUT / "learning.json",
        {
            "pair_training": {
                "communities": FIT,
                "pairs": train[1].size,
                "known_links": int(train[1].sum()),
            },
            "review_training": {"communities": CAL, "queries": len(cal[1])},
            "total": total,
            "shortlist_coverage": {
                "by_community": ceilings,
                "queries_with_link": sum(ceilings.values()),
                "depth": 10,
            },
            "communities": parts,
            "paired": [
                paired(list(groups.values()), a, b)
                for a, b in [("hybrid", "gap"), ("full", "hybrid")]
            ],
        },
    )


if __name__ == "__main__":
    main()
