"""One-way GitHub issue intake. Local current snapshots, never historical labels."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from .config import WORK

ROOT = WORK / "intake"
API = "https://api.github.com/repos/"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
REMOVED = {"deleted", "transferred"}
ISSUE_ACTIONS = REMOVED | {
    "assigned",
    "closed",
    "demilestoned",
    "edited",
    "labeled",
    "locked",
    "milestoned",
    "opened",
    "pinned",
    "reopened",
    "typed",
    "unassigned",
    "unlabeled",
    "unlocked",
    "unpinned",
    "untyped",
}
UNAVAILABLE = {301, 302, 307, 308, 404, 410, 451}


class IntakeError(ValueError):
    """Rejected input or incomplete refresh."""


def _name(owner, repo):
    for part in (owner, repo):
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part)
            or part.endswith(".")
            or re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", part)
        ):
            raise IntakeError("Expected owner/repository")
    return f"{owner}/{repo}".lower()


def _date(value):
    if not isinstance(value, str):
        raise IntakeError("Expected UTC timestamp")
    try:
        parsed = datetime.strptime(value, STAMP)
    except ValueError:
        raise IntakeError("Expected UTC timestamp") from None
    if parsed.strftime(STAMP) != value:
        raise IntakeError("Expected UTC timestamp")
    return value


def _positive(value):
    if type(value) is not int or value <= 0:
        raise IntakeError("Expected positive numeric identifier")
    return value


def _text(value, limit):
    if not isinstance(value, str):
        raise IntakeError("Invalid issue text")
    # Discard code fences and common contact fields. Free text still needs review.
    value = re.sub(r"(?s)~~~.*?(?:~~~|$)|\x60{3}.*?(?:\x60{3}|$)", "[code]", value)
    value = re.sub(r"(?i)\b(?:https?://|www\.)\S+|(?<!\S)\S*@\S+", "[redacted]", value)
    value = re.sub(
        r"(?im)^.*(?:token|password|authorization|api[_ -]?key)\s*[:=].*$",
        "[redacted]",
        value,
    )
    return " ".join(value.split())[:limit]


@dataclass
class State:
    repo_id: int | None = None
    since: str | None = None
    bodies: bool = False
    paused: bool = False
    issues: dict[str, dict] = field(default_factory=dict)
    held: dict[str, str] = field(default_factory=dict)

    def apply(self, name, data, *, action=None):
        if "pull_request" in data:
            return "pull_request"
        if str(data.get("repository_url", "")).lower() != API + name:
            raise IntakeError("Issue does not belong to this repository")
        number = _positive(data.get("number"))
        key = str(number)
        if action in REMOVED:
            self.issues.pop(key, None)
            self.held[key] = "withdrawn"
            return "withdrawn"
        if self.held.get(key) == "withdrawn" or (action and key in self.held):
            # Cached API responses can lag a trusted deletion or transfer.
            return "held"
        created = _date(data.get("created_at"))
        updated = _date(data.get("updated_at"))
        if created > updated:
            raise IntakeError("Invalid timestamp order")
        title = _text(data.get("title"), 512)
        if not title:
            raise IntakeError("Empty title")
        record = dict(
            number=number,
            created=created,
            updated=updated,
            subject=title,
            body=_text(data.get("body") or "", 1500) if self.bodies else "",
        )
        old = self.issues.get(key)
        if old is not None:
            if old["created"] != created:
                raise IntakeError("Issue identity changed")
            if old == record or old["updated"] > updated:
                return "unchanged"
            if old["updated"] == updated and action:
                # Webhook delivery order within a second is unknowable. Wait for REST.
                del self.issues[key]
                self.held[key] = "ambiguous"
                return "held"
        self.held.pop(key, None)
        self.issues[key] = record
        return "updated"


def _project(directory, rows):
    payload = (json.dumps(rows, ensure_ascii=False, indent=2) + "\n").encode()
    target = directory / "issues.json"
    if target.exists() and target.read_bytes() == payload:
        return
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            tmp = Path(f.name)
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


class Store:
    """SQLite is authoritative. Rebuild the derivative file after any interrupted export."""

    def __init__(self, root, name):
        self.directory = Path(root) / name
        self.directory.mkdir(exist_ok=True, parents=True)
        self.path = self.directory / "checkpoint.sqlite3"
        with closing(self.connect()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY, rev INTEGER, data TEXT)"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10, isolation_level=None)

    @staticmethod
    def _read(db):
        row = db.execute("SELECT rev, data FROM source WHERE id=1").fetchone()
        return (row[0], State(**json.loads(row[1]))) if row else (0, State())

    def read(self):
        with closing(self.connect()) as db:
            return self._read(db)

    def save(self, rev, state):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            current, old = self._read(db)
            if rev != current:
                raise IntakeError(
                    "Concurrent refresh. Retry from the current checkpoint"
                )
            if old != state:
                db.execute(
                    "INSERT OR REPLACE INTO source VALUES (1,?,?)",
                    (rev + 1, json.dumps(asdict(state))),
                )
            db.commit()
        return self.export()

    def export(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            _, state = self._read(db)
            rows = sorted(
                state.issues.values(), key=lambda r: (r["created"], r["number"])
            )
            _project(self.directory, rows)
            db.commit()
        return rows


def load_snapshot(owner: str, repo: str, root: Path = ROOT) -> list[dict]:
    """Read current local issues in chronological order. Does not contact GitHub."""
    return Store(root, _name(owner, repo)).export()


def _pause(store, rev, state):
    store.save(rev, State(repo_id=state.repo_id, paused=True))
    raise IntakeError(
        "Source unavailable or identity changed. Intake paused, inspect before --full"
    )


def _check_repo(name, store, rev, state, metadata):
    identifier = _positive(metadata.get("id"))
    if (
        metadata.get("private") is not False
        or metadata.get("archived") is not False
        or metadata.get("disabled", False)
        or metadata.get("visibility", "public") != "public"
        or str(metadata.get("full_name", "")).lower() != name
        or state.repo_id not in (None, identifier)
    ):
        _pause(store, rev, state)
    state.repo_id = identifier


def ingest_event(owner: str, repo: str, payload: dict, *, root: Path = ROOT) -> dict:
    """Apply one trusted Issues event. Delivery cannot advance the REST checkpoint."""
    name = _name(owner, repo)
    if not isinstance(payload, dict) or "comment" in payload:
        # An issue_comment deletion must never withdraw the parent issue.
        raise IntakeError("Expected an Issues event")
    metadata = payload.get("repository")
    issue = payload.get("issue")
    action = payload.get("action")
    if (
        not isinstance(metadata, dict)
        or str(metadata.get("full_name", "")).lower() != name
        or not isinstance(issue, dict)
        or not isinstance(action, str)
        or action not in ISSUE_ACTIONS
    ):
        raise IntakeError("Expected an Issues payload for this repository")
    store = Store(root, name)
    rev, state = store.read()
    if state.paused:
        raise IntakeError("Source paused")
    _check_repo(name, store, rev, state, metadata)
    outcome = state.apply(name, issue, action=action)
    rows = store.save(rev, state)
    return {"snapshot": len(rows), "outcome": outcome, "held": len(state.held)}


def _get(client, path, store, rev, state, params=None):
    response = client.get(
        API + path,
        params=params,
        follow_redirects=False,
        headers={"Accept": "application/vnd.github+json"},
    )
    if response.status_code in UNAVAILABLE:
        _pause(store, rev, state)
    if response.status_code != 200:
        hint = (
            "rate limit, retry later"
            if response.status_code in {403, 429}
            else "refresh failed"
        )
        raise IntakeError(f"GitHub returned {response.status_code}, {hint}")
    return response


def sync(
    owner: str,
    repo: str,
    *,
    client: httpx.Client,
    root: Path = ROOT,
    full: bool = False,
    since: str | None = None,
    bodies: bool = False,
    max_pages: int = 100,
):
    """Stage the entire pull. Commit only on complete pagination and unchanged revision."""
    name = _name(owner, repo)
    _positive(max_pages)
    store = Store(root, name)
    rev, state = store.read()
    if state.paused and not full:
        raise IntakeError("Source paused. Inspect before --full")
    if since is not None and (rev or full):
        raise IntakeError("--since only bounds an initial import")
    lower = _date(since) if since is not None else state.since
    if rev and state.bodies != bodies and not full:
        raise IntakeError("Changing body retention requires --full")
    previous = set(state.issues)
    if state.bodies and not bodies:
        # A stale API row can lose to a more recent event. Clear the retained
        # copy too so changing the retention policy has no exceptions.
        for row in state.issues.values():
            row["body"] = ""
    state.bodies = bodies
    state.paused = False
    meta = _get(client, name, store, rev, state)
    _check_repo(name, store, rev, state, meta.json())
    start = parsedate_to_datetime(meta.headers["date"]).astimezone(timezone.utc)
    cursor = (start - timedelta(minutes=2)).strftime(STAMP)
    if lower and lower > start.strftime(STAMP):
        raise IntakeError("Source clock predates the checkpoint")
    params = dict(state="all", sort="updated", direction="desc", per_page=100)
    if lower and not full:
        params["since"] = lower

    seen = set()
    skipped = 0
    for page in range(1, max_pages + 1):
        response = _get(
            client, name + "/issues", store, rev, state, dict(params, page=page)
        )
        data = response.json()
        if not isinstance(data, list) or len(data) > 100:
            raise IntakeError("Unexpected issues page")
        for item in data:
            if not isinstance(item, dict):
                raise IntakeError("Malformed issue")
            if state.apply(name, item) == "pull_request":
                skipped += 1
            else:
                seen.add(str(item["number"]))
        if "next" not in response.links:
            break
        if not data:
            raise IntakeError("Pagination stalled")
    else:
        raise IntakeError("Page limit reached. No partial import was committed")

    if full:
        for key in previous - seen:
            state.issues.pop(key)
            state.held[key] = "absent"
    state.since = cursor if full or not lower else max(cursor, lower)
    rows = store.save(rev, state)
    return dict(
        pages=page,
        issues_seen=len(seen),
        pull_requests_skipped=skipped,
        snapshot=len(rows),
        held=len(state.held),
        since=state.since,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    pull = actions.add_parser("sync")
    pull.add_argument("repository")
    pull.add_argument("--since", help="UTC lower bound for a first import")
    pull.add_argument("--full", action="store_true")
    pull.add_argument("--bodies", action="store_true")
    pull.add_argument("--max-pages", type=int, default=100)
    event = actions.add_parser("event")
    event.add_argument("repository")
    args = parser.parse_args()
    try:
        owner, repo = args.repository.split("/")
        if args.command == "sync":
            with httpx.Client(timeout=30.0) as client:
                result = sync(
                    owner,
                    repo,
                    client=client,
                    since=args.since,
                    full=args.full,
                    bodies=args.bodies,
                    max_pages=args.max_pages,
                )
        else:
            result = ingest_event(owner, repo, json.load(sys.stdin))
    except IntakeError as exc:
        parser.error(str(exc))
    except (
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        sqlite3.Error,
        OSError,
        httpx.HTTPError,
    ):
        parser.error("Intake unavailable. Check input, connection and local storage")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
