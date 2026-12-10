"""Small, inspectable rerankers. The same features power replay and shadow reviews."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .retrieve import POOL, best, fuse, shortlist

FEATURES = (
    "cosine",
    "bm25_log",
    "reciprocal_dense",
    "reciprocal_lexical",
    "title_overlap",
    "query_covered",
    "candidate_covered",
    "length_ratio",
    "version_conflict",
    "code_overlap",
    "cross_logit",
)
POLICY_PATH = Path(__file__).with_name("policy.json")
TOKEN = re.compile(r"(?u)[\w]+(?:[./\-][\w]+)*")


def cues(text):
    terms = set(TOKEN.findall(text.casefold()))
    versions = {t for t in terms if re.fullmatch(r"v?\d+(?:\.\d+)+", t)}
    code = {
        t for t in terms if "_" in t or "/" in t or t.endswith(("error", "exception"))
    }
    return terms, versions, code


def ratio(a, b):
    return len(a & b) / max(1, len(a | b))


def features(title: str, archive: list[str], dense: np.ndarray, lexical: np.ndarray):
    """Bound the union, preserve each channel's top three and fit no vocabulary here."""
    if len(archive) != len(dense) or dense.shape != lexical.shape or dense.ndim != 1:
        raise ValueError("Misaligned archive")
    if not np.isfinite(dense).all() or not np.isfinite(lexical).all():
        raise ValueError("Non-finite features")
    ordered = best(dense, POOL)
    sparse = best(lexical, POOL)
    sparse = sparse[lexical[sparse] > 0]
    pool = shortlist(ordered, sparse, fuse(ordered, sparse))
    dr, lr = (
        {idx: 1.0 / (i + 1) for i, idx in enumerate(r)} for r in (ordered, sparse)
    )
    q, qv, qc = cues(title)
    data = []
    for idx in pool:
        t, tv, tc = cues(archive[idx])
        data.append(
            [
                dense[idx],
                np.log1p(lexical[idx]),
                dr.get(idx, 0),
                lr.get(idx, 0),
                ratio(q, t),
                len(q & t) / max(1, len(q)),
                len(q & t) / max(1, len(t)),
                min(len(q), len(t)) / max(1, len(q), len(t)),
                int(bool(tv and qv and not tv & qv)),
                ratio(qc, tc),
            ]
        )
    return np.asarray(pool, dtype=np.int64), np.asarray(data, dtype=np.float64).reshape(
        -1, len(FEATURES) - 1
    )


@dataclass(frozen=True)
class Linear:
    weights: tuple[float, ...]
    intercept: float

    @classmethod
    def fit(cls, x, y):
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler

        standard = StandardScaler().fit(x)
        model = LogisticRegression(C=0.25, max_iter=500, solver="lbfgs").fit(
            standard.transform(x), y
        )
        weights = model.coef_[0] / standard.scale_
        return cls(
            tuple(map(float, weights)),
            float(model.intercept_[0] - weights @ standard.mean_),
        )

    def __call__(self, x):
        if x.shape[-1] != len(self.weights) or not np.isfinite(x).all():
            raise ValueError("Invalid inputs to scorer")
        return x @ np.array(self.weights) + self.intercept

    def dump(self):
        return {"intercept": self.intercept, "weights": list(self.weights)}


@dataclass(frozen=True)
class Policy:
    pair: Linear
    queue: Linear

    def scores(self, x):
        logits = self.pair(x)
        if logits.shape[-1] < 2:
            raise ValueError("Need a competing reference")
        top = np.sort(logits, axis=-1)[..., ::-1]
        inputs = np.stack(
            [
                top[..., 0],
                top[..., 0] - top[..., 1],
                top[..., 0] - top[..., 1:8].mean(axis=-1),
            ],
            axis=-1,
        )
        return logits, inputs

    def rank(self, x):
        logits, inputs = self.scores(x)
        return logits, self.queue(inputs)

    def dump(self):
        return {
            "features": list(FEATURES[: len(self.pair.weights)]),
            "pair": self.pair.dump(),
            "queue": self.queue.dump(),
        }

    @classmethod
    def load(cls, kind="hybrid", path=POLICY_PATH):
        obj = json.loads(path.read_text(encoding="utf-8"))[kind]
        if obj["features"] != list(FEATURES[: len(FEATURES) - int(kind == "hybrid")]):
            raise ValueError("Unexpected feature order")
        return cls(Linear(**obj["pair"]), Linear(**obj["queue"]))
