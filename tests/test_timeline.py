import numpy as np
import pytest

from caselink.github_source import normalize
from caselink.temporal import replay


def test_opening_title_only_and_foreign_link():
    item = dict(
        title="After triage",
        number=1,
        createdAt="2024-01-01T00:00:00Z",
        timelineItems={"nodes": [{"previousTitle": "First title"}]},
        stateReason="DUPLICATE",
        duplicateOf={
            "__typename": "Issue",
            "number": 2,
            "repository": {"nameWithOwner": "other/abc"},
        },
    )
    result = normalize("abc", item)
    assert result["subject"] == "First title" and result["renamed"]
    assert result["linked"] is None
    item["duplicateOf"]["repository"]["nameWithOwner"] = "OpenAI/abc"
    assert normalize("abc", item)["linked"] == 2
    item["duplicateOf"] = {"__typename": "PullRequest"}
    assert normalize("abc", item)["linked"] is None


def event(num, when, title, target=None):
    return dict(
        number=num,
        created=when,
        subject=title,
        renamed=False,
        marked=target is not None,
        linked=target,
    )


def test_time_filter_removes_ties_later_self_and_unresolved():
    rows = [
        event(1, "00", "connection reset"),
        event(2, "01", "connection lost", 1),
        event(3, "01", "connection lost", 2),
        event(4, "02", "ignore", 5),
        event(5, "03", "ignore", 5),
        event(6, "04", "missing", 9),
    ]
    result = replay(rows, np.eye(6))
    assert result["eligible"] == result["bge_hit1"] == result["bm25_hit1"] == 1
    assert result["not_strictly_earlier"] == 3
    assert result["no_resolvable_same_repo_issue"] == 1
    assert result["marked"] == 5


def test_future_and_same_second_neighbours_cannot_change_retrieval():
    rows = [
        event(1, "01", "reset connection"),
        event(2, "02", "connection reset", 1),
        event(3, "02", "connection reset"),
        event(4, "03", "connection reset"),
    ]
    embeddings = np.array([[0.0, 1.0], [1.0, 0.0], [1.0, 0.0], [1.0, 0.0]])
    before = replay(rows[:2], embeddings[:2])
    after = replay(rows, embeddings)
    for key in ("bm25_hit1", "bge_hit1", "eligible"):
        assert before[key] == after[key] == 1
    assert before["identical_opening_titles"] == 0


@pytest.mark.parametrize("ids", [[2, 1], [1, 1]])
def test_bad_history_is_rejected(ids):
    rows = [event(i, str(i), "x") for i in ids]
    with pytest.raises(ValueError):
        replay(rows, np.eye(2))
