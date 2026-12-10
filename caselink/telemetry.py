"""Bounded process-local telemetry. Never retain a request, raw path or payload."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import closing
from itertools import accumulate
import sqlite3
from threading import Lock
from time import time

from .encode import fingerprint
from .service import POLICY, Queue

# Cumulative on exposition. The last bucket covers all slower requests.
BOUNDS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)
LATENCY = "caselink_http_request_duration_seconds"
REQUESTS = "caselink_http_requests_total"


class Readiness:
    """Probe the installed index and backing store without invoking inference."""

    def __init__(self, queue: Queue):
        self.path = queue.path
        self.size = len(queue.matcher.archive.ids)
        signature = fingerprint(queue.matcher.archive)
        self.expected = f"{queue.name}/{signature}/{POLICY}/{queue.matcher.floor}"

    def ready(self) -> bool:
        try:
            # Missing storage must not create an empty replacement at probe time.
            uri = self.path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as db:
                record = db.execute(
                    "SELECT signature, (SELECT count(*) FROM retired) "
                    "FROM snapshot WHERE id=1"
                ).fetchone()
                return (
                    record is not None
                    and record[0] == self.expected
                    and self.size - record[1] >= 2
                )
        except (OSError, sqlite3.Error):
            return False


class Telemetry:
    def __init__(self, templates: set[str]):
        self.routes = frozenset(templates)
        self.started = time()
        self.lock = Lock()
        self.counts = Counter()
        self.buckets = defaultdict(lambda: [0] * (len(BOUNDS) + 1))
        self.sums = Counter()

    def observe(self, method: str, template: str | None, status: int, elapsed: float):
        route = template if template in self.routes else "unmatched"
        if route == "/metrics":
            return
        key = (method if method in {"GET", "POST"} else "OTHER", route)
        code = str(status) if 100 <= status < 600 else "other"
        with self.lock:
            self.counts[(*key, code)] += 1
            self.buckets[key][bisect_left(BOUNDS, elapsed)] += 1
            self.sums[key] += elapsed

    def render(self) -> str:
        # Copy a single consistent snapshot. Format outside the critical section.
        with self.lock:
            counts = sorted(self.counts.items())
            times = [
                (k, v.copy(), self.sums[k]) for k, v in sorted(self.buckets.items())
            ]
        lines = [
            "# HELP caselink_start_time_seconds Unix time at app initialisation.",
            "# TYPE caselink_start_time_seconds gauge",
            f"caselink_start_time_seconds {self.started:.6f}",
            f"# HELP {REQUESTS} HTTP responses by method, route template and status.",
            f"# TYPE {REQUESTS} counter",
        ]
        for (method, route, code), n in counts:
            lines.append(
                f'{REQUESTS}{{method="{method}",route="{route}",status="{code}"}} {n}'
            )
        lines.extend(
            [
                f"# HELP {LATENCY} Time through response headers in seconds.",
                f"# TYPE {LATENCY} histogram",
            ]
        )
        for (method, route), bins, total in times:
            labels = f'method="{method}",route="{route}"'
            for le, n in zip((*BOUNDS, "+Inf"), accumulate(bins), strict=True):
                lines.append(f'{LATENCY}_bucket{{{labels},le="{le}"}} {n}')
            lines.append(f"{LATENCY}_count{{{labels}}} {sum(bins)}")
            lines.append(f"{LATENCY}_sum{{{labels}}} {total:.9f}")
        return "\n".join(lines) + "\n"
