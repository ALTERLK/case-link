"""Run the shadow engine on public issue histories. Only observed links can be graded."""

from __future__ import annotations
import argparse
from bisect import bisect_left
import json
import numpy as np
from .config import WORK, OUTPUT
from .encode import TextModel
from .github_source import CUTOFF, REPOS
from .metrics import write
from .shadow import match, allocate, METHODS, validate


def grade(rows, answers):
    dates = validate(rows)
    if len(answers) != len(rows):
        raise ValueError("Missing predictions")
    ids = {r["number"]: i for i, r in enumerate(rows)}
    valid = {}
    for i, row in enumerate(rows):
        end = bisect_left(dates, row["created"], 0, i)
        for j, score in answers[i].values():
            if not 0 <= j < end or not np.isfinite(score):
                raise ValueError("Invalid historical comparison")
        target = ids.get(row.get("linked"))
        if row["marked"] and target is not None and target < end:
            valid[i] = target
    slots = len(rows) // 20
    out = {"issues": len(rows), "eligible": len(valid), "capacity": slots}
    for key in METHODS:
        if key == "context":
            continue
        selected = allocate(answers, key, slots)
        out[key + "_shown"] = len(selected)
        out[key + "_top1"] = sum(
            int(answers[i].get(key, (None,))[0] == j) for i, j in valid.items()
        )
        out[key + "_in_queue"] = sum(
            int(selected.get(i) == j) for i, j in valid.items()
        )
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = cli.parse_args()
    model = TextModel(args.device)
    by_repo = {}
    for name in REPOS:
        data = json.loads(
            (WORK / "public" / (name + ".json")).read_text(encoding="utf-8")
        )
        if any(r["created"] >= CUTOFF for r in data):
            raise ValueError("Snapshot falls outside the collection window")
        inputs = [{k: r[k] for k in ("subject", "number", "created")} for r in data]
        by_repo[name] = grade(data, match(inputs, model))
    total = {
        k: sum(r[k] for r in by_repo.values()) for k in next(iter(by_repo.values()))
    }
    write(
        OUTPUT / "transfer.json",
        {"created_before": CUTOFF, "total": total, "by_repo": by_repo},
    )
    print(total)


if __name__ == "__main__":
    main()
