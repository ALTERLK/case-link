"""Export independent, method-blind ballots and compare a frozen pair of queues."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

import numpy as np

VERSION = 1
VOTES = ("useful", "misleading", "unresolved", "inaccessible")
METHOD = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
DRAWS = 5000
SEED = 4917


def _object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON fields")
    return data


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object)


def _save(path: Path, data):
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _string(obj, field):
    value = obj.get(field) if isinstance(obj, dict) else None
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise ValueError(f"Expected nonempty {field} (max 2048 characters)")
    return value.strip()


def _method(value):
    if not isinstance(value, str) or not METHOD.fullmatch(value):
        raise ValueError("Expected a short policy name")
    return value


def pool(path: Path):
    """Collapse duplicate proposals. Reject ambiguous identities or multiple picks."""
    titles, queries, pairs, methods = {}, set(), [], set()
    empty = 0

    def issue(obj):
        key = _string(obj, "key")
        title = _string(obj, "title")
        if titles.setdefault(key, title) != title:
            raise ValueError("One issue key has multiple titles")
        return key

    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line, object_pairs_hook=_object)
        query = issue(row)
        if query in queries:
            raise ValueError("Put all proposals for each query on one line")
        queries.add(query)
        cluster = _string(row, "cluster") if "cluster" in row else None
        if not isinstance(row.get("pool"), list):
            raise ValueError("Expected a list of proposals")
        selected, targets = {}, {}
        for proposal in row["pool"]:
            target = issue(proposal)
            if query == target:
                raise ValueError("Self-reference")
            if not isinstance(proposal.get("methods"), list):
                raise ValueError("Expected a list of policy names")
            targets.setdefault(target, set())
            for name in proposal["methods"]:
                name = _method(name)
                if selected.setdefault(name, target) != target:
                    raise ValueError("A policy proposed multiple targets for one query")
                targets[target].add(name)
                methods.add(name)
        if not targets:
            empty += 1
        for target, policies in targets.items():
            pairs.append(
                dict(
                    query=query,
                    target=target,
                    cluster=cluster,
                    methods=sorted(policies),
                    skipped=not selected,
                )
            )

    if not pairs:
        raise ValueError("No reviewable pairs. Include targets for skipped controls.")
    return dict(
        titles=titles,
        pairs=pairs,
        policies=sorted(methods),
        queries=len(queries),
        empty=empty,
    )


def _key(seed, role, name):
    value = f"{seed}|{role}|{name}".encode()
    return hashlib.sha256(value).hexdigest()[:32]


def _packet(study, role, indices):
    # Only the custodian has the private mapping. Independent opaque IDs and
    # permutations prevent accidental joins and keep local progress portable.
    # Bind a ballot to the whole study definition, including the primary
    # comparison and the pair order. Editing the manifest invalidates returns.
    seed = hashlib.sha256(json.dumps(study, sort_keys=True).encode()).hexdigest()
    items = {_key(seed, role, i): i for i in indices}
    return dict(version=VERSION, ballot=_key(seed, role, "ballot"), items=items)


def _render(study, packet, name):
    data = dict(
        ballot=packet["ballot"],
        version=VERSION,
        name=name,
        practice=study["practice"],
        items=[],
    )
    for token, i in sorted(packet["items"].items()):
        row = study["pairs"][i]
        item = dict(id=token)
        for side in ("query", "target"):
            key = row[side]
            item[side] = dict(key=key, title=study["titles"][key])
        data["items"].append(item)
    payload = json.dumps(data, ensure_ascii=True).replace("<", r"\u003c")
    source = Path(__file__).with_name("trial.html").read_text(encoding="utf-8")
    return source.replace("__BALLOT__", payload)


def prepare(source, directory, baseline, challenge, clusters=20, *, practice=False):
    if clusters < 2:
        raise ValueError("Need at least two blocks")
    if _method(baseline) == _method(challenge):
        raise ValueError("Choose two distinct queues")
    study = pool(source)
    study.update(
        baseline=baseline,
        challenge=challenge,
        clusters=clusters,
        practice=practice,
        version=VERSION,
        seed=secrets.token_hex(32),
    )
    # Keep zero-proposal policies visible as a reason to hold.
    study["policies"] = sorted(set(study["policies"]) | {baseline, challenge})
    directory.mkdir(parents=True, exist_ok=False)
    _save(directory / "manifest.json", study)
    for name in ("a", "b"):
        packet = _packet(study, name, range(len(study["pairs"])))
        (directory / f"review-{name}.html").write_text(
            _render(study, packet, name), encoding="utf-8"
        )
    return study


def _answers(packet, path):
    data = _read(path)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "ballot", "answers"}
        or data.get("version") != VERSION
        or data.get("ballot") != packet["ballot"]
        or not isinstance(data.get("answers"), dict)
    ):
        raise ValueError("Check packet, reviewer and file format")
    answers = {}
    for token, label in data["answers"].items():
        if token not in packet["items"] or label not in VOTES:
            raise ValueError("Unexpected pair or invalid judgment")
        answers[packet["items"][token]] = label
    return answers


def _interval(groups):
    """Paired block resampling of fixed recommendations, not a reranking."""
    # One row per block. Columns are baseline slots, baseline hits, challenge
    # slots, challenge hits. Keep the two methods together on every draw.
    data = np.asarray(list(groups.values()), dtype=np.int64)
    rng = np.random.default_rng(SEED)
    n = len(data)
    trials = []
    for start in range(0, DRAWS, 100):
        choice = rng.integers(n, size=(min(100, DRAWS - start), n))
        a, ah, b, bh = data[choice].sum(axis=1).T
        valid = (a > 0) & (b > 0)
        trials.extend((100 * (bh[valid] / b[valid] - ah[valid] / a[valid])).tolist())
    if len(trials) < 0.99 * DRAWS:
        return None, len(trials)
    return np.quantile(trials, [0.025, 0.975]).tolist(), len(trials)


def _counts(labels):
    counts = Counter(labels)
    n = len(labels)
    return {
        "pairs": n,
        **{v: counts[v] for v in VOTES},
        "pending": counts[None],
        "useful_per_100": round(100 * counts["useful"] / n, 4) if n else None,
    }


def score(directory, first, second, adjudication=None):
    """Return aggregates only. Never assign a favourable decision on partial data."""
    study = _read(directory / "manifest.json")
    if study["version"] != VERSION:
        raise ValueError("Unknown study version")
    pairs = study["pairs"]
    indices = range(len(pairs))
    a = _answers(_packet(study, "a", indices), first)
    b = _answers(_packet(study, "b", indices), second)
    common = a.keys() & b.keys()
    conflicts = sorted(i for i in common if a[i] != b[i])
    stopped = "inaccessible" in a.values() or "inaccessible" in b.values()
    reasons, resolved = [], {}
    if study["practice"]:
        reasons.append("practice_only")
    if stopped:
        reasons.append("access_stop")
    if len(common) != len(pairs):
        reasons.append("incomplete_primary_ratings")
    if conflicts and not stopped and len(common) == len(pairs):
        # New primary labels invalidate any earlier adjudication.
        role = json.dumps([a, b], sort_keys=True)
        role = "c:" + hashlib.sha256(role.encode()).hexdigest()
        packet = _packet(study, role, conflicts)
        if adjudication:
            resolved = _answers(packet, adjudication)
            if "inaccessible" in resolved.values():
                reasons.append("access_stop")
        if len(resolved) != len(conflicts) and "access_stop" not in reasons:
            reasons.append("awaiting_adjudication")
            (directory / "review-c.html").write_text(
                _render(study, packet, "c"), encoding="utf-8"
            )
    elif adjudication:
        raise ValueError("No admissible adjudication for these ballots")

    methods = {name: [] for name in study["policies"]}
    baseline, challenge = study["baseline"], study["challenge"]
    controls, skips, groups = [], [], {}
    missing_cluster = False
    for i, pair in enumerate(pairs):
        label = None
        if a.get(i) == "inaccessible" or b.get(i) == "inaccessible":
            label = "inaccessible"
        elif i in common:
            label = a[i] if a[i] == b[i] else resolved.get(i)
        if not pair["methods"]:
            controls.append(label)
            if pair["skipped"]:
                skips.append(label)
        for name in pair["methods"]:
            methods[name].append(label)
            if name not in (baseline, challenge):
                continue
            if not pair["cluster"]:
                missing_cluster = True
                continue
            block = groups.setdefault(pair["cluster"], [0, 0, 0, 0])
            offset = 0 if name == baseline else 2
            block[offset] += 1
            block[offset + 1] += int(label == "useful")

    if not skips:
        reasons.append("no_skipped_controls")
    if missing_cluster:
        reasons.append("missing_block_ids")
    support = {
        name: sum(block[offset] > 0 for block in groups.values())
        for name, offset in ((baseline, 0), (challenge, 2))
    }
    if min(support.values()) < study["clusters"]:
        reasons.append("insufficient_blocks")
    if not methods[baseline] or len(methods[baseline]) != len(methods[challenge]):
        reasons.append("empty_or_unequal_budgets")
    interval = None
    draws = 0
    diff = None
    if not reasons:
        diff = (
            100
            * (methods[challenge].count("useful") - methods[baseline].count("useful"))
            / len(methods[baseline])
        )
        interval, draws = _interval(groups)
        if interval is None:
            reasons.append("sparse_resamples")
        elif interval[0] == interval[1]:
            reasons.append("degenerate_interval")
        elif interval[0] <= 0:
            reasons.append("uncertain_or_negative_gain")
        if methods[challenge].count("misleading") > methods[baseline].count(
            "misleading"
        ):
            reasons.append("more_misleading_links")
    return {
        "status": "hold" if reasons else "eligible_for_pilot_review",
        "reasons": reasons,
        "practice": study["practice"],
        "queries": study["queries"],
        "queries_without_candidates": study["empty"],
        "unique_pairs": len(pairs),
        "completed_a": len(a),
        "completed_b": len(b),
        "jointly_rated": len(common),
        "disagreements": len(conflicts),
        "adjudicated": len(resolved),
        "raw_agreement": round(1 - len(conflicts) / len(common), 4) if common else None,
        "votes_a_by_b": {
            left: {
                right: sum(a[i] == left and b[i] == right for i in common)
                for right in VOTES
            }
            for left in VOTES
        },
        "policies": {name: _counts(labels) for name, labels in methods.items()},
        "all_control_pairs": _counts(controls),
        "skipped_query_control_pairs": _counts(skips),
        "primary": {
            "baseline": baseline,
            "challenge": challenge,
            "paired_blocks": len(groups),
            "blocks_with_slots": support,
            "required_blocks": study["clusters"],
            "useful_difference_pp": round(diff, 4) if diff is not None else None,
            "bootstrap_95_pp": [round(x, 4) for x in interval] if interval else None,
            "valid_draws": draws,
        },
    }


def demo(directory):
    """Seven invented issue titles. No ratings are supplied."""
    titles = [
        "CSV download truncates accented names",
        "Dashboard shows last week after timezone change",
        "Import job fails if the first column is empty",
        "Exported CSV replaces accents with question marks",
        "Date filter ignores local midnight",
        "Upload fails for blank customer IDs",
        "Refresh required after saving the date range",
    ]

    def example(i, **extra):
        return dict(key=f"demo/desk#{i}", title=titles[i - 1], **extra)

    rows = [
        example(4, pool=[example(1, methods=["lexical", "hybrid"])]),
        example(
            5, pool=[example(1, methods=["lexical"]), example(2, methods=["hybrid"])]
        ),
        example(6, pool=[example(3, methods=[])]),
        example(7, pool=[example(2, methods=["lexical", "hybrid"])]),
    ]
    with TemporaryDirectory() as temp:
        path = Path(temp) / "example.jsonl"
        path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        return prepare(path, directory, "lexical", "hybrid", practice=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("demo").add_argument("directory", type=Path)
    plan = steps.add_parser("prepare")
    plan.add_argument("source", type=Path)
    plan.add_argument("directory", type=Path)
    plan.add_argument("--baseline", required=True)
    plan.add_argument("--challenge", required=True)
    plan.add_argument(
        "--clusters", type=int, default=20, help="Minimum independent blocks"
    )
    grade = steps.add_parser("score")
    grade.add_argument("directory", type=Path)
    grade.add_argument("first", type=Path)
    grade.add_argument("second", type=Path)
    grade.add_argument("--adjudication", type=Path)
    grade.add_argument(
        "--report", type=Path, help="New aggregate file, never overwritten"
    )
    args = parser.parse_args()
    try:
        if args.step == "score":
            report = score(args.directory, args.first, args.second, args.adjudication)
            result = json.dumps(report, indent=2, allow_nan=False, sort_keys=True)
            if args.report:
                with args.report.open("x", encoding="utf-8") as file:
                    file.write(result + "\n")
            print(result)
            return
        if args.step == "demo":
            study = demo(args.directory)
        else:
            study = prepare(
                args.source,
                args.directory,
                args.baseline,
                args.challenge,
                args.clusters,
            )
        print(f"{len(study['pairs'])} pairs in each of review-a.html and review-b.html")
        print("Keep manifest.json private. Give one packet per reviewer.")
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
