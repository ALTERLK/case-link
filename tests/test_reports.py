import json

from caselink.config import OUTPUT, HOLDOUT
from caselink.github_source import REPOS, CUTOFF
from caselink.metrics import BUDGETS, totals
from caselink.service import DEFAULT_FLOOR


def read(name):
    return json.loads((OUTPUT / (name + ".json")).read_text(encoding="utf-8"))


def test_aggregate_consistency():
    report = read("benchmark")
    assert set(report["by_community"]) == set(HOLDOUT)
    assert report["holdout"] == totals(report["by_community"])
    assert report["pilot_min_gap"] == DEFAULT_FLOOR
    for k, unit in [("queries", "query"), ("corpus", "corpus")]:
        assert (
            sum(report[part][k] for part in ("development", "selection", "holdout"))
            == report[f"full_{unit}_count"]
        )
    for row in report["by_community"].values():
        for b in BUDGETS:
            assert row[f"slots_{b}"] == row["queries"] * b // 100
            for method in ["raw", "gap", "lexical", "local"]:
                assert 0 <= row[f"{method}_{b}"] <= row[f"slots_{b}"]
        for m in ("bge", "bm25", "rrf", "cross"):
            assert 0 <= row[m + "_hit1"] <= row[m + "_hit5"] <= row["queries"]
        assert 0 <= row["pilot_hits"] <= row["pilot_slots"] <= row["slots_5"]


def test_runtime_totals_and_budget():
    runtime = read("runtime")
    assert runtime["total"] == totals(runtime["by_community"])
    assert runtime["total"]["queries"] == read("benchmark")["holdout"]["queries"]
    for row in runtime["by_community"].values():
        assert row["batches"] == row["identical_retries"]
        assert row["link_hits"] <= row["suggestions"] <= row["capacity"]
        assert row["stale_reviews_rejected"] == 1


def test_external_counts():
    report = read("sdk")
    assert set(report["by_repo"]) == set(REPOS)
    assert report["created_before"] == CUTOFF
    for k, v in report["total"].items():
        assert v == sum(r.get(k, 0) for r in report["by_repo"].values())
    for row in report["by_repo"].values():
        assert row["marked"] == row["eligible"] + row.get(
            "not_strictly_earlier", 0
        ) + row.get("no_resolvable_same_repo_issue", 0)
        assert (
            sum(
                row.get(k, 0)
                for k in (
                    "only_bge_hit1",
                    "only_bm25_hit1",
                    "both_hit1",
                    "neither_hit1",
                )
            )
            == row["eligible"]
        )
        for m in ("bm25", "bge"):
            assert row.get("both_hit1", 0) + row.get(
                "only_" + m + "_hit1", 0
            ) == row.get(m + "_hit1", 0)
            assert row.get(m + "_hit1", 0) <= row.get(m + "_hit5", 0) <= row["eligible"]
