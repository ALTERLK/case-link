"""The model sees titles only. The evaluator joins independent qrels by ID."""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass

import pyarrow.parquet as pq

from .config import DATA, ALL


@dataclass(frozen=True)
class Titles:
    ids: list[str]
    texts: list[str]


def load(domain: str, part: str) -> Titles:
    if domain not in ALL or part not in ("corpus", "queries"):
        raise ValueError("Unknown source")
    # BEIR calls a query's title 'text'. Do not read post bodies, duplicate banners or tags.
    field = "title" if part == "corpus" else "text"
    cols = pq.read_table(
        DATA / domain / f"{part}.parquet", columns=["_id", field]
    ).to_pydict()
    ids, texts = cols["_id"], cols[field]
    if len(ids) != len(set(ids)) or not all(
        isinstance(t, str) and t.strip() for t in texts
    ):
        raise ValueError("Duplicate IDs or missing titles")
    return Titles(ids, texts)


def truth(domain: str, corpus: Titles, queries: Titles) -> list[set[int]]:
    if domain not in ALL:
        raise ValueError("Unknown source")
    positions = {v: i for i, v in enumerate(corpus.ids)}
    if set(queries.ids).intersection(positions):
        raise ValueError("Query ID also present in the index")
    links = defaultdict(set)
    with (DATA / domain / "links.tsv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if int(row["score"]) > 0:
                links[row["query-id"]].add(positions[row["corpus-id"]])
    if set(links) != set(queries.ids):
        raise ValueError("Missing or unrecognised query labels")
    return [links[key] for key in queries.ids]
