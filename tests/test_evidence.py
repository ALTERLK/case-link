"""The dashboard ships only checked counts and intervals, with no model runtime."""

import json
import re

import pytest

from caselink import evidence
from caselink.config import OUTPUT, ROOT


def report(name):
    return json.loads((OUTPUT / f"{name}.json").read_text(encoding="utf-8"))


def test_offline_dashboard_matches_frozen_reports():
    html = evidence.render()
    assert "__EVIDENCE__" not in html
    assert "default-src 'none'" in html
    assert "fetch(" not in html and "XMLHttpRequest" not in html
    assert not re.search(r"<(?:script|iframe|img)\b[^>]*\bsrc=", html)
    links = set(re.findall(r'<a\b[^>]*\bhref="([^"]+)"', html))
    assert "./" in links
    assert all(
        url.startswith("https://github.com/ALTERLK/case-link") for url in links - {"./"}
    )
    # The tab icon is embedded. Only the canonical address points to the site.
    assert re.findall(r'<link rel="(\w+)"[^>]*\bhref="(data:|https:)', html) == [
        ("canonical", "https:"),
        ("icon", "data:"),
    ]
    data = json.loads(html.split('id="evidence">')[1].split("</script>")[0])
    all_groups = data["queue"]["groups"]["all"]
    assert all_groups["budgets"]["5"]["local"] == 246
    assert all_groups["budgets"]["5"]["gap"] == 239
    assert all_groups["budgets"]["5"]["raw"] == 197
    assert all_groups["models"]["hybrid"]["queue_hits"] == 229
    assert all_groups["models"]["full"]["queue_hits"] == 220
    assert data["sdk"]["all"]["eligible"] == 57
    assert data["sdk"]["openai-ruby"]["eligible"] == 0
    ctx = data["context"]
    assert (
        ctx["methods"]["context"]["top1"]
        == report("context")["measures"]["context"]["top1"]
    )
    assert ctx["threshold"]["negative_only_suggested"] == 43
    # The minimal runtime image intentionally has no docs directory.
    published = ROOT / "docs" / "evidence.html"
    if published.exists():
        assert published.read_text(encoding="utf-8") == html


def test_unknown_text_or_profiles_never_enter_export(tmp_path):
    for name in ("benchmark", "learning", "sdk", "context"):
        row = report(name)
        row["private"] = "</script>PRIVATE_TITLE"
        if name == "context":
            row["measures"]["title"]["body"] = "PRIVATE_TEXT"
        if name == "sdk":
            row["by_repo"]["PRIVATE_NAME"] = {}
            row["total"]["profile"] = "PRIVATE_PROFILE"
        (tmp_path / f"{name}.json").write_text(json.dumps(row))
    assert evidence.render(tmp_path) == evidence.render()


def test_queue_rejects_mixed_snapshots():
    learning = report("learning")
    learning["total"]["gap"]["queue_hits"] += 1
    with pytest.raises(ValueError, match="Baseline drift"):
        evidence.queue(report("benchmark"), learning)


def test_queue_reconciles_per_community_totals():
    learning = report("learning")
    learning["communities"]["tex"]["hybrid"]["queue_hits"] -= 1
    with pytest.raises(ValueError, match="Model counts"):
        evidence.queue(report("benchmark"), learning)


def test_invalid_sensitivity_or_interval_cannot_ship():
    ctx = report("context")
    ctx["threshold_check"]["negative_only_suggested"] = 1000
    with pytest.raises(ValueError, match="sensitivity"):
        evidence.context(ctx)
    ctx = report("context")
    ctx["paired_by_query"]["context_vs_title"]["interval_pp"][1] = float("nan")
    with pytest.raises(ValueError, match="interval"):
        evidence.context(ctx)


def test_sdk_checks_eligibility_and_overlap():
    data = report("sdk")
    data["total"]["neither_hit1"] += 1
    with pytest.raises(ValueError, match="paired"):
        evidence.replay(data)
    data = report("sdk")
    data["total"]["marked"] += 1
    with pytest.raises(ValueError, match="eligibility"):
        evidence.replay(data)
