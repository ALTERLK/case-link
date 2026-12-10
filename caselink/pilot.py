"""Bind review packets to an issue snapshot and block stale returned ratings."""

from __future__ import annotations

from argparse import ArgumentParser
from pathlib import Path
import json
import tempfile
import shutil

from . import shadow, trial
from .metrics import write


def checked(study, plan):
    meta = shadow.verify(plan)
    anchor = json.loads((study / "source.json").read_text(encoding="utf-8"))
    if anchor != {
        "source": shadow.digest(meta),
        "manifest": shadow.digest(
            json.loads((study / "manifest.json").read_text(encoding="utf-8"))
        ),
    }:
        raise ValueError("The original source plan or ballot definition has changed")
    return meta


def prepare(plan, study, blocks=20):
    meta = shadow.verify(plan)
    if study.exists():
        raise ValueError("Use a new directory")
    study.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=study.parent) as tmp:
        folder = Path(tmp) / "packets"
        definition = trial.prepare(
            plan / "candidates.jsonl", folder, *meta["policies"], clusters=blocks
        )
        if len(definition["pairs"]) != meta["distinct_pairs"] or definition[
            "policies"
        ] != sorted(meta["policies"]):
            raise ValueError("Frozen plan does not reconcile")
        write(
            folder / "source.json",
            {"source": shadow.digest(meta), "manifest": shadow.digest(definition)},
        )
        checked(folder, plan)
        folder.rename(study)
    return {
        "status": "awaiting_review",
        "unique_pairs": len(definition["pairs"]),
        "slots_per_method": meta["slots_each"],
        "controls": meta["controls"],
        "minimum_blocks": blocks,
    }


def score(plan, study, first, second, third=None):
    checked(study, plan)
    # Stage even a tie-break ballot until the final checkpoint comparison.
    with tempfile.TemporaryDirectory(dir=study.parent) as tmp:
        folder = Path(tmp)
        shutil.copyfile(study / "manifest.json", folder / "manifest.json")
        report = trial.score(folder, first, second, third)
        checked(study, plan)
        if (folder / "review-c.html").exists():
            (folder / "review-c.html").replace(study / "review-c.html")
    return report


def main():
    cli = ArgumentParser(description=__doc__)
    steps = cli.add_subparsers(dest="action", required=True)
    for name in ("prepare", "check", "score"):
        cmd = steps.add_parser(name)
        cmd.add_argument("plan", type=Path)
        cmd.add_argument("study", type=Path)
        if name == "prepare":
            cmd.add_argument("--blocks", type=int, default=20)
        if name == "score":
            cmd.add_argument("first", type=Path)
            cmd.add_argument("second", type=Path)
            cmd.add_argument("--adjudication", type=Path)
    args = cli.parse_args()
    try:
        if args.action == "prepare":
            result = prepare(args.plan, args.study, args.blocks)
        elif args.action == "check":
            checked(args.study, args.plan)
            result = {"status": "matches_local_checkpoint"}
        else:
            result = score(
                args.plan, args.study, args.first, args.second, args.adjudication
            )
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, KeyError, OSError, TypeError) as err:
        cli.error(str(err))


if __name__ == "__main__":
    main()
