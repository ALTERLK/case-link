"""Read public SDK issue history with the GitHub CLI. No bodies, comments or profiles."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from .config import WORK

REPOS = (
    "openai-python",
    "openai-node",
    "openai-agents-python",
    "openai-agents-js",
    "openai-java",
    "openai-go",
    "openai-dotnet",
    "openai-ruby",
)
CUTOFF = "2026-12-22T00:00:00Z"
QUERY = """query($name:String!,$endCursor:String) {
 repository(owner:"openai",name:$name) {
   issues(first:100,after:$endCursor,orderBy:{field:CREATED_AT,direction:ASC}) {
     pageInfo { hasNextPage endCursor }
     nodes {
       number createdAt title stateReason
       duplicateOf { __typename ... on Issue { number repository {nameWithOwner} } }
       timelineItems(first:1,itemTypes:[RENAMED_TITLE_EVENT]) {
         nodes { ... on RenamedTitleEvent {previousTitle} }
       }
     }
   }
 }
}"""


def opening_title(node: dict) -> str:
    edits = node["timelineItems"]["nodes"]
    return edits[0]["previousTitle"] if edits else node["title"]


def normalize(repo: str, node: dict) -> dict:
    target = node.get("duplicateOf")
    same = (
        target
        and target["__typename"] == "Issue"
        and target["repository"]["nameWithOwner"].lower() == f"openai/{repo}"
    )
    return {
        "number": node["number"],
        "created": node["createdAt"],
        "subject": opening_title(node),
        "renamed": bool(node["timelineItems"]["nodes"]),
        "marked": node["stateReason"] == "DUPLICATE",
        "linked": target["number"] if same else None,
    }


def fetch(repo: str, destination: Path) -> None:
    if repo not in REPOS:
        raise ValueError("Not in the evaluation cohort")
    cursor = None
    rows = {}
    while True:
        cmd = [
            "gh",
            "api",
            "graphql",
            "--hostname",
            "github.com",
            "-f",
            "query=" + QUERY,
            "-f",
            "name=" + repo,
        ]
        if cursor:
            cmd += ["-f", "endCursor=" + cursor]
        result = subprocess.run(cmd, capture_output=True, check=True, timeout=90)
        payload = json.loads(result.stdout)
        if payload.get("errors"):
            raise ValueError("Incomplete GraphQL result")
        issues = payload["data"]["repository"]["issues"]
        for node in issues["nodes"]:
            if node["createdAt"] < CUTOFF:
                item = normalize(repo, node)
                rows[item["number"]] = item
        if (
            not issues["pageInfo"]["hasNextPage"]
            or issues["nodes"][-1]["createdAt"] >= CUTOFF
        ):
            break
        next_cursor = issues["pageInfo"]["endCursor"]
        if not next_cursor or cursor == next_cursor:
            raise RuntimeError("Cursor did not advance")
        cursor = next_cursor
    ordered = sorted(rows.values(), key=lambda r: (r["created"], r["number"]))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(ordered, ensure_ascii=False), encoding="utf-8")
    print(
        repo,
        "issues",
        len(ordered),
        "marked",
        sum(r["marked"] for r in ordered),
        "linked",
        sum(r["linked"] is not None for r in ordered),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", choices=REPOS)
    args = parser.parse_args()
    for repo in [args.repo] if args.repo else REPOS:
        path = WORK / "public" / (repo + ".json")
        if not path.exists():
            fetch(repo, path)


if __name__ == "__main__":
    main()
