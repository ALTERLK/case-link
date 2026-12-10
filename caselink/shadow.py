"""One read-only support queue, two frozen policies, no write to the issue tracker."""

from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import tempfile
from time import perf_counter

import numpy as np

from .config import WORK
from .context import FIELDS, clean, compare_text
from .encode import TextModel
from .intake import load_snapshot
from .metrics import write
from .ranker import Linear, Policy, features
from .retrieve import best, select

HERE = WORK / "live"
METHODS = ("lexical", "cosine", "gap", "neighbours", "hybrid", "context")
TOKEN = re.compile(r"(?u)\b\w+\b")


def digest(data):
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def validate(rows):
    if len(rows) < 3 or len({r["number"] for r in rows}) != len(rows):
        raise ValueError("At least three distinct issues required")
    stamps = [r["created"] for r in rows]
    if stamps != sorted(stamps):
        raise ValueError("Unordered issue history")
    return stamps


class PrefixBM25:
    """Append-only BM25. Future titles cannot affect vocabulary counts, IDF or average length."""

    def __init__(self):
        self.postings = {}
        self.lengths = []
        self.total = 0

    def add(self, text):
        terms = Counter(TOKEN.findall(text.lower()))
        n = len(self.lengths)
        self.total += sum(terms.values())
        self.lengths.append(sum(terms.values()))
        for key, count in terms.items():
            self.postings.setdefault(key, []).append((n, count))

    def score(self, text):
        n = len(self.lengths)
        values = np.zeros(n, dtype=np.float64)
        if not self.total:
            return values
        for word in sorted(set(TOKEN.findall(text.lower()))):
            docs = self.postings.get(word, ())
            idf = math.log1p((n - len(docs) + 0.5) / (len(docs) + 0.5))
            for idx, tf in docs:
                values[idx] += (
                    2.2
                    * tf
                    * idf
                    / (tf + 1.2 * (0.25 + 0.75 * self.lengths[idx] * n / self.total))
                )
        return values


def context_model():
    obj = json.loads(
        Path(__file__).with_name("context_policy.json").read_text(encoding="utf-8")
    )
    if obj["features"] != list(FIELDS[:-1]):
        raise ValueError("Context model does not match features")
    return Linear(**obj["model"])


def match(rows, encoder, *, bodies=False):
    """Return top candidate and queue priority for every policy, before applying budgets."""
    stamps = validate(rows)
    titles = [r["subject"] for r in rows]
    descriptions = [clean(r.get("body", "")) if bodies else "" for r in rows]
    vec = encoder(titles).astype(np.float16).astype(np.float32)
    bodyvec = (
        encoder([b or t for b, t in zip(descriptions, titles, strict=True)])
        if bodies
        else None
    )
    hybrid = Policy.load()
    context = context_model() if bodies else None
    index = PrefixBM25()
    result = []
    for i, title in enumerate(titles):
        end = bisect_left(stamps, stamps[i], 0, i)
        if end < 2:
            result.append({})
            continue
        while len(index.lengths) < end:
            index.add(titles[len(index.lengths)])
        sparse = index.score(title)
        cosine = vec[:end] @ vec[i]
        ids, x = features(title, titles[:end], cosine, sparse)
        rank, signal = hybrid.rank(x)
        nearest = best(cosine, 8)
        j = int(nearest[0])
        methods = {
            "cosine": (j, float(cosine[j])),
            "gap": (j, float(cosine[j] - cosine[nearest[1]])),
            "hybrid": (int(ids[rank.argmax()]), float(signal)),
        }
        if len(nearest) == 8:
            methods["neighbours"] = (j, float(cosine[j] - cosine[nearest[1:]].mean()))
        if sparse.max() > 0:
            methods["lexical"] = (int(sparse.argmax()), float(sparse.max()))
        if bodies and descriptions[i]:
            valid = [k for k in ids if descriptions[k]]
            # Avoid rewarding a lack of description by comparing different pools.
            if len(valid) == len(ids):
                z = np.asarray(
                    [
                        compare_text(
                            (title, descriptions[i]),
                            (titles[k], descriptions[k]),
                            (vec[i], bodyvec[i]),
                            (vec[k], bodyvec[k]),
                        )
                        for k in ids
                    ]
                )
                scores = context(z)
                methods["context"] = (int(ids[scores.argmax()]), float(scores.max()))
        result.append(methods)
    return result


def allocate(matches, method, slots):
    scores = np.asarray([r.get(method, (None, -np.inf))[1] for r in matches])
    return {int(i): matches[i][method][0] for i in select(scores, slots)}


def printable(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:512]


def build(repository, rows, matches, baseline, challenge, slots, controls, seed=813):
    stamps = validate(rows)
    if slots <= 0 or controls < 0 or len(matches) != len(rows) or baseline == challenge:
        raise ValueError("Invalid review plan")
    queues = {m: allocate(matches, m, slots) for m in [baseline, challenge]}
    if min(map(len, queues.values())) < slots:
        raise ValueError(
            "Insufficient eligible references. Reduce slots or change policy."
        )
    selected = set().union(*queues.values())
    skipped = sorted(
        i for i, row in enumerate(matches) if i not in selected and challenge in row
    )
    rng = np.random.default_rng(seed)
    checked = set(
        map(int, rng.choice(skipped, size=min(len(skipped), controls), replace=False))
    )

    def issue(i):
        text = printable(rows[i]["subject"])
        if not text:
            raise ValueError("Unprintable title")
        return {"key": f"{repository}#{rows[i]['number']}", "title": text}

    cases = []
    for i in sorted(selected | checked):
        pool = {}
        for m, q in queues.items():
            if i in q:
                pool.setdefault(q[i], []).append(m)
        if i in checked:
            pool[matches[i][challenge][0]] = []
        if any(t < 0 or t >= i or stamps[t] >= stamps[i] for t in pool):
            raise ValueError("Reference is not strictly earlier")
        cases.append(
            {
                **issue(i),
                "cluster": repository + "/" + stamps[i][:10],
                "pool": [
                    {**issue(t), "methods": names} for t, names in sorted(pool.items())
                ],
            }
        )
    info = {
        "issues": len(rows),
        "policies": [baseline, challenge],
        "slots_each": slots,
        "shared_queries": 2 * slots - len(selected),
        "shared_pairs": sum(len(p["methods"]) == 2 for c in cases for p in c["pool"]),
        "controls": len(checked),
        "eligible_skipped": len(skipped),
        "control_seed": seed,
        "distinct_pairs": sum(len(c["pool"]) for c in cases),
        "query_days": len({c["cluster"] for c in cases}),
        "eligible_by_method": dict(Counter(m for r in matches for m in r)),
        "status": "awaiting_review",
    }
    return cases, info


def scope_revision(rows, until, bodies):
    # New work arriving after the study window must not invalidate the ballots.
    # A removal, late addition or changed model input inside it must do so.
    scoped = [
        (r["number"], r["created"], r["subject"], r.get("body", "") if bodies else "")
        for r in rows
        if r["created"] <= until
    ]
    return digest(scoped)


def verify(folder, loader=load_snapshot):
    meta = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    current = loader(*meta["repository"].split("/"))
    payload = (folder / "candidates.jsonl").read_bytes()
    if (
        scope_revision(current, meta["through"], meta.get("uses_body", False))
        != meta["revision"]
        or sha256(payload).hexdigest() != meta["content"]
    ):
        raise ValueError(
            "Snapshot or plan changed. Hold this study and prepare new ballots."
        )
    return meta


def publish(folder, repository, rows, cases, stats, loader=load_snapshot):
    """Publish an immutable directory after checking the current local checkpoint."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=folder.parent, prefix=".shadow-"))
    try:
        payload = "".join(
            json.dumps(case, ensure_ascii=False) + "\n" for case in cases
        ).encode()
        (tmp / "candidates.jsonl").write_bytes(payload)
        write(
            tmp / "plan.json",
            {
                "repository": repository,
                "through": rows[-1]["created"],
                "revision": scope_revision(
                    rows, rows[-1]["created"], stats.get("uses_body", False)
                ),
                "content": sha256(payload).hexdigest(),
                **stats,
            },
        )
        verify(tmp, loader)
        if folder.exists():
            raise FileExistsError("Use a new study path")
        tmp.rename(folder)
    finally:
        if tmp.exists():
            for filename in ["plan.json", "candidates.jsonl"]:
                (tmp / filename).unlink(missing_ok=True)
            tmp.rmdir()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repository", nargs="?")
    p.add_argument("--check", action="store_true")
    p.add_argument("--out", type=Path, default=HERE)
    p.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    p.add_argument("--baseline", choices=METHODS, default="lexical")
    p.add_argument("--challenge", choices=METHODS, default="hybrid")
    p.add_argument("--slots", type=int)
    p.add_argument("--controls", type=int, default=8)
    args = p.parse_args()
    try:
        if args.check:
            verify(args.out)
            print(
                "Local snapshot and frozen pool match. Check remote availability before use."
            )
            return
        if not args.repository or args.out.exists():
            raise ValueError("Supply owner/repo and an unused output path")
        repo = args.repository.lower()
        rows = load_snapshot(*repo.split("/"))
        validate(rows)
        encoder = TextModel(args.device)
        start = perf_counter()
        bodies = "context" in [args.challenge, args.baseline]
        matches = match(rows, encoder, bodies=bodies)
        slots = len(rows) // 20 if args.slots is None else args.slots
        cases, stats = build(
            repo, rows, matches, args.baseline, args.challenge, slots, args.controls
        )
        stats.update(
            device=args.device,
            uses_body=bodies,
            ranking_seconds=round(perf_counter() - start, 3),
        )
        publish(args.out, repo, rows, cases, stats)
        print(json.dumps(stats, indent=2))
    except (OSError, ValueError, TypeError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
