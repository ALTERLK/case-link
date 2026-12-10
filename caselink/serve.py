"""Start the single-user workbench. Bind to loopback unless using a container."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

import numpy as np
import uvicorn

from .api import app_for
from .config import ALL, WORK
from .corpus import Titles, load
from .encode import TextModel, cache_path, read_vectors, save_vectors
from .github_source import REPOS
from .service import DEFAULT_FLOOR, Matcher, Queue


def archive(path: Path, sdk: bool = False) -> Titles:
    rows = json.loads(path.read_text(encoding="utf-8"))
    key, title = ("number", "subject") if sdk else ("id", "title")
    ids = [str(r[key]) for r in rows]
    texts = [r[title] for r in rows]
    if (
        len(set(ids)) != len(ids)
        or len(ids) < 2
        or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", i) for i in ids)
        or not all(isinstance(t, str) and t.strip() and len(t) <= 512 for t in texts)
    ):
        raise ValueError(
            "Expected unique short identifiers and nonempty titles up to 512 characters"
        )
    return Titles(ids, texts)


def create_queue(
    name: str, rows: Titles, model, path: Path, floor: float = DEFAULT_FLOOR
):
    if name in ALL:
        path_for_vectors = cache_path(name, "corpus", rows)
        if not path_for_vectors.is_file():
            print("Indexing public archive for the first time...", flush=True)
            save_vectors(path_for_vectors, model(rows.texts))
        vectors = read_vectors(name, "corpus", rows)
    else:
        vectors = model(rows.texts).astype(np.float16).astype(np.float32)
    return Queue(name, Matcher(rows, vectors, model, floor), path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    collection = parser.add_mutually_exclusive_group(required=True)
    collection.add_argument("--community", choices=ALL)
    collection.add_argument("--repo", choices=REPOS)
    collection.add_argument("--archive", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--container",
        action="store_true",
        help="Listen on all container interfaces. Publish only to host 127.0.0.1.",
    )
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--floor", type=float, default=DEFAULT_FLOOR)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    if args.community:
        name = args.community
        rows = load(name, "corpus")
    elif args.repo:
        name = args.repo
        rows = archive(WORK / "public" / (name + ".json"), sdk=True)
    else:
        name = "local"
        rows = archive(args.archive)
    db = args.database or WORK / "state" / f"{name}.sqlite"
    queue = create_queue(name, rows, TextModel(args.device), db, args.floor)
    uvicorn.run(
        app_for(queue, load(name, "queries").texts[:48] if args.community else None),
        host="0.0.0.0" if args.container else "127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
