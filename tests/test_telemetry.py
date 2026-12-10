"""Telemetry and probe checks against a real file-backed queue with a tiny encoder."""

from concurrent.futures import ThreadPoolExecutor
import json

import numpy as np
import pytest

from caselink.api import app_for
from caselink.corpus import Titles
from caselink.evidence import render
from caselink.replay import live
from caselink.service import Matcher, Queue
from caselink.telemetry import LATENCY, REQUESTS, Telemetry


@pytest.fixture
def queue(tmp_path):
    def encode(texts):
        if "private outage" in texts:
            raise RuntimeError("hidden provider response")
        return np.repeat([[1.0, 0.0]], len(texts), axis=0)

    rows = Titles(["first", "second"], ["Alpha", "Beta"])
    return Queue(
        "private-queue", Matcher(rows, np.eye(2), encode), tmp_path / "review #1.sqlite"
    )


def test_probe_evidence_and_queue_metrics_are_independent(queue):
    with live(app_for(queue)) as http:
        assert http.get("/healthz").json() == {"status": "ok"}
        assert http.get("/readyz").json() == {"status": "ready"}
        response = http.get("/evidence")
        assert response.status_code == 200 and response.text == render()
        assert "private-queue" not in response.text
        assert http.get("/v1/metrics").json() == queue.metrics()
        http.post("/v1/retire", json={"source": "first"}).raise_for_status()
        response = http.get("/readyz")
        assert response.status_code == 503 and response.json() == {
            "status": "unavailable"
        }
        assert http.get("/healthz").status_code == 200
        assert 'route="/readyz",status="503"} 1' in http.get("/metrics").text
        assert http.get("/v1/metrics").json()["retired_sources"] == 1


def test_probe_fails_closed_on_snapshot_replacement_and_missing_file(queue):
    with live(app_for(queue)) as http:
        with queue.connection(write=True) as db:
            db.execute("UPDATE snapshot SET signature='private-replacement'")
        assert http.get("/readyz").status_code == 503
        saved = queue.path.with_suffix(".backup")
        queue.path.rename(saved)
        assert http.get("/readyz").status_code == 503
        assert not queue.path.exists()
        assert http.get("/metrics").status_code == 200


def test_unmatched_requests_and_input_errors_have_bounded_labels(queue):
    with live(app_for(queue)) as http:
        for n in range(4):
            assert http.get(f"/unrecognised-private-{n}").status_code == 404
            assert http.get(f"/v1/batches/private-{n}?q=private").status_code == 404
        bad = {
            "batch": "private",
            "capacity": 2,
            "tickets": [{"key": "draft", "title": "private outage"}],
        }
        assert http.post("/v1/batches", json=bad).status_code == 422
        assert http.post("/v1/batches", json=bad | {"capacity": 1}).status_code == 503
        assert (
            http.get(
                "/v1/metrics", headers={"origin": "https://private.example"}
            ).status_code
            == 403
        )
        first = http.get("/metrics")
        assert (
            first.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
        )
        assert first.text == http.get("/metrics").text
        assert "private" not in first.text and "hidden" not in first.text
        assert 'route="unmatched",status="404"} 4' in first.text
        assert 'route="/v1/batches/{batch}",status="404"} 4' in first.text
        assert 'route="/v1/batches",status="422"} 1' in first.text
        assert 'route="/v1/batches",status="503"} 1' in first.text
        assert 'route="unmatched",status="403"} 1' in first.text


def test_unexpected_failure_does_not_return_or_collect_debug_text(queue, monkeypatch):
    def boom():
        raise RuntimeError("do not leak")

    monkeypatch.setattr(queue, "metrics", boom)
    with live(app_for(queue)) as http:
        response = http.get("/v1/metrics")
        assert response.status_code == 500
        assert (
            response.headers["x-request-id"]
            and response.headers["cache-control"] == "no-store"
        )
        text = http.get("/metrics").text
        assert "do not leak" not in text + json.dumps(response.json())
        assert 'route="/v1/metrics",status="500"} 1' in text


def test_histogram_boundaries_and_cardinality_under_concurrent_recording():
    metrics = Telemetry({"/healthz"})

    def record(i):
        metrics.observe(f"PRIVATE-{i}", f"/private-{i}", 404, 0.01 if i % 2 else 31.0)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(record, range(200)))
    labels = 'method="OTHER",route="unmatched"'
    text = metrics.render()
    assert "private" not in text.lower()
    assert f'{REQUESTS}{{{labels},status="404"}} 200' in text
    assert f'{LATENCY}_bucket{{{labels},le="0.01"}} 100' in text
    assert f'{LATENCY}_bucket{{{labels},le="30"}} 100' in text
    assert f'{LATENCY}_bucket{{{labels},le="+Inf"}} 200' in text
    assert f"{LATENCY}_count{{{labels}}} 200" in text
    assert f"{LATENCY}_sum{{{labels}}} 3101." in text
