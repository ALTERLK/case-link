"""Render an offline decision dashboard from checked aggregate reports."""

from __future__ import annotations

import argparse
import json
from math import isfinite
from pathlib import Path

from .config import HOLDOUT, OUTPUT, ROOT
from .github_source import REPOS

BUDGETS = (1, 5, 10, 20)
CONTEXT = ("lucene", "title", "title_fit", "cross", "context", "context_cross")
LEARNED = ("cosine", "gap", "hybrid", "full", "cross")
SDK_METRICS = (
    "issues",
    "marked",
    "eligible",
    "no_resolvable_same_repo_issue",
    "not_strictly_earlier",
    "bge_hit1",
    "bm25_hit1",
    "bge_hit5",
    "bm25_hit5",
    "neither_hit1",
    "only_bge_hit1",
    "only_bm25_hit1",
    "both_hit1",
)


def counts(obj, names):
    data = {key: obj[key] for key in names}
    if any(type(n) is not int or n < 0 for n in data.values()):
        raise ValueError("Expected nonnegative integer counts")
    return data


def interval(values):
    if (
        len(values) != 2
        or not all(type(v) in (int, float) and isfinite(v) for v in values)
        or not -100 <= values[0] <= values[1] <= 100
    ):
        raise ValueError("Invalid interval")
    return values


def queue(bench, learned):
    def one(raw, fitted):
        size = counts(raw, ["queries"])["queries"]
        via = {
            method: counts(fitted[method], ("hit1", "queue_hits")) for method in LEARNED
        }
        if (
            size != fitted["queries"]
            or raw["slots_5"] != fitted["slots"]
            or raw["gap_5"] != via["gap"]["queue_hits"]
            or raw["raw_5"] != via["cosine"]["queue_hits"]
            or raw["bge_hit1"] != via["gap"]["hit1"]
            or raw["bge_hit1"] != via["cosine"]["hit1"]
        ):
            raise ValueError("Baseline drift between reports")
        budgets = {}
        for k in BUDGETS:
            cells = {
                name: raw[f"{name}_{k}"]
                for name in ("slots", "raw", "gap", "local", "lexical")
            }
            budgets[k] = counts(cells, cells)
            if max(cells.values()) > cells["slots"] or not 0 < cells["slots"] <= size:
                raise ValueError("Invalid review budget")
        for sample in via.values():
            if sample["hit1"] > size or sample["queue_hits"] > min(
                sample["hit1"], raw["slots_5"]
            ):
                raise ValueError("Invalid model hits")
        return {
            "n": size,
            "budgets": budgets,
            "models": via,
            "lexical": counts(raw, ["bm25_hit1"])["bm25_hit1"],
        }

    groups = {
        name: one(bench["by_community"][name], learned["communities"][name])
        for name in HOLDOUT
    }
    total = one(bench["holdout"], learned["total"])
    if total["n"] != sum(s["n"] for s in groups.values()):
        raise ValueError("Query counts do not reconcile")
    for k, row in total["budgets"].items():
        if any(
            val != sum(s["budgets"][k][m] for s in groups.values())
            for m, val in row.items()
        ):
            raise ValueError("Review counts do not reconcile")
    for m, row in total["models"].items():
        if any(
            val != sum(s["models"][m][k] for s in groups.values())
            for k, val in row.items()
        ):
            raise ValueError("Model counts do not reconcile")
    paired = {(v["challenger"], v["reference"]): v for v in learned["paired"]}
    return {
        "groups": {"all": total, **groups},
        "hybridVsGap": interval(paired["hybrid", "gap"]["queue_pp_interval"]),
        "fullVsHybrid": interval(paired["full", "hybrid"]["queue_pp_interval"]),
        "training": counts(learned["pair_training"], ["pairs"])["pairs"],
        "selection": counts(bench["selection"], ["gap_5", "local_5"]),
        "masked": counts(bench["holdout"], ["gap_masked_above_cutoff"])[
            "gap_masked_above_cutoff"
        ],
    }


def context(data):
    result = counts(
        data, ("test_queries", "empty_pools", "same_candidates_as_dev", "test_pairs")
    )
    size = result["test_queries"]
    if not size or result["test_pairs"] != size * 20:
        raise ValueError("Unexpected candidate pool size")
    methods = result["methods"] = {}
    for name in CONTEXT:
        raw = data["measures"][name]
        row = methods[name] = counts(raw, ["top1"])
        if row["top1"] > size - result["empty_pools"]:
            raise ValueError("Impossible first hits")
        for pct in (25, 50, 75):
            sample = row[pct] = counts(
                raw[str(pct)], ("useful", "reviews", "empty_pool_shown")
            )
            if (
                sample["reviews"] != size * pct // 100
                or sample["useful"] + sample["empty_pool_shown"] > sample["reviews"]
                or sample["empty_pool_shown"] > result["empty_pools"]
                or sample["useful"] > row["top1"]
            ):
                raise ValueError("Inconsistent context sample")
    blocks = result["paired"] = {}
    for name in ("title", "title_fit", "lucene"):
        raw = data["paired_by_query"]["context_vs_" + name]
        row = blocks[name] = counts(raw, ("gained", "lost"))
        row["ci"] = interval(raw["interval_pp"])
        if (
            row["gained"] - row["lost"]
            != methods["context"]["top1"] - methods[name]["top1"]
        ):
            raise ValueError("Paired comparison does not match total")
    result["new"] = counts(data["new_query_sensitivity"], CONTEXT)
    result["new_count"] = counts(data["overlap"], ["query_id_and_title_new"])[
        "query_id_and_title_new"
    ]
    limits = result["threshold"] = counts(
        data["threshold_check"],
        (
            "suggested",
            "top1",
            "natural_empty",
            "natural_empty_suggested",
            "negative_only_pools",
            "negative_only_suggested",
        ),
    )
    if not (
        max(result["new"].values()) <= result["new_count"] <= size
        and limits["top1"] <= limits["suggested"] <= size
        and limits["natural_empty_suggested"]
        <= limits["natural_empty"]
        == result["empty_pools"]
        and limits["negative_only_suggested"] <= limits["negative_only_pools"] <= size
    ):
        raise ValueError("Invalid sensitivity check")
    return result


def replay(data):
    def one(row):
        out = counts(row, ("issues", "marked", "eligible"))
        out.update(counts({k: row.get(k, 0) for k in SDK_METRICS}, SDK_METRICS))
        if (
            out["only_bge_hit1"] + out["both_hit1"] != out["bge_hit1"]
            or out["only_bm25_hit1"] + out["both_hit1"] != out["bm25_hit1"]
            or out["only_bm25_hit1"] + out["bge_hit1"] + out["neither_hit1"]
            != out["eligible"]
        ):
            raise ValueError("SDK paired counts do not reconcile")
        if out["eligible"] + out["no_resolvable_same_repo_issue"] + out[
            "not_strictly_earlier"
        ] != out["marked"] or not all(
            out[k + "_hit1"] <= out[k + "_hit5"] <= out["eligible"]
            for k in ("bge", "bm25")
        ):
            raise ValueError("SDK eligibility mismatch")
        return out

    groups = {repo: one(data["by_repo"][repo]) for repo in REPOS}
    total = one(data["total"])
    if any(total[k] != sum(r[k] for r in groups.values()) for k in SDK_METRICS):
        raise ValueError("SDK counts do not reconcile")
    return {"all": total, **groups}


def render(source=OUTPUT):
    def read(name):
        return json.loads((source / (name + ".json")).read_text(encoding="utf-8"))

    payload = {
        "queue": queue(read("benchmark"), read("learning")),
        "context": context(read("context")),
        "sdk": replay(read("sdk")),
    }
    html = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    js = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return html.replace("__EVIDENCE__", js.replace("<", r"\u003c"))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "output", nargs="?", type=Path, default=ROOT / "docs" / "evidence.html"
    )
    path = cli.parse_args().output
    if (
        path.suffix.lower() != ".html"
        or path.resolve() == Path(__file__).with_suffix(".html").resolve()
    ):
        cli.error("Choose an HTML output file distinct from the template")
    html = render()
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(html, encoding="utf-8", newline="\n")
    print(path)


if __name__ == "__main__":
    main()
