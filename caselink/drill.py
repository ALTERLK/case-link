"""Exercise a local API under racing deliveries, process restarts and stale approvals."""

from __future__ import annotations

import argparse
from statistics import median
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from .api import app_for
from .config import OUTPUT, WORK
from .corpus import load
from .encode import TextModel
from .metrics import write
from .replay import live, require
from .serve import create_queue

WORKERS = 8
N = 64
SIZE = 8


def run(queue, requests):
    expected = {}
    times = []
    raced = 0
    start = None
    with live(app_for(queue)) as client:

        def deliver(payload):
            t = perf_counter()
            body = client.post("/v1/batches", json=payload).raise_for_status().json()
            return payload["batch"], body, (perf_counter() - t) * 1000

        # Deliberately submit the same key on two workers, including first delivery.
        with ThreadPoolExecutor(max_workers=WORKERS) as workers:
            start = perf_counter()
            for name, body, ms in workers.map(
                deliver, [x for x in requests for _ in range(2)]
            ):
                times.append(ms)
                if name in expected:
                    require(expected[name] == body, "Concurrent decisions diverged")
                    raced += 1
                expected[name] = body
            seconds = perf_counter() - start
        require(len(expected) == raced == len(requests), "Unexpected batch count")
        for i in range(min(8, len(requests))):
            changed = {**requests[i], "capacity": 0}
            require(
                client.post("/v1/batches", json=changed).status_code == 409,
                "Key reuse must conflict",
            )
        metrics = client.get("/v1/metrics").raise_for_status().json()
        require(metrics["batches"] == raced, "Repeated commit")
    return expected, {
        "batches": raced,
        "tickets": sum(len(x["tickets"]) for x in requests),
        "workers": WORKERS,
        "submissions": len(times),
        "consistent_redeliveries": raced,
        "changed_payload_conflicts": min(8, len(requests)),
        "combined_submit_ms": {
            "p50": round(float(np.median(times)), 1),
            "p95": round(float(np.quantile(times, 0.95)), 1),
        },
        "wall_seconds": round(seconds, 2),
    }


def recover(queue, expected):
    with live(app_for(queue)) as client:
        for name, data in expected.items():
            response = client.get(f"/v1/batches/{name}").raise_for_status().json()
            require(data == response, "Restart lost committed decisions")
        cases = [
            (name, r)
            for name, v in expected.items()
            for r in v["items"]
            if r.get("source")
        ]
        require(bool(cases), "No testable decisions")
        targets = set()
        for _, r in cases:
            if len(targets) >= 8:
                break
            targets.add(r["source"])
        for item in sorted(targets):
            client.post("/v1/retire", json={"source": item}).raise_for_status()
        blocked = 0
        for name, r in cases:
            if r["source"] in targets:
                vote = {
                    "source": r["source"],
                    "ticket": r["ticket"],
                    "outcome": "accept",
                }
                require(
                    client.post(f"/v1/batches/{name}/feedback", json=vote).status_code
                    == 409,
                    "Stale approval accepted",
                )
                blocked += 1
        info = client.get("/v1/metrics").raise_for_status().json()
        require(
            not info["active_feedback"] and info["decisions"]["retired"] == blocked,
            "Feedback mismatch",
        )
        return {
            "read_after_reopen": len(expected),
            "retired": len(targets),
            "stale_approvals_blocked": blocked,
        }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    device = cli.parse_args().device
    data = load("wordpress", "queries")
    docs = load("wordpress", "corpus")
    requests = [
        {
            "batch": f"batch-{i}",
            "capacity": 1,
            "tickets": [
                {"key": data.ids[j], "title": data.texts[j]}
                for j in range(i * SIZE, (i + 1) * SIZE)
            ],
        }
        for i in range(N)
    ]
    model = TextModel(device)
    model([q["title"] for q in requests[0]["tickets"]])
    series = {"independent": [], "coalesced": []}
    reference = None
    for i, kind in enumerate(
        (
            "independent",
            "coalesced",
            "coalesced",
            "independent",
            "independent",
            "coalesced",
        )
    ):
        with TemporaryDirectory(dir=WORK) as tmp:

            def reopen():
                # Disable score filtering to force a review in every batch for the fault drill.
                return create_queue(
                    "wordpress", docs, model, Path(tmp) / "db.sqlite", floor=0.0
                )

            q = reopen()
            calls = 0

            def counted(items):
                nonlocal calls
                calls += 1
                return model(items)

            q.matcher.encode = counted
            if kind == "independent":
                q.submit = q._submit
            expected, results = run(q, requests)
            if reference is None:
                reference = expected
            require(expected == reference, "Decision drift across requests")
            if kind == "coalesced":
                require(calls == N, "Extra inference after retry")
            results.update(recover(reopen(), expected))
            results.update(run=i + 1, encoder_calls=calls)
            series[kind].append(results)
            print(kind, results, flush=True)
    summary = {
        k: {
            "encoder_calls": median(r["encoder_calls"] for r in rows),
            "median_wall_s": median(r["wall_seconds"] for r in rows),
            "median_run_p95_ms": median(r["combined_submit_ms"]["p95"] for r in rows),
        }
        for k, rows in series.items()
    }
    report = {
        "device": device,
        "collection": "wordpress",
        "floor": 0.0,
        "summary": summary,
        "runs": series,
    }
    write(OUTPUT / "drill.json", report)
    print(summary)


if __name__ == "__main__":
    main()
