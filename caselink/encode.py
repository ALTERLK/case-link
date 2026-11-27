"""Local inference. Model files are loaded from the pinned download only."""

from __future__ import annotations

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import os
from tempfile import NamedTemporaryFile

import numpy as np

from .config import MODEL, SCORER, SPLITS, WORK
from .corpus import Titles, load
from .fetch import ENC_REV

MAX_LENGTH = 64


def fingerprint(rows: Titles) -> str:
    h = sha256(f"{ENC_REV}-{MAX_LENGTH}-cls-v1".encode())
    for ident, title in zip(rows.ids, rows.texts, strict=True):
        h.update(ident.encode() + b"\0" + title.encode() + b"\n")
    return h.hexdigest()[:24]


def cache_path(domain: str, part: str, rows: Titles) -> Path:
    return WORK / "vectors" / f"{domain}-{part}-{fingerprint(rows)}.npy"


def read_vectors(domain: str, part: str, rows: Titles) -> np.ndarray:
    values = np.load(cache_path(domain, part, rows), allow_pickle=False)
    if values.shape != (len(rows.ids), 384) or not np.isfinite(values).all():
        raise ValueError("Invalid embedding cache")
    return values.astype(np.float32)


def save_vectors(path: Path, encoded: np.ndarray):
    """Publish a complete public benchmark cache, even across parallel starts."""
    values = np.asarray(encoded, dtype=np.float16)
    if values.ndim != 2 or values.shape[1] != 384 or not np.isfinite(values).all():
        raise ValueError("Invalid embeddings")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as f:
        temp = Path(f.name)
    try:
        with temp.open("wb") as f:
            np.save(f, values, allow_pickle=False)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class TextModel:
    def __init__(self, device: str = "cpu", pair: bool = False):
        import torch
        from transformers import (
            AutoModel,
            AutoModelForSequenceClassification,
            AutoTokenizer,
        )

        self.torch = torch
        self.pair = pair
        directory = SCORER if pair else MODEL
        factory = AutoModelForSequenceClassification if pair else AutoModel
        self.tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        self.model = factory.from_pretrained(
            directory, local_files_only=True, use_safetensors=True
        )
        self.device = device
        if device == "cuda":
            self.model.half()
        self.model.to(device).eval()

    def __call__(self, items: list, batch_size: int = 128) -> np.ndarray:
        if not items or batch_size < 1:
            raise ValueError("A non-empty batch and positive size are required")
        if self.pair:
            order = sorted(range(len(items)), key=lambda i: sum(map(len, items[i])))
        else:
            order = sorted(range(len(items)), key=lambda i: len(items[i]))
        out = np.empty(
            (len(items),) if self.pair else (len(items), 384), dtype=np.float32
        )
        with self.torch.inference_mode():
            for start in range(0, len(order), batch_size):
                at = order[start : start + batch_size]
                batch = [items[i] for i in at]
                inputs = self.tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=MAX_LENGTH * (2 if self.pair else 1),
                    return_tensors="pt",
                ).to(self.device)
                result = self.model(**inputs)
                if self.pair:
                    data = result.logits.float().flatten()
                else:
                    cls = result.last_hidden_state[:, 0].float()
                    data = self.torch.nn.functional.normalize(cls, dim=1)
                out[at] = data.cpu().numpy()
        if not np.isfinite(out).all():
            raise ValueError("Non-finite model output")
        return out


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, default="all")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--batch", type=int, default=128)
    args = parser.parse_args()
    model = TextModel(args.device)
    for domain in SPLITS[args.split]:
        for part in ("corpus", "queries"):
            rows = load(domain, part)
            path = cache_path(domain, part, rows)
            if path.is_file():
                read_vectors(domain, part, rows)
                continue
            start = perf_counter()
            encoded = model(rows.texts, args.batch)
            save_vectors(path, encoded)
            print(
                domain,
                part,
                len(rows.texts),
                f"{perf_counter() - start:.2f}s",
                flush=True,
            )


if __name__ == "__main__":
    main()
