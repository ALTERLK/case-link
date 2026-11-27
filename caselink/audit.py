"""Independently check the fixed-budget result with exhaustive stable sorting.

This path skips the reranker and uses neither the original scoring implementation
nor its per-query outputs. It still shares the pinned inputs and embedding cache.
"""

from collections import defaultdict
import csv
import json

import numpy as np
import pyarrow.parquet as pq

from .config import DATA, HOLDOUT, OUTPUT
from .corpus import Titles
from .encode import cache_path


def read(domain: str, part: str):
    text = "text" if part == "queries" else "title"
    table = pq.read_table(DATA / domain / f"{part}.parquet", columns=["_id", text])
    rows = Titles(table["_id"].to_pylist(), table[text].to_pylist())
    embeddings = np.load(cache_path(domain, part, rows), allow_pickle=False)
    return rows.ids, embeddings.astype(np.float32)


def compare(scores: np.ndarray, hits: np.ndarray):
    """Explain where the improvement came from. Exclude no query."""
    capacity = len(hits) // 20
    raw = set(np.argsort(-scores[:, 0], kind="stable")[:capacity])
    gap = set(np.argsort(scores[:, 1] - scores[:, 0], kind="stable")[:capacity])

    def count(rows):
        return int(hits[list(rows)].sum()) if rows else 0

    return dict(
        slots_5=capacity,
        raw_5=count(raw),
        gap_5=count(gap),
        shared_slots=len(raw & gap),
        shared_hits=count(raw & gap),
        replaced_slots=len(raw - gap),
        hits_out=count(raw - gap),
        hits_in=count(gap - raw),
    )


def audit(domain: str):
    corpus_ids, documents = read(domain, "corpus")
    query_ids, queries = read(domain, "queries")
    # Work in small blocks and fully sort each row, breaking ties by source order.
    first_two, selected = [], []
    for start in range(0, len(queries), 48):
        values = queries[start : start + 48] @ documents.T
        order = np.argsort(-values, axis=1, kind="stable")[:, :2]
        first_two.append(np.take_along_axis(values, order, axis=1))
        selected.extend(corpus_ids[idx] for idx in order[:, 0])

    labels = defaultdict(set)
    with (DATA / domain / "links.tsv").open(encoding="utf-8", newline="") as src:
        for row in csv.DictReader(src, delimiter="\t"):
            if int(row["score"]) > 0:
                labels[row["query-id"]].add(row["corpus-id"])
    if set(query_ids) != set(labels) or set(query_ids) & set(corpus_ids):
        raise ValueError("Unaligned titles and relevance judgements")
    hit = np.asarray([c in labels[q] for q, c in zip(query_ids, selected, strict=True)])
    result = compare(np.concatenate(first_two), hit)
    return result | {"queries": len(hit), "bge_hit1": int(hit.sum())}


def main():
    expected = json.loads((OUTPUT / "benchmark.json").read_text(encoding="utf-8"))
    result = {d: audit(d) for d in HOLDOUT}
    for d, observed in result.items():
        for key in ("queries", "slots_5", "bge_hit1", "raw_5", "gap_5"):
            if expected["by_community"][d][key] != observed[key]:
                raise ValueError(
                    f"Different result for {d} / {key}. Check weights, device and cached vectors."
                )
    total = {k: sum(r[k] for r in result.values()) for k in result[HOLDOUT[0]]}
    payload = json.dumps({"total": total, "by_community": result}, indent=2)
    (OUTPUT / "audit.json").write_text(payload + "\n", encoding="utf-8", newline="\n")
    print(payload)


if __name__ == "__main__":
    main()
