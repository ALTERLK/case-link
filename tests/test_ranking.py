import json
from math import log

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from caselink import corpus
from caselink.audit import compare
from caselink.config import ALL, CAL, FIT, HOLDOUT, MODEL, SCORER
from caselink.corpus import Titles
from caselink.encode import fingerprint
from caselink.fetch import MANIFEST, sources
from caselink.metrics import bootstrap
from caselink.retrieve import KeywordIndex, best, fuse, priority, select, shortlist


def test_split_and_pinned_files():
    assert len(set(ALL)) == len(ALL) == 12
    assert (len(FIT), len(CAL), len(HOLDOUT)) == (4, 2, 6)
    hashes = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert set(hashes) == {url for url, _ in sources("all")}
    assert len(set(path for _, path in sources("all"))) == len(hashes)
    assert all(len(bytes.fromhex(v)) == 32 for v in hashes.values())
    assert {path.parent for _, path in sources("encoder")} == {MODEL}
    assert all(path.parent != SCORER for _, path in sources("demo"))
    assert len(list(sources("demo"))) == len(list(sources("encoder"))) + 3


def test_never_read_post_bodies(monkeypatch, tmp_path):
    monkeypatch.setattr(corpus, "DATA", tmp_path)
    folder = tmp_path / "gis"
    folder.mkdir()
    pq.write_table(
        pa.table(
            {
                "_id": ["a", "b"],
                "title": ["Title A", "Title B"],
                "text": ["answer", "banner"],
            }
        ),
        folder / "corpus.parquet",
    )
    pq.write_table(
        pa.table({"_id": ["c"], "text": ["Question"]}), folder / "queries.parquet"
    )
    documents = corpus.load("gis", "corpus")
    queries = corpus.load("gis", "queries")
    assert documents.texts == ["Title A", "Title B"]
    assert queries.texts == ["Question"]
    links = folder / "links.tsv"
    header = "query-id\tcorpus-id\tscore\n"
    links.write_text(header + "c\ta\t1\nc\tb\t1\n", encoding="utf-8")
    assert corpus.truth("gis", documents, queries) == [{0, 1}]
    links.write_text(header + "c\ta\t0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing"):
        corpus.truth("gis", documents, queries)
    with pytest.raises(ValueError, match="also present"):
        corpus.truth("gis", documents, documents)


def test_cache_invalidates_on_order_and_title():
    a = Titles(["A", "B"], ["foo", "bar"])
    assert fingerprint(a) != fingerprint(Titles(["A", "B"], ["foo", "xyz"]))
    assert fingerprint(a) != fingerprint(Titles(["B", "A"], ["bar", "foo"]))


@pytest.mark.parametrize("n", [0, 1, 17, 130])
def test_stable_top_k_strict_masks(n):
    rng = np.random.default_rng(42)
    values = rng.choice([1.0, 2.0, 0.0, 2.0, -np.inf], n)
    for capacity in [0, 1, 5, 17, n + 1]:
        expected = sorted(
            (i for i in range(n) if np.isfinite(values[i])),
            key=lambda i: (-values[i], i),
        )
        assert list(best(values, capacity)) == expected[:capacity]


def test_abstain_and_budget():
    scores = np.array([0.9, 0.8])
    assert priority(scores, np.array([0, 1])) == pytest.approx(0.1)
    assert priority(scores, np.array([0])) == -np.inf
    gaps = np.array([0.1, 0.11, 0.2, 0.08, -np.inf, np.nan])
    assert select(gaps, 8, 0.1).tolist() == [2, 1, 0]
    assert select(gaps, 2, 0.1).tolist() == [2, 1]
    with pytest.raises(ValueError):
        select(gaps, -1)


def test_bm25_manual_idf_normalisation_and_unique_terms():
    index = KeywordIndex(["a a", "a b", "c d"])
    scores = index.scores(["a A", "a", "missing"])
    idf = log(1 + 1.5 / 2.5)
    np.testing.assert_allclose(scores[0], [idf * 2 * 2.2 / 3.2, idf, 0], rtol=1e-6)
    np.testing.assert_array_equal(scores[0], scores[1])
    assert not scores[2].any()


def test_consensus_shortlist_and_no_keyword_hit():
    dense = np.arange(60)
    keyword = np.array([8, 200, 201])
    order = fuse(dense, keyword)
    assert order[0] == 8
    pool = shortlist(dense, keyword, order)
    assert len(pool) == len(set(pool)) == 10
    assert pool[:6] == [0, 1, 2, 8, 200, 201]
    assert fuse(dense, np.array([])) == list(dense)


def test_resampling_keeps_the_same_queue_for_identical_signals():
    rows = {
        "one": {
            "top1": np.repeat((np.arange(40) % 2 == 0)[:, None], 4, axis=1),
            "signals": np.repeat(np.arange(40)[:, None], 4, axis=1),
        }
    }
    results = bootstrap(rows, reps=103)
    assert results == bootstrap(rows, reps=103)
    assert results["gap_minus_raw_pp"] == results["gap_minus_local_pp"] == [0.0, 0.0]


def test_replacement_accounting():
    scores = np.zeros((40, 2))
    scores[:3] = [[0.99, 0.6], [0.95, 0.94], [0.9, 0.7]]
    result = compare(scores, np.arange(40) % 2 == 0)
    assert (result["raw_5"], result["gap_5"]) == (1, 2)
    assert result["hits_in"] - result["hits_out"] == 1
    assert result["shared_slots"] + result["replaced_slots"] == 2
