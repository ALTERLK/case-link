"""Small causal and accounting checks using invented snapshots and fixed vectors."""

import json

import numpy as np
import pytest

from caselink import shadow
from caselink.adjudicate import Shortlist, prepare
from caselink.context import grade
from caselink.retrieve import KeywordIndex


def test_prefix_bm25_matches_rebuilt_prefix_with_repeated_terms_and_unicode():
    index = shadow.PrefixBM25()
    docs = [
        "Upload upload x v1.1 广东",
        "文档 Café v1.2",
        "— ?",
        "Café x v1.2 x x",
        "a_b upload UPLOAD",
        "x Ü Ü Ü",
    ]
    queries = [
        "x x upload UPLOAD",
        "V1.1",
        "广东 文档 Ü",
        "Café A_B",
        "unseenword",
        "!!!",
    ]
    for n, title in enumerate(docs, 1):
        index.add(title)
        expected = KeywordIndex(docs[:n]).scores(queries)
        actual = np.stack([index.score(query) for query in queries])
        np.testing.assert_allclose(actual, expected, rtol=2e-6, atol=1e-7)


def test_no_lexical_evidence_cannot_fill_slots():
    index = shadow.PrefixBM25()
    index.add("…")
    index.add("?!")
    np.testing.assert_array_equal(index.score("annotation"), [0, 0])
    assert shadow.allocate([{}, {}, {"lexical": (0, -np.inf)}], "lexical", 2) == {}
    rows = history()[:3]
    matches = shadow.match(rows, encode)
    assert "lexical" not in matches[2]
    with pytest.raises(ValueError):
        shadow.build("sample/tool", rows, matches, "lexical", "gap", 1, 0)


def history():
    return [
        {
            "number": n,
            "created": f"2026-02-01T12:00:0{second}Z",
            "subject": title,
            "body": "private context",
        }
        for n, (second, title) in enumerate(
            [
                (1, "first"),
                (1, "second"),
                (2, "needle"),
                (2, "needle"),
                (3, "needle"),
                (4, "second"),
                (5, "needle"),
            ],
            1,
        )
    ]


def encode(titles):
    # Deliberate equalities. Same-second rows are indistinguishable to the encoder.
    vocab = ["first", "second", "needle", "private context", "later"]
    return np.eye(len(vocab), dtype=np.float32)[[vocab.index(t) for t in titles]]


def test_append_and_future_labels_cannot_affect_earlier_rankings():
    rows = history()
    ranked = shadow.match(rows, encode, bodies=True)
    assert not any(ranked[:2])
    assert ranked[2] == ranked[3]
    assert "lexical" not in ranked[3] and ranked[4]["lexical"][0] == 2
    assert "context" in ranked[4]
    for i, methods in enumerate(ranked):
        assert all(rows[k]["created"] < rows[i]["created"] for k, _ in methods.values())
    changed = [row | {"linked": 999, "marked": True} for row in rows]
    changed[-1]["subject"] = "later"
    changed[-1]["body"] = "later"
    assert ranked[:-1] == shadow.match(changed, encode, bodies=True)[:-1]
    assert ranked[:-1] == shadow.match(rows[:-1], encode, bodies=True)


def test_body_policy_skips_incomplete_shortlists_and_preserves_title_baselines():
    rows = history()
    rows[0]["body"] = ""
    titles = shadow.match(rows, encode)
    with_bodies = shadow.match(rows, encode, bodies=True)
    assert all("context" not in m for m in with_bodies)
    assert with_bodies == titles


def test_unanswerable_pool_still_counts_against_capacity():
    scores = np.array([[9.0, 8.0], [1.0, 2.0], [3.0, 4.0], [5.0, 6.0]])
    labels = np.array([[0, 0], [0, 1], [1, 0], [0, 1]], dtype=bool)
    stats, hit = grade(scores, labels)
    assert hit.tolist() == [False, True, False, True]
    assert stats["top1"] == 2
    assert stats["25"] == {"reviews": 1, "useful": 0, "empty_pool_shown": 1}
    assert stats["map_answerable"] == pytest.approx(5 / 6, abs=1e-5)


@pytest.mark.parametrize("bad", [-1, 2, 3, 4])
def test_export_rechecks_even_a_precomputed_reference(bad):
    rows = history()
    matches = [{} for _ in rows]
    matches[3] = {"cosine": (0, 0.9), "gap": (bad, 0.8)}
    with pytest.raises(ValueError):
        shadow.build("sample/tool", rows, matches, "cosine", "gap", 1, 0)


def test_shared_pairs_control_budget_and_scope_are_consistent(tmp_path):
    repo = "sample/tool"
    rows = history()
    matches = [
        {},
        {},
        {"gap": (0, 0.9), "hybrid": (0, 0.8)},
        {"gap": (1, 0.8), "hybrid": (0, 0.7)},
        {"gap": (2, 0.7), "hybrid": (2, 0.2)},
        {"gap": (1, 0.2), "hybrid": (1, 0.9)},
        {"gap": (3, 0.1), "hybrid": (2, 0.3)},
    ]
    cases, stats = shadow.build(repo, rows, matches, "gap", "hybrid", 3, 9)
    assert stats["shared_queries"] == 2
    assert stats["shared_pairs"] == 1
    assert stats["controls"] == stats["eligible_skipped"] == 1
    assert stats["distinct_pairs"] == 3 * 2 - 1 + 1
    assert len(cases) == 5
    assert sum(not p["methods"] for query in cases for p in query["pool"]) == 1
    assert "private context" not in json.dumps(cases)
    for query in cases:
        job = prepare(Shortlist.model_validate(query), repo, "test-model", 256)
        assert set(job["aliases"].values()) == {p["key"] for p in query["pool"]}

    def loader(owner, name):
        assert (owner, name) == ("sample", "tool")
        return rows

    location = tmp_path / "snapshot"
    shadow.publish(location, repo, rows, cases, stats, loader)
    assert shadow.verify(location, loader)["repository"] == repo
    rows[-1]["subject"] = "later"
    with pytest.raises(ValueError):
        shadow.verify(location, loader)
