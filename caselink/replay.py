"""Exercise the deployed path over loopback, including retries and stale reviews."""

from __future__ import annotations

from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
from socket import socket
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep

import httpx
import numpy as np
import uvicorn

from .api import app_for
from .config import HOLDOUT, OUTPUT
from .corpus import load, truth
from .encode import TextModel
from .metrics import write
from .serve import create_queue

BATCH = 128


@contextmanager
def live(app):
    config = uvicorn.Config(
        app, log_level="error", proxy_headers=False, access_log=False
    )
    server = uvicorn.Server(config)
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        until = monotonic() + 12
        try:
            while not server.started:
                if not thread.is_alive() or monotonic() > until:
                    raise RuntimeError("Local server did not start")
                sleep(0.01)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=90
            ) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(12)
            if thread.is_alive():
                raise RuntimeError("Local server did not stop")


def require(test, message):
    if not test:
        raise RuntimeError(message)


def run(domain, model, path):
    archive = load(domain, "corpus")
    queries = load(domain, "queries")
    labels = truth(domain, archive, queries)
    queue = create_queue(domain, archive, model, path)
    idx = {k: i for i, k in enumerate(queries.ids)}
    lookup = {k: i for i, k in enumerate(archive.ids)}
    latencies = []
    first = None
    slots = 0
    seen = set()
    matched = 0
    with live(app_for(queue)) as client:
        for start in range(0, len(queries.ids), BATCH):
            chunk = queries.ids[start : start + BATCH]
            tickets = [{"key": key, "title": queries.texts[idx[key]]} for key in chunk]
            request = {
                "batch": f"group-{start}",
                "tickets": tickets,
                "capacity": len(chunk) // 20,
            }
            slots += request["capacity"]
            before = monotonic()
            answer = client.post("/v1/batches", json=request)
            elapsed = 1000 * (monotonic() - before)
            answer.raise_for_status()
            latencies.append(elapsed)
            data = answer.json()
            retry = client.post("/v1/batches", json=request)
            require(
                retry.status_code == 200 and retry.json() == data,
                "Retry changed a decision",
            )
            ids = [r["ticket"] for r in data["items"]]
            require(
                sorted(ids) == sorted(chunk) and not seen.intersection(ids),
                "Ticket lost or duplicated",
            )
            seen.update(ids)
            reviews = [r for r in data["items"] if r["status"] == "review"]
            require(len(reviews) <= request["capacity"], "Review cap exceeded")
            for row in reviews:
                require(row["outcome"] is None, "An automated action was recorded")
                matched += int(lookup[row["source"]] in labels[idx[row["ticket"]]])
            if reviews and first is None:
                first = request, reviews[0]
        stats = client.get("/v1/metrics").raise_for_status().json()
        require(
            stats["batches"] == len(latencies), "Unexpected number of committed batches"
        )
        require(
            len(seen) == len(queries.ids)
            and sum(stats["decisions"].values()) == len(seen),
            "Incorrect coverage",
        )
        require(first is not None, "No review available for retirement test")
        # A simulated stale screen still submits the old reference after removal.
        request, row = first
        client.post("/v1/retire", json={"source": row["source"]}).raise_for_status()
        vote = {"source": row["source"], "ticket": row["ticket"], "outcome": "accept"}
        response = client.post(f"/v1/batches/{request['batch']}/feedback", json=vote)
        require(response.status_code == 409, "Obsolete review was accepted")
        after = client.post("/v1/batches", json=request).raise_for_status().json()
        require(
            all(r.get("source") != row["source"] for r in after["items"]),
            "Retired source resurfaced",
        )
    return {
        "queries": len(seen),
        "batches": len(latencies),
        "identical_retries": len(latencies),
        "capacity": slots,
        "suggestions": stats["decisions"]["review"],
        "link_hits": matched,
        "stale_reviews_rejected": 1,
    }, latencies


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    model = TextModel(args.device)
    counts = {}
    elapsed = []
    with TemporaryDirectory() as temp:
        for domain in HOLDOUT:
            counts[domain], times = run(domain, model, Path(temp) / f"{domain}.sqlite")
            print(domain, counts[domain], flush=True)
            elapsed.extend(times)
    total = {k: sum(r[k] for r in counts.values()) for k in next(iter(counts.values()))}
    report = {
        "total": total,
        "by_community": counts,
        "max_batch": BATCH,
        "device": args.device,
        "first_post_ms": {
            "p50": round(float(np.median(elapsed)), 1),
            "p95": round(float(np.percentile(elapsed, 95)), 1),
        },
    }
    write(OUTPUT / "runtime.json", report)
    print(total, report["first_post_ms"])


if __name__ == "__main__":
    main()
