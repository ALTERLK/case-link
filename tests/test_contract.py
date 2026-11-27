import json

import numpy as np
import pytest

from caselink.api import app_for
from caselink.corpus import Titles
from caselink.replay import live
from caselink.serve import archive
from caselink.service import Matcher, Queue


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    def model(texts):
        if texts == ["Fail once"]:
            raise RuntimeError("detail is private")
        return np.array([[1.0, 0.0]] * len(texts))

    q = Queue(
        "sample",
        Matcher(Titles(["x", "y"], ["First", "Second"]), np.eye(2), model),
        tmp_path_factory.mktemp("db") / "queue.sqlite",
    )
    with live(app_for(q)) as http:
        yield http


def valid():
    return {
        "batch": "q1",
        "capacity": 1,
        "tickets": [{"key": "t", "title": "private data"}],
    }


def test_offline_capacity_explorer(client):
    page = client.get("/study")
    assert page.status_code == 200 and "__RESULTS__" not in page.text
    assert 'id="budget"' in page.text
    assert "private data" not in page.text and 'src="http' not in page.text
    assert '"slots_5":360' in page.text


def test_landing_and_metrics(client):
    assert "Build queue" in client.get("/").text
    assert client.get("/v1/sample").json() == {"titles": []}
    result = client.get("/v1/metrics")
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert result.headers["x-request-id"]
    assert "private data" not in result.text


@pytest.mark.parametrize(
    "override",
    [
        {"capacity": -1},
        {"capacity": True},
        {"capacity": "1"},
        {"capacity": 2},
        {"tickets": []},
        {"tickets": [{"key": "t", "title": " "}]},
        {"tickets": [{"key": "t", "title": "a" * 513}]},
        {"tickets": valid()["tickets"] * 2},
        {"tickets": [{"key": str(i), "title": "test"} for i in range(257)]},
        {"batch": "invalid id"},
        {"body": "private data"},
    ],
)
def test_invalid_input_does_not_echo_title(client, override):
    result = client.post("/v1/batches", json=valid() | override)
    assert result.status_code == 422
    assert "private data" not in result.text


def test_local_origin_and_host(client):
    assert (
        client.post(
            "/v1/batches", json=valid(), headers={"Origin": "https://example.org"}
        ).status_code
        == 403
    )
    assert client.get("/v1/metrics", headers={"Host": "example.org"}).status_code == 400


def test_api_retry_review_and_retirement(client):
    post = client.post("/v1/batches", json=valid())
    assert post.status_code == 200 and "private data" not in post.text
    assert post.json() == client.get("/v1/batches/q1").json()
    assert client.post("/v1/batches", json=valid() | {"capacity": 0}).status_code == 409
    feedback = {"ticket": "t", "source": "x", "outcome": "accept"}
    for _ in range(2):
        assert client.post("/v1/batches/q1/feedback", json=feedback).status_code == 200
    assert client.post("/v1/retire", json={"source": "x"}).json()["invalidated"] == 1
    assert client.post("/v1/batches/q1/feedback", json=feedback).status_code == 409
    assert client.get("/v1/batches/q1").json()["items"] == [
        {"ticket": "t", "status": "retired"}
    ]


def test_unavailable_model(client):
    r = client.post(
        "/v1/batches",
        json={
            "batch": "bad",
            "capacity": 1,
            "tickets": [{"key": "x", "title": "Fail once"}],
        },
    )
    assert r.status_code == 503 and r.headers["retry-after"] == "2"
    assert "private" not in r.text and "Fail once" not in r.text
    assert client.get("/v1/batches/bad").status_code == 404


def test_read_local_archive(tmp_path):
    src = tmp_path / "rows.json"
    src.write_text(json.dumps([{"id": 1, "title": "A"}, {"id": "a2", "title": "B"}]))
    assert archive(src).ids == ["1", "a2"]
    src.write_text(json.dumps([{"id": 1, "title": "A"}, {"id": 1, "title": "B"}]))
    with pytest.raises(ValueError):
        archive(src)
