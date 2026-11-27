"""Rebuild the review queues on every paired resample."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .build import METHODS
from .config import CAL, FIT, HOLDOUT, OUTPUT, WORK
from .retrieve import select

BUDGETS = (1, 5, 10, 20)
REPS = 5000
SEED = 20261222


def read(domains):
    rows = {}
    for domain in domains:
        with np.load(WORK / "evaluations" / f"{domain}.npz", allow_pickle=False) as f:
            rows[domain] = dict(f)
    return rows


def write(path: Path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def counts(data):
    n = len(data["top1"])
    raw, gap, kw, local = data["signals"].T
    hit = data["top1"][:, 1]
    result = {"queries": n, "corpus": int(data["size"])}
    for j, method in enumerate(METHODS):
        result[method + "_hit1"] = int(data["top1"][:, j].sum())
        result[method + "_hit5"] = int(data["top5"][:, j].sum())
    for percent in BUDGETS:
        slots = n * percent // 100
        result[f"slots_{percent}"] = slots
        for key, sig in [("raw", raw), ("gap", gap), ("local", local), ("lexical", kw)]:
            winners = select(sig, slots)
            matches = data["top1"][:, 0] if key == "lexical" else hit
            result[f"{key}_{percent}"] = int(matches[winners].sum())
    return result


def robust(data, floor):
    raw, gap = data["signals"][:, :2].T
    n = len(gap)
    slots = n // 20
    hit = data["top1"][:, 1]
    out = {}
    if slots == 0:
        raise ValueError("An evaluation group must have at least 20 queries")
    for col, (key, sig) in enumerate([("raw", raw), ("gap", gap)]):
        cutoff = sig[select(sig, slots)[-1]]
        masked = data["masked"][:, col]
        out[key + "_masked_above_cutoff"] = int((masked >= cutoff).sum())
        both = np.column_stack([sig, masked]).ravel()
        winning = select(both, 2 * n // 20)
        out[key + "_mix_hits"] = int(
            np.column_stack([hit, np.zeros_like(hit)]).ravel()[winning].sum()
        )
        out[key + "_mix_masked"] = int((winning % 2).sum())
    out["mix_slots"] = 2 * n // 20
    pilot = select(gap, slots, floor)
    out["pilot_slots"] = len(pilot)
    out["pilot_hits"] = int(hit[pilot].sum())
    return out


def totals(metrics):
    return {
        key: sum(r[key] for r in metrics.values())
        for key in next(iter(metrics.values()))
    }


def bootstrap(rows, reps=REPS, seed=SEED):
    """Resample queries within domains. Identical draws for all policies."""
    rng = np.random.default_rng(seed)
    picked = np.zeros((reps, 3), dtype=np.int64)
    slots = 0
    for data in rows.values():
        n = len(data["top1"])
        capacity = n // 20
        if capacity < 1:
            raise ValueError("No available review slots")
        slots += capacity
        labels = data["top1"][:, 1]
        signals = data["signals"][:, [0, 1, 3]]
        # Give tied titles unique priorities in original order. Repeated draws
        # of the same title are equivalent even when they straddle the cutoff.
        ranks = np.argsort(np.argsort(-signals, axis=0, kind="stable"), axis=0)
        for i in range(0, reps, 100):
            ix = rng.integers(n, size=(min(100, reps - i), n))
            for j in range(3):
                positions = np.argpartition(ranks[:, j][ix], capacity - 1, axis=1)[
                    :, :capacity
                ]
                winners = np.take_along_axis(ix, positions, axis=1)
                picked[i : i + len(ix), j] += labels[winners].sum(axis=1)

    def ci(values):
        return [
            round(float(v), 2) for v in np.percentile(100 * values / slots, [2.5, 97.5])
        ]

    return {
        "repetitions": reps,
        "seed": seed,
        "gap_minus_raw_pp": ci(picked[:, 1] - picked[:, 0]),
        "gap_minus_local_pp": ci(picked[:, 1] - picked[:, 2]),
        "gap_precision_pct": ci(picked[:, 1]),
    }


def sensitivity(data):
    keep = ~data["exact"] & (data["degree"] <= 10)
    sub = {k: v[keep] if v.ndim else v for k, v in data.items()}
    base = counts(sub)
    return {k: base[k] for k in ("queries", "slots_5", "raw_5", "gap_5")}


def main():
    fit, cal, held = read(FIT), read(CAL), read(HOLDOUT)
    floor = round(
        float(
            np.quantile(np.concatenate([v["signals"][:, 1] for v in cal.values()]), 0.9)
        ),
        6,
    )
    per = {k: counts(r) | robust(r, floor) for k, r in held.items()}
    result = {
        "full_query_count": sum(
            len(t["top1"]) for t in {**fit, **cal, **held}.values()
        ),
        "full_corpus_count": sum(
            int(t["size"]) for t in {**fit, **cal, **held}.values()
        ),
        "development": totals({k: counts(r) for k, r in fit.items()}),
        "selection": totals({k: counts(r) for k, r in cal.items()}),
        "pilot_min_gap": floor,
        "holdout": totals(per),
        "by_community": per,
        "uncertainty": bootstrap(held),
        "exclude_verbatim_and_high_degree": totals(
            {k: sensitivity(r) for k, r in held.items()}
        ),
    }
    write(OUTPUT / "benchmark.json", result)
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("holdout", "uncertainty", "exclude_verbatim_and_high_degree")
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
