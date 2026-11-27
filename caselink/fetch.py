"""Fetch pinned public inputs only. Never load repository code or pickle files."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import time
import urllib.request

from .config import ALL, DATA, MODEL, SCORER

DATA_REV = "e84b7220ce5a4e6c49aeb568983b0ec5a7584c2c"
QRELS_REV = "13595a9f221256a9a21e91c8b0fed3563382b6a7"
ENC_REV = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
CE_REV = "f62e7a4b20b97195c2868e53ec59126df5eac743"
MODEL_FILES = (
    "config.json",
    "model.safetensors",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
)
MANIFEST = Path(__file__).with_name("checksums.json")


def sources(kind: str):
    if kind in {"all", "data", "demo"}:
        base = "https://huggingface.co/datasets/BeIR"
        for domain in ("wordpress",) if kind == "demo" else ALL:
            for part in ("queries", "corpus"):
                path = f"{domain}/{part}/{part}-00000-of-00001.parquet"
                yield (
                    f"{base}/cqadupstack/resolve/{DATA_REV}/{path}",
                    DATA / domain / f"{part}.parquet",
                )
            yield (
                f"{base}/cqadupstack-qrels/resolve/{QRELS_REV}/{domain}/test.tsv",
                DATA / domain / "links.tsv",
            )
    if kind in {"all", "models", "demo", "encoder"}:
        for model, rev, folder in [
            ("BAAI/bge-small-en-v1.5", ENC_REV, MODEL),
            ("cross-encoder/quora-distilroberta-base", CE_REV, SCORER),
        ]:
            if folder == SCORER and kind in {"demo", "encoder"}:
                continue
            files = (
                MODEL_FILES
                if folder == MODEL
                else (*MODEL_FILES[:-1], "vocab.json", "merges.txt")
            )
            for name in files:
                yield (
                    f"https://huggingface.co/{model}/resolve/{rev}/{name}",
                    folder / name,
                )


def digest(path: Path) -> str:
    h = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def download(pair, checksums):
    url, path = pair
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = checksums[url]
    if path.is_file() and digest(path) == expected:
        return
    tmp = path.with_name(path.name + ".part")
    for attempt in range(4):
        try:
            with (
                urllib.request.urlopen(url + "?download=true", timeout=90) as response,
                tmp.open("wb") as out,
            ):
                shutil.copyfileobj(response, out)
            if digest(tmp) != expected:
                raise ValueError(f"Content check failed for {path.name}")
            os.replace(tmp, path)
            print(f"Verified {path.parent.name}/{path.name}", flush=True)
            return
        except (OSError, ValueError):
            tmp.unlink(missing_ok=True)
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "kind",
        nargs="?",
        default="all",
        choices=["all", "models", "data", "demo", "encoder"],
    )
    args = parser.parse_args()
    checksums = json.loads(MANIFEST.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda item: download(item, checksums), sources(args.kind)))


if __name__ == "__main__":
    main()
