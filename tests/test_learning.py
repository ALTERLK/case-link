import json
import numpy as np
import pytest
from caselink import context, learn, pilot, shadow, trial, transfer
from caselink.config import OUTPUT
from caselink.ranker import Policy, features, cues


def test_context_masks_and_empty_cohort():
    y = np.array([[0, 0], [0, 1], [1, 1]], bool)
    z = np.array([[0.6, 0.4], [0.2, 0.8], [0.1, 0.9]])
    s = context.threshold_check(np.array([[0.1, 0.5], [0.3, 0.5]]), z, y)
    assert (s["negative_only_pools"], s["negative_only_suggested"]) == (2, 1)
    assert s["natural_empty_suggested"] == 1 and s["top1"] == 2
    assert context.grade(z, ~np.ones_like(y))[0]["map_answerable"] is None
    assert context.clean("failure https : / / path") == "failure"
    assert context.clean("failure duplicate of 123456") == "failure"


def test_overlap_checks_document_roles_and_reversed_examples():
    d = {i: (t, "") for i, t in enumerate(["a", "b", "c", " A ", "d"])}
    mask, details = context.overlap(
        [(0, [1], None, None)],
        [(1, [0], None, None), (2, [1], None, None), (3, [4], None, None)],
        d,
    )
    assert mask.tolist() == [False, True, False] and details["reversed_pairs"] == 1


def test_malformed_pool_rejected(tmp_path):
    bad = tmp_path / "query.txt"
    bad.write_text("one\ttwo\ttwo two\t0 0\n", encoding="utf8")
    with pytest.raises(ValueError):
        context.lists(bad)


def test_bounded_features_and_version_conflict():
    ids, x = features(
        "test v1.3 CsvError",
        ["test v1.1 CsvError", "CsvError v1.3"],
        np.array([0.8, 0.1]),
        np.array([0, 3]),
    )
    assert ids.tolist() == [0, 1] and x[:, 8].tolist() == [1, 0] and x[0, 9] > 0
    assert cues("foo/bar")[2] == {"foo/bar"}
    assert Policy.load().rank(x)[1].shape == ()
    with pytest.raises(ValueError):
        Policy.load().rank(x[:1])
    with pytest.raises(ValueError):
        features("test", ["a"], np.array([np.nan]), np.array([0]))


def test_fit_separate_stages_and_roundtrip(tmp_path):
    rng = np.random.default_rng(19)
    x = rng.normal(size=(300, 10, 11))
    y = rng.uniform(size=(300, 10)) < 0.2
    policies = {}
    for name in ("hybrid", "full"):
        policy = learn.fit((x[:200], y[:200]), (x[200:], y[200:]), name == "full")
        path = tmp_path / "sample.json"
        path.write_text(json.dumps({name: policy.dump()}), encoding="utf-8")
        loaded = Policy.load(name, path)
        a = x[:4, :, : len(loaded.pair.weights)]
        np.testing.assert_allclose(policy.rank(a)[1], loaded.rank(a)[1])
        policies[name] = loaded
    scored = learn.compare(x, y, policies)
    assert learn.counts(scored)["slots"] == 15
    assert learn.paired([scored], "hybrid", "hybrid", reps=50)["queue_pp_interval"] == [
        0,
        0,
    ]


def test_historical_grade():
    rows = [
        dict(created=s, number=i, marked=i > 1, linked=0)
        for i, s in enumerate(["a", "a", "b", "c"])
    ]
    predictions = [{}, {}, {"gap": (0, 0.6)}, {"gap": (1, 0.1)}]
    grade = transfer.grade(rows, predictions)
    assert grade["eligible"] == 2 and grade["gap_top1"] == 1
    predictions[1] = {"gap": (0, 1.0)}
    with pytest.raises(ValueError):
        transfer.grade(rows, predictions)


def test_release_reports():
    def read(k):
        return json.loads((OUTPUT / (k + ".json")).read_text(encoding="utf-8"))

    ref = read("sdk")["total"]
    stats = read("transfer")
    tot = stats["total"]
    for k, v in tot.items():
        assert sum(row[k] for row in stats["by_repo"].values()) == v
    assert tot["issues"] == ref["issues"] and tot["eligible"] == ref["eligible"]
    assert (
        tot["gap_top1"] == ref["bge_hit1"] and tot["lexical_top1"] == ref["bm25_hit1"]
    )
    for name, stats in read("drill")["runs"].items():
        for run in stats:
            assert (
                run["consistent_redeliveries"]
                == run["read_after_reopen"]
                == run["batches"]
            )
            if name == "coalesced":
                assert run["encoder_calls"] == run["batches"]
    q = read("context")
    assert q["test_pairs"] == 20 * q["test_queries"]
    for k, m in q["paired_by_query"].items():
        a, b = k.split("_vs_")
        assert (
            q["measures"][a]["top1"] - q["measures"][b]["top1"]
            == m["gained"] - m["lost"]
        )


def test_checkpoint_bound_ballots(tmp_path, monkeypatch):
    rows = [dict(number=i + 1, created=str(i), subject=f"Title {i}") for i in range(5)]
    matches = [{}, {}, {"gap": (0, 0.7), "hybrid": (1, 0.8)}, {"hybrid": (2, 0.4)}, {}]
    name = "sample/package"
    plan = tmp_path / "input"
    folder = tmp_path / "packets"
    pool, meta = shadow.build(name, rows, matches, "gap", "hybrid", 1, 1)

    def loader(*args):
        return rows

    shadow.publish(plan, name, rows, pool, meta, loader)
    verify = shadow.verify
    monkeypatch.setattr(shadow, "verify", lambda folder: verify(folder, loader))
    assert pilot.prepare(plan, folder)["controls"] == 1
    m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for i in ("a", "b"):
        packet = trial._packet(m, i, range(len(m["pairs"])))
        (folder / i).write_text(
            json.dumps({"version": 1, "ballot": packet["ballot"], "answers": {}}),
            encoding="utf8",
        )
    assert pilot.score(plan, folder, folder / "a", folder / "b")["status"] == "hold"
    rows.append(dict(number=99, created="5", subject="newer unrelated ticket"))
    rows[0]["updated"] = "8"
    assert pilot.checked(folder, plan)["through"] == "4"
    rows.pop(0)
    with pytest.raises(ValueError):
        pilot.score(plan, folder, folder / "a", folder / "b")
