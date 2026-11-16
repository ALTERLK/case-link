"""Search one collection at a time. Labels are never an input to ranking."""

from __future__ import annotations

import numpy as np
from sklearn.feature_extraction.text import CountVectorizer

DEPTH = 10
POOL = 60
RRF_K = 20


class KeywordIndex:
    """Okapi BM25 with positive IDF, one contribution per unique query term."""

    def __init__(self, texts: list[str], k1: float = 1.2, b: float = 0.75):
        self.cv = CountVectorizer(token_pattern=r"(?u)\b\w+\b", dtype=np.float32)
        counts = self.cv.fit_transform(texts)
        lengths = np.asarray(counts.sum(axis=1)).ravel()
        denom = k1 * (1 - b + b * lengths / max(lengths.mean(), 1e-8))
        df = np.bincount(counts.indices, minlength=counts.shape[1])
        idf = np.log1p((len(texts) - df + 0.5) / (df + 0.5)).astype(np.float32)
        freq = counts.data
        counts.data = (
            freq
            * (k1 + 1)
            * idf[counts.indices]
            / (freq + np.repeat(denom, np.diff(counts.indptr)))
        ).astype(np.float32)
        self.weights = counts.T.tocsr()

    def scores(self, items: list[str]) -> np.ndarray:
        matrix = self.cv.transform(items)
        matrix.data.fill(1.0)
        return (matrix @ self.weights).toarray()


def best(scores: np.ndarray, limit: int) -> np.ndarray:
    """Descending score, then original row for ties. Masked rows never win."""
    if limit <= 0 or scores.size == 0:
        return np.empty(0, dtype=np.int64)
    k = min(limit, scores.size)
    cutoff = np.partition(scores, -k)[-k]
    more = np.flatnonzero(scores > cutoff)
    ties = np.flatnonzero(scores == cutoff)[: limit - len(more)]
    selected = np.concatenate((more, ties))
    selected = selected[np.isfinite(scores[selected])]
    return selected[np.lexsort((selected, -scores[selected]))]


def fuse(dense: np.ndarray, keyword: np.ndarray) -> list[int]:
    """RRF over two ranked ID lists, skip missing lexical hits."""
    combined = {}
    for ranks in (dense, keyword):
        for rank, idx in enumerate(ranks[:POOL], 1):
            key = int(idx)
            combined[key] = combined.get(key, 0.0) + 1 / (RRF_K + rank)
    return sorted(combined, key=lambda idx: (-combined[idx], idx))


def shortlist(dense: np.ndarray, keyword: np.ndarray, ordered: list[int]) -> list[int]:
    # Preserve three candidates from each channel before adding consensus hits.
    return list(dict.fromkeys([*dense[:3], *keyword[:3], *ordered]))[:DEPTH]


def priority(scores: np.ndarray, ids: np.ndarray) -> float:
    """Top-two cosine margin. A missing competitor is not evidence of a good match."""
    if len(ids) < 2:
        return float("-inf")
    return float(scores[ids[0]] - scores[ids[1]])


def select(
    priority_scores: np.ndarray, capacity: int, floor: float = -np.inf
) -> np.ndarray:
    if capacity < 0 or np.isnan(floor):
        raise ValueError("Invalid review policy")
    available = np.where(
        np.isfinite(priority_scores) & (priority_scores >= floor),
        priority_scores,
        -np.inf,
    )
    return best(available, capacity)
