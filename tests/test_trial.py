"""Use invented pairs throughout. No human evaluations or network access."""

import json

import pytest

from caselink import trial


def _row(i, methods=("lexical", "hybrid")):
    return {
        "key": f"r/q#{i}",
        "cluster": f"day-{i // 2}",
        "title": f"Issue {i}",
        "pool": [
            {
                "key": f"r/r#{i}-{j}",
                "title": f"Issue {i} ref {j}",
                "methods": [method] if method else [],
            }
            for j, method in enumerate(methods)
        ],
    }


def _prepare(path, rows):
    src = path.parent / (path.name + ".jsonl")
    src.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    return trial.prepare(src, path, "lexical", "hybrid")


def _payload(path, name):
    html = (path / f"review-{name}.html").read_text(encoding="utf-8")
    payload = html.split('id="packet">')[1].split("</script>")[0]
    return json.loads(payload)


def _rate(path, name, label, *, n=None):
    payload = _payload(path, name)
    answers = {row["id"]: label(row) for row in payload["items"][:n]}
    file = path / f"answers-{name}.json"
    file.write_text(
        json.dumps(dict(version=1, ballot=payload["ballot"], answers=answers)),
        encoding="utf-8",
    )
    return file


def _useful(row):
    return "useful"


def _misleading(row):
    return "misleading"


def _fixed(row):
    # Deliberately vary the degree of improvement by block.
    i = int(row["query"]["key"].split("#")[-1])
    return (
        "useful" if i % 3 == 0 or row["target"]["key"].endswith("-1") else "unresolved"
    )


def test_no_data_leaks_or_order_ids_in_ballot(tmp_path):
    path = tmp_path / "run"
    pair = _row(0)
    title = '</script><b>Δ</b> & "你好"'
    pair["title"] = title
    pair["pool"][1] = dict(pair["pool"][0], methods=["hybrid"])
    study = _prepare(path, [pair, _row(1, []), _row(2, [None])])
    assert len(study["pairs"]) == 2
    assert study["empty"] == 1
    assert study["pairs"][0]["methods"] == ["hybrid", "lexical"]
    for name in ("a", "b"):
        html = (path / f"review-{name}.html").read_text(encoding="utf-8")
        assert "lexical" not in html and "hybrid" not in html
        assert title not in html and study["seed"] not in html
        data = _payload(path, name)
        assert title in [row["query"]["title"] for row in data["items"]]
        assert set(data["items"][0]) == {"id", "query", "target"}
    one, two = (_payload(path, r) for r in "ab")
    assert one["ballot"] != two["ballot"]
    assert not {row["id"] for row in one["items"]} & {row["id"] for row in two["items"]}
    with pytest.raises(FileExistsError):
        _prepare(path, [_row(1)])


@pytest.mark.parametrize(
    "case", ["double", "mismatch", "self", "label", "repeated", "empty"]
)
def test_bad_inputs_rejected_before_export(tmp_path, case):
    row = _row(0)
    rows = [row]
    if case == "double":
        row["pool"][1]["methods"] = ["lexical"]
    elif case == "mismatch":
        row["pool"][1]["key"] = row["pool"][0]["key"]
    elif case == "self":
        row["pool"][0].update(key=row["key"], title=row["title"])
    elif case == "label":
        row["pool"][0]["methods"] = "lexical"
    elif case == "repeated":
        rows *= 2
    elif case == "empty":
        row["pool"].clear()
    with pytest.raises(ValueError):
        _prepare(tmp_path / "run", rows)
    assert not (tmp_path / "run").exists()


def test_mixed_ballots_incorrect_votes_and_replayed_keys(tmp_path):
    path = tmp_path / "run"
    trial.demo(path)
    a = _rate(path, "a", _useful)
    with pytest.raises(ValueError):
        trial.score(path, a, a)
    for invalid in [lambda _: "wrong", lambda _: None]:
        b = _rate(path, "b", invalid)
        with pytest.raises(ValueError):
            trial.score(path, a, b)
    b = _rate(path, "b", _useful)
    foreign = tmp_path / "foreign"
    trial.demo(foreign)
    with pytest.raises(ValueError):
        trial.score(foreign, a, b)
    data = json.loads(b.read_text())
    data["answers"]["unrelated"] = "useful"
    b.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        trial.score(path, a, b)
    b.write_text('{"answers":{},"answers":{}}')
    with pytest.raises(ValueError, match="Duplicate"):
        trial.score(path, a, b)


def test_access_stop_overrides_partial_review(tmp_path):
    path = tmp_path / "run"
    trial.demo(path)
    a = _rate(path, "a", lambda _: "inaccessible", n=1)
    b = _rate(path, "b", _useful)
    report = trial.score(path, a, b)
    assert report["jointly_rated"] == 1
    assert report["disagreements"] == 1
    assert report["status"] == "hold"
    assert {"access_stop", "incomplete_primary_ratings"} <= set(report["reasons"])
    assert report["primary"]["bootstrap_95_pp"] is None
    assert not (path / "review-c.html").exists()


def test_changing_comparison_invalidates_returned_ballots(tmp_path):
    path = tmp_path / "run"
    trial.demo(path)
    a = _rate(path, "a", _useful)
    b = _rate(path, "b", _useful)
    manifest = path / "manifest.json"
    study = json.loads(manifest.read_text())
    study["baseline"], study["challenge"] = study["challenge"], study["baseline"]
    manifest.write_text(json.dumps(study))
    with pytest.raises(ValueError):
        trial.score(path, a, b)


def test_ties_use_a_new_blind_and_require_both_complete(tmp_path):
    path = tmp_path / "run"
    trial.demo(path)
    a = _rate(path, "a", _useful)
    b = _rate(path, "b", _misleading)
    report = trial.score(path, a, b)
    assert report["raw_agreement"] == 0
    assert report["disagreements"] == 5
    assert "awaiting_adjudication" in report["reasons"]
    c = _rate(path, "c", _useful, n=3)
    assert "awaiting_adjudication" in trial.score(path, a, b, c)["reasons"]
    c = _rate(path, "c", _useful)
    result = trial.score(path, a, b, c)
    assert result["adjudicated"] == 5
    assert "practice_only" in result["reasons"]
    assert result["policies"]["lexical"]["useful"] == 3
    assert result["skipped_query_control_pairs"]["useful"] == 1
    changed = _rate(path, "b", lambda _: "unresolved")
    with pytest.raises(ValueError):
        trial.score(path, a, changed, c)


def test_custodian_cannot_override_direct_inaccessible_response(tmp_path):
    path = tmp_path / "run"
    trial.demo(path)
    a = _rate(path, "a", _useful)
    b = _rate(path, "b", _misleading)
    trial.score(path, a, b)
    c = _rate(path, "c", lambda _: "inaccessible", n=1)
    assert "access_stop" in trial.score(path, a, b, c)["reasons"]
    b = _rate(path, "b", lambda _: "inaccessible")
    with pytest.raises(ValueError):
        trial.score(path, a, b, c)


def test_partial_ratings_show_denominators_no_early_winner(tmp_path):
    path = tmp_path / "run"
    _prepare(path, [_row(i) for i in range(44)] + [_row(44, [None])])
    a = _rate(path, "a", _fixed)
    b = _rate(path, "b", _fixed, n=0)
    report = trial.score(path, a, b)
    assert report["status"] == "hold"
    assert report["raw_agreement"] is None
    assert report["primary"]["useful_difference_pp"] is None
    assert report["policies"]["hybrid"]["pairs"] == 44
    assert report["policies"]["hybrid"]["pending"] == 44
    assert report["primary"]["bootstrap_95_pp"] is None


def test_paired_cluster_bootstrap_is_repeatable_and_private(tmp_path):
    path = tmp_path / "run"
    _prepare(path, [_row(i) for i in range(60)] + [_row(60, [None])])
    a = _rate(path, "a", _fixed)
    b = _rate(path, "b", _fixed)
    report = trial.score(path, a, b)
    assert report == trial.score(path, a, b)
    assert report["status"] == "eligible_for_pilot_review"
    assert report["primary"]["paired_blocks"] == 30
    assert report["primary"]["useful_difference_pp"] == 66.6667
    low, high = report["primary"]["bootstrap_95_pp"]
    assert 0 < low < 66 < high <= 100
    assert report["policies"]["lexical"]["unresolved"] == 40
    assert report["policies"]["hybrid"]["useful"] == 60
    serialized = json.dumps(report)
    assert not any(text in serialized for text in ("r/q#", "Issue", "day-", "ballot"))


def test_no_block_no_controls_unequal_budget_or_degenerate_scores(tmp_path):
    path = tmp_path / "run"
    rows = [_row(i) for i in range(60)]
    rows[0].pop("cluster")
    rows[1]["pool"].pop()
    _prepare(path, rows)
    result = trial.score(path, _rate(path, "a", _fixed), _rate(path, "b", _fixed))
    assert {
        "empty_or_unequal_budgets",
        "missing_block_ids",
        "no_skipped_controls",
    } <= set(result["reasons"])
    path = tmp_path / "other"
    _prepare(path, [_row(i) for i in range(44)] + [_row(44, [None])])
    result = trial.score(path, _rate(path, "a", _useful), _rate(path, "b", _useful))
    assert "degenerate_interval" in result["reasons"]


def test_paired_loss_is_held(tmp_path):
    def rate(row):
        return "misleading" if _fixed(row) == "useful" else "useful"

    path = tmp_path / "run"
    _prepare(path, [_row(i) for i in range(60)] + [_row(60, [None])])
    report = trial.score(path, _rate(path, "a", rate), _rate(path, "b", rate))
    assert report["status"] == "hold"
    assert {"more_misleading_links", "uncertain_or_negative_gain"} <= set(
        report["reasons"]
    )
