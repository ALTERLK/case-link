from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Event

import numpy as np
import pytest

from caselink.corpus import Titles
from caselink.service import Conflict, Matcher, Missing, Queue, Ticket, Unavailable

ROWS = Titles(["p1", "p2", "p3"], ["Earlier A", "Earlier B", "Earlier C"])
BATCH = [Ticket("t1", "private example one"), Ticket("t2", "private example two")]


def model(texts):
    return np.array(
        [[1, 0, 0] if t.endswith("one") else [0, 0.8, 0.6] for t in texts], dtype=float
    )


def make(tmp_path, encode=model, floor=0.08):
    return Queue(
        "sample", Matcher(ROWS, np.eye(3), encode, floor), tmp_path / "q.sqlite"
    )


def test_no_input_or_reference_title_in_database(tmp_path):
    q = make(tmp_path)
    q.submit("a", BATCH, 1)
    data = q.path.read_bytes()
    assert all(x.title.encode() not in data for x in BATCH)
    assert all(t.encode() not in data for t in ROWS.texts)


def test_budget_excludes_low_priority_even_when_input_order_reversed(tmp_path):
    q = make(tmp_path)
    rows = q.submit("a", list(reversed(BATCH)), 1)["items"]
    assert rows[0]["ticket"] == "t1" and rows[0]["source"] == "p1"
    assert rows[1] == {"ticket": "t2", "status": "over_capacity"}
    assert not q.metrics()["active_feedback"]


def test_zero_capacity_exposes_no_reference(tmp_path):
    result = make(tmp_path).submit("a", BATCH, 0)
    assert all(
        "source" not in x and x["status"] == "over_capacity" for x in result["items"]
    )


def test_floor_beats_capacity(tmp_path):
    rows = make(tmp_path, floor=0.5).submit("a", BATCH, 2)["items"]
    assert rows[1]["status"] == "ambiguous"
    assert "reference" not in rows[1]


def test_each_review_records_one_vote(tmp_path):
    q = make(tmp_path)
    q.submit("a", BATCH, 1)
    assert q.vote("a", "t1", "p1", "reject") == q.vote("a", "t1", "p1", "reject")
    assert q.metrics()["active_feedback"] == {"reject": 1}
    with pytest.raises(Conflict):
        q.vote("a", "t1", "p1", "accept")
    with pytest.raises(Conflict):
        q.vote("a", "t2", "p2", "accept")


def test_invalid_vote_and_missing_references(tmp_path):
    q = make(tmp_path)
    with pytest.raises(Missing):
        q.get("missing")
    with pytest.raises(Missing):
        q.retire("unknown")
    with pytest.raises(Missing):
        q.vote("a", "t1", "p1", "accept")
    with pytest.raises(ValueError):
        q.vote("a", "t1", "p1", "other")
    q.submit("a", BATCH, 1)
    with pytest.raises(Conflict):
        q.vote("a", "t1", "p2", "accept")


def test_retry_after_restart_does_not_run_model(tmp_path):
    previous = make(tmp_path).submit("a", BATCH, 1)
    q = make(tmp_path, lambda _: pytest.fail("Unexpected inference"))
    assert q.submit("a", BATCH, 1) == previous
    with pytest.raises(Conflict):
        q.submit("a", BATCH, 2)
    with pytest.raises(Conflict):
        q.submit("a", [Ticket("t1", "changed"), BATCH[1]], 1)


def test_snapshot_guard(tmp_path):
    make(tmp_path)
    with pytest.raises(ValueError, match="new database"):
        make(tmp_path, floor=0.8)
    with pytest.raises(ValueError, match="new database"):
        Queue("other", Matcher(ROWS, np.eye(3), model), tmp_path / "q.sqlite")
    with pytest.raises(ValueError, match="new database"):
        Queue(
            "sample",
            Matcher(Titles(ROWS.ids, ["a", "b", "c"]), np.eye(3), model),
            tmp_path / "q.sqlite",
        )


def test_concurrent_requests_commit_only_once(tmp_path):
    calls = []

    def counted(titles):
        calls.append(len(titles))
        return model(titles)

    q = make(tmp_path, counted)
    with ThreadPoolExecutor(8) as workers:
        results = list(workers.map(lambda _: q.submit("a", BATCH, 1), range(24)))
    assert results == [results[0]] * len(results)
    assert calls == [2]
    assert not q._inflight
    assert q.metrics()["batches"] == 1
    assert sum(q.metrics()["decisions"].values()) == 2


def test_failed_leader_does_not_poison_retries(tmp_path):
    started, release = Event(), Event()
    calls = []

    def flaky(titles):
        calls.append(len(titles))
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
            raise RuntimeError("transient")
        return model(titles)

    q = make(tmp_path, flaky)
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(q.submit, "k", BATCH, 1)
        assert started.wait(5)
        follow = pool.submit(q.submit, "k", BATCH, 1)
        release.set()
        with pytest.raises(Unavailable):
            first.result(timeout=5)
        assert follow.result(timeout=5) == q.get("k")
    assert calls == [2, 2] and q.metrics()["batches"] == 1


def test_conflicting_votes_are_serialized(tmp_path):
    q = make(tmp_path)
    q.submit("a", BATCH, 1)

    def send(v):
        try:
            return q.vote("a", "t1", "p1", v)["outcome"]
        except Conflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        submitted = list(pool.map(send, ["accept", "reject"]))
    assert submitted.count(None) == 1
    assert sum(q.metrics()["active_feedback"].values()) == 1


def test_retirement_during_inference(tmp_path):
    started, release = Event(), Event()

    def slow(titles):
        started.set()
        assert release.wait(5)
        return model(titles)

    q = make(tmp_path, slow)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(q.submit, "a", BATCH, 2)
        assert started.wait(5)
        try:
            q.retire("p1")
        finally:
            release.set()
        data = future.result(timeout=5)
    assert all(r.get("source") != "p1" for r in data["items"])
    assert q.metrics()["retired_sources"] == 1
    assert q.get("a") == data


def test_retirement_removes_previous_suggestion_and_its_vote_from_metrics(tmp_path):
    q = make(tmp_path)
    q.submit("a", BATCH, 1)
    q.vote("a", "t1", "p1", "accept")
    assert q.metrics()["active_feedback"] == {"accept": 1}
    assert q.retire("p1") == {"invalidated": 1}
    assert q.retire("p1") == {"invalidated": 0}
    assert q.metrics()["active_feedback"] == {}
    row = next(x for x in q.submit("a", BATCH, 1)["items"] if x["ticket"] == "t1")
    assert row == {"ticket": "t1", "status": "retired"}
    with pytest.raises(Conflict):
        q.vote("a", "t1", "p1", "accept")


@pytest.mark.parametrize("sources", [("p1", "p2"), ("p1", "p2", "p3")])
def test_one_or_zero_sources_yields_no_recommendation(tmp_path, sources):
    q = make(tmp_path)
    for source in sources:
        q.retire(source)
    assert all(
        x["status"] == "insufficient_history" for x in q.submit("a", BATCH, 2)["items"]
    )


@pytest.mark.parametrize(
    "bad", [np.full((2, 3), np.nan), np.ones((1, 3)), np.ones((2, 4))]
)
def test_invalid_model_output_is_atomic(tmp_path, bad):
    q = make(tmp_path, lambda titles: bad)
    with pytest.raises(Unavailable):
        q.submit("a", BATCH, 2)
    assert q.metrics()["batches"] == 0
    assert make(tmp_path).submit("a", BATCH, 2)["items"]


def test_failure_after_first_insert_rolls_back(tmp_path):
    q = make(tmp_path)
    with sqlite3.connect(q.path) as con:
        con.execute("""CREATE TRIGGER abort_second BEFORE INSERT ON items WHEN NEW.ticket='t2'
                    BEGIN SELECT RAISE(ABORT,'simulated IO fault'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        q.submit("a", BATCH, 2)
    assert q.metrics()["batches"] == 0 and not q.metrics()["decisions"]
