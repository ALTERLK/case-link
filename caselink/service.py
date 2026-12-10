"""One queue per index snapshot. Only a reviewer can confirm a suggestion."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Lock
from weakref import WeakValueDictionary

import numpy as np

from .corpus import Titles
from .encode import fingerprint
from .retrieve import best, priority, select

DEFAULT_FLOOR = 0.080221
POLICY = "bge-gap-v1"


class Conflict(Exception):
    """Repeated key with a different payload, or an obsolete review."""


class Missing(Exception):
    """No item in the current collection."""


class Unavailable(Exception):
    """No queue was committed. The caller can safely retry."""


@dataclass(frozen=True)
class Ticket:
    key: str
    title: str


@dataclass(frozen=True)
class Candidate:
    source: str | None
    gap: float
    status: str


class Matcher:
    def __init__(
        self,
        archive: Titles,
        vectors: np.ndarray,
        encode: Callable,
        floor: float = DEFAULT_FLOOR,
    ):
        if (
            len(archive.ids) != len(set(archive.ids))
            or len(vectors) != len(archive.ids)
            or len(archive.ids) < 2
            or len(archive.texts) != len(vectors)
            or not np.isfinite(vectors).all()
            or not 0 <= floor <= 2
        ):
            raise ValueError("Invalid archive or review floor")
        self.archive = archive
        self.vectors = vectors
        self.encode = encode
        self.by_id = dict(zip(archive.ids, range(len(vectors)), strict=True))
        self.floor = floor
        self._model_lock = Lock()

    def query(self, tickets: list[Ticket]) -> np.ndarray:
        try:
            with self._model_lock:
                v = self.encode([t.title for t in tickets])
            rounded = v.astype(np.float16).astype(np.float32)
            if (
                rounded.shape != (len(tickets), self.vectors.shape[1])
                or not np.isfinite(rounded).all()
            ):
                raise ValueError("Unexpected representation")
            return rounded
        except (ValueError, RuntimeError, OSError) as err:
            raise Unavailable from err

    def propose(
        self, queries: np.ndarray, capacity: int, excluded: set[str]
    ) -> list[Candidate]:
        masked = [self.by_id[k] for k in excluded]
        winners, gaps = [], []
        # Keep ranking buffers bounded for long batches.
        for offset in range(0, len(queries), 32):
            matrix = queries[offset : offset + 32] @ self.vectors.T
            matrix[:, masked] = -np.inf
            for scores in matrix:
                top = best(scores, 2)
                gap = priority(scores, top)
                winners.append(self.archive.ids[top[0]] if len(top) >= 2 else None)
                gaps.append(gap)
        chosen = set(select(np.asarray(gaps), capacity, self.floor))
        proposed = []
        for row, (source, gap) in enumerate(zip(winners, gaps, strict=True)):
            if row in chosen:
                proposed.append(Candidate(source, gap, "review"))
            elif source is None:
                proposed.append(Candidate(None, 0.0, "insufficient_history"))
            elif gap < self.floor:
                proposed.append(Candidate(None, gap, "ambiguous"))
            else:
                proposed.append(Candidate(None, gap, "over_capacity"))
        return proposed


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY CHECK(id=1), signature TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batches(
    batch TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, capacity INTEGER NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS items(
    batch TEXT REFERENCES batches ON DELETE CASCADE,
    ticket TEXT NOT NULL, source TEXT, gap REAL NOT NULL, status TEXT NOT NULL,
    PRIMARY KEY(batch,ticket)
);
CREATE TABLE IF NOT EXISTS feedback(
    batch TEXT NOT NULL, ticket TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome in ('accept','reject')),
    reviewed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(batch,ticket),
    FOREIGN KEY(batch,ticket) REFERENCES items(batch,ticket) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS retired(source TEXT PRIMARY KEY, removed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS by_source ON items(source);
"""


class Queue:
    def __init__(self, name: str, matcher: Matcher, path: Path):
        self.name = name
        self.matcher = matcher
        self.path = path
        # Lifetime follows active callers only. Unrelated keys never wait on
        # another batch's model run at this boundary. SQLite remains authoritative.
        self._inflight = WeakValueDictionary()
        self._guard = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        signature = f"{name}/{fingerprint(matcher.archive)}/{POLICY}/{matcher.floor}"
        with self.connection() as db:
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO snapshot VALUES (1,?)", (signature,))
            if (
                db.execute("SELECT signature FROM snapshot WHERE id=1").fetchone()[0]
                != signature
            ):
                raise ValueError("Use a new database for a different archive or policy")

    @contextmanager
    def connection(self, *, write=False) -> Iterator[sqlite3.Connection]:
        try:
            db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        except sqlite3.OperationalError as err:
            raise Unavailable from err
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except sqlite3.OperationalError as err:
            db.rollback()
            raise Unavailable from err
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _read(self, db, batch, digest=None):
        info = db.execute(
            "SELECT fingerprint, capacity FROM batches WHERE batch=?", (batch,)
        ).fetchone()
        if not info:
            return None
        if digest is not None and info["fingerprint"] != digest:
            raise Conflict
        rows = db.execute(
            """SELECT i.ticket,i.status,i.source,i.gap,f.outcome
               FROM items i LEFT JOIN feedback f USING(batch,ticket)
               WHERE batch=? ORDER BY i.gap DESC,i.ticket""",
            (batch,),
        ).fetchall()
        result = []
        for row in rows:
            item = {"ticket": row["ticket"], "status": row["status"]}
            if row["source"] is not None:
                idx = self.matcher.by_id[row["source"]]
                item.update(
                    source=row["source"],
                    reference=self.matcher.archive.texts[idx],
                    gap=round(row["gap"], 6),
                    outcome=row["outcome"],
                )
            result.append(item)
        return {
            "batch": batch,
            "collection": self.name,
            "capacity": info["capacity"],
            "policy": POLICY,
            "items": result,
        }

    def get(self, batch: str):
        with self.connection() as db:
            result = self._read(db, batch)
            if result is None:
                raise Missing
            return result

    def submit(self, batch: str, tickets: list[Ticket], capacity: int):
        # Followers re-read durable state instead of reusing an uncommitted
        # prediction. The leader may fail and the reference may be withdrawn.
        with self._guard:
            lock = self._inflight.get(batch)
            if lock is None:
                lock = Lock()
                self._inflight[batch] = lock
        with lock:
            return self._submit(batch, tickets, capacity)

    def _submit(self, batch: str, tickets: list[Ticket], capacity: int):
        if (
            not tickets
            or len({t.key for t in tickets}) != len(tickets)
            or not 0 <= capacity <= len(tickets)
        ):
            raise ValueError("Invalid batch")
        # Use the digest to recognise retries. Do not put the input titles in SQLite.
        payload = [capacity, [(t.key, t.title) for t in tickets]]
        digest = sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()
        with self.connection() as db:
            previous = self._read(db, batch, digest)
            if previous is not None:
                return previous
        vectors = self.matcher.query(tickets)
        # Do not hold the writer lock during inference. Check the key again after
        # acquiring it, then mask all retirements committed during inference.
        with self.connection(write=True) as db:
            previous = self._read(db, batch, digest)
            if previous is not None:
                return previous
            retired = {r[0] for r in db.execute("SELECT source FROM retired")}
            choices = self.matcher.propose(vectors, capacity, retired)
            db.execute(
                "INSERT INTO batches(batch,fingerprint,capacity) VALUES(?,?,?)",
                (batch, digest, capacity),
            )
            db.executemany(
                "INSERT INTO items(batch,ticket,source,gap,status) VALUES (?,?,?,?,?)",
                [
                    (batch, t.key, c.source, c.gap, c.status)
                    for t, c in zip(tickets, choices, strict=True)
                ],
            )
            return self._read(db, batch)

    def vote(self, batch: str, ticket: str, source: str, outcome: str):
        if outcome not in ("accept", "reject"):
            raise ValueError("Unknown outcome")
        with self.connection(write=True) as db:
            item = db.execute(
                """SELECT i.source,i.status,f.outcome FROM items i LEFT JOIN feedback f USING(batch,ticket)
                   WHERE i.batch=? AND i.ticket=?""",
                (batch, ticket),
            ).fetchone()
            if item is None:
                raise Missing
            if (
                item["status"] != "review"
                or source != item["source"]
                or item["outcome"] not in (None, outcome)
            ):
                raise Conflict
            if item["outcome"] is None:
                db.execute(
                    "INSERT INTO feedback(batch,ticket,outcome) VALUES(?,?,?)",
                    (batch, ticket, outcome),
                )
        return {"ticket": ticket, "outcome": outcome}

    def retire(self, source: str):
        if source not in self.matcher.by_id:
            raise Missing
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO retired(source) VALUES(?)", (source,))
            count = db.execute(
                "UPDATE items SET source=NULL,gap=0,status='retired' WHERE source=?",
                (source,),
            ).rowcount
        return {"invalidated": count}

    def metrics(self):
        with self.connection() as db:
            states = dict(
                db.execute(
                    "SELECT status,count(*) FROM items GROUP BY status"
                ).fetchall()
            )
            votes = dict(
                db.execute(
                    """SELECT outcome,count(*) FROM feedback JOIN items USING(batch,ticket)
                   WHERE status='review' GROUP BY outcome"""
                ).fetchall()
            )
            return {
                "collection": self.name,
                "policy": POLICY,
                "floor": self.matcher.floor,
                "batches": db.execute("SELECT count(*) FROM batches").fetchone()[0],
                "decisions": states,
                "active_feedback": votes,
                "retired_sources": db.execute(
                    "SELECT count(*) FROM retired"
                ).fetchone()[0],
            }
