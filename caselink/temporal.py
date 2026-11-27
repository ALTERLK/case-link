"""Chronological transfer check on public SDK issues. Never writes to a tracker."""

from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter
import json

import numpy as np

from .config import OUTPUT, WORK
from .encode import TextModel
from .github_source import CUTOFF, REPOS
from .metrics import write
from .retrieve import KeywordIndex, best, priority, select


def replay(rows: list[dict], vectors: np.ndarray) -> dict:
    stamps = [r["created"] for r in rows]
    positions = {r["number"]: i for i, r in enumerate(rows)}
    if (
        len(positions) != len(rows)
        or stamps != sorted(stamps)
        or len(vectors) != len(rows)
    ):
        raise ValueError("Unordered, incomplete or repeated issues")
    counts = Counter(issues=len(rows), renamed=sum(r["renamed"] for r in rows))
    signals = np.full((len(rows), 2), -np.inf)
    known_hit = np.zeros((len(rows), 2), dtype=bool)
    eligible = np.zeros(len(rows), dtype=bool)
    # No link, state or future title contributes a feature. The shortlist is
    # fixed before joining the issue's duplicate label.
    for i, row in enumerate(rows):
        end = bisect_left(stamps, stamps[i], 0, i)
        scores = vectors[:end] @ vectors[i]
        ids = best(scores, 5)
        if len(ids) >= 2:
            signals[i] = [scores[ids[0]], priority(scores, ids)]
        if not row["marked"]:
            continue
        counts["marked"] += 1
        target = positions.get(row["linked"])
        if target is None:
            counts["no_resolvable_same_repo_issue"] += 1
            continue
        if target >= end:
            counts["not_strictly_earlier"] += 1
            continue
        eligible[i] = True
        # Only build lexical indexes for graded queries. Fit IDF on that
        # prefix of the history rather than the final repository snapshot.
        lex = KeywordIndex([r["subject"] for r in rows[:end]])
        kw = lex.scores([row["subject"]])[0]
        bm = best(kw, 5)
        bm = bm[kw[bm] > 0]
        known_hit[i] = [target in ids[:1], target in ids]
        # A paired table distinguishes extra recoveries from merely replacing hits.
        bge_wins, bm25_wins = target in ids[:1], target in bm[:1]
        counts["both_hit1"] += int(bge_wins and bm25_wins)
        counts["only_bge_hit1"] += int(bge_wins and not bm25_wins)
        counts["only_bm25_hit1"] += int(bm25_wins and not bge_wins)
        counts["neither_hit1"] += int(not bge_wins and not bm25_wins)
        counts["bm25_hit1"] += int(target in bm[:1])
        counts["bm25_hit5"] += int(target in bm)
        counts["identical_opening_titles"] += int(
            row["subject"].strip().casefold()
            == rows[target]["subject"].strip().casefold()
        )
    counts["eligible"] = int(eligible.sum())
    counts["bge_hit1"] = int(known_hit[:, 0].sum())
    counts["bge_hit5"] = int(known_hit[:, 1].sum())
    # Retrospective across each full archive, not a real-time quota.
    capacity = len(rows) // 20
    counts["retrospective_slots"] = capacity
    for col, name in enumerate(("cosine", "gap")):
        chosen = select(signals[:, col], capacity)
        counts[name + "_known_targets_in_queue"] = int(eligible[chosen].sum())
        counts[name + "_known_hit1_in_queue"] = int(known_hit[chosen, 0].sum())
    if (
        counts["marked"]
        != counts["eligible"]
        + counts["not_strictly_earlier"]
        + counts["no_resolvable_same_repo_issue"]
    ):
        raise AssertionError("Eligibility counts do not reconcile")
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    args = parser.parse_args()
    model = TextModel(args.device)
    results = {}
    for repo in REPOS:
        path = WORK / "public" / (repo + ".json")
        data = json.loads(path.read_text(encoding="utf-8"))
        vectors = (
            model([r["subject"] for r in data]).astype(np.float16).astype(np.float32)
        )
        results[repo] = replay(data, vectors)
        print(repo, results[repo]["eligible"], results[repo]["bge_hit5"], flush=True)
    fields = sorted(set().union(*results.values()))
    totals = {k: sum(r.get(k, 0) for r in results.values()) for k in fields}
    write(
        OUTPUT / "sdk.json",
        {"created_before": CUTOFF, "total": totals, "by_repo": results},
    )
    print(totals)


if __name__ == "__main__":
    main()
