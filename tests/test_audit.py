import json

from caselink.config import OUTPUT
from caselink.metrics import totals


def test_full_sort_matches_report():
    audit = json.loads((OUTPUT / "audit.json").read_text(encoding="utf-8"))
    report = json.loads((OUTPUT / "benchmark.json").read_text(encoding="utf-8"))
    assert set(report["by_community"]) == set(audit["by_community"])
    assert totals(audit["by_community"]) == audit["total"]
    for community, row in audit["by_community"].items():
        for key in ("queries", "slots_5", "bge_hit1", "raw_5", "gap_5"):
            assert report["by_community"][community][key] == row[key]
        assert row["shared_slots"] + row["replaced_slots"] == row["slots_5"]
        assert row["raw_5"] == row["shared_hits"] + row["hits_out"]
        assert row["gap_5"] == row["shared_hits"] + row["hits_in"]
