"""The GitHub boundary uses only synthetic payloads and a no-network transport."""

import json
import sys

import httpx
import pytest

from caselink import intake

NAME = "example/tools"
URL = "https://api.github.com/repos/" + NAME
NOW = "Tue, 19 May 2026 16:00:00 GMT"
CURSOR = "2026-05-19T15:58:00Z"
TIME = "2026-05-16T12:00:00Z"
LATER = "2026-05-17T12:00:00Z"
META = {"id": 123, "full_name": NAME, "private": False, "archived": False}


def issue(number, title="Not enough tokens", **kw):
    return dict(
        dict(
            number=number,
            title=title,
            repository_url=URL,
            created_at=TIME,
            updated_at=TIME,
            user={"login": "discarded"},
            body="No body by default",
        ),
        **kw,
    )


def event(root, *args, action="edited", metadata=META, **kw):
    data = {"action": action, "issue": issue(*args, **kw), "repository": metadata}
    return intake.ingest_event("example", "tools", data, root=root)


def snapshot(root):
    return intake.load_snapshot("Example", "TOOLS", root)


def run(root, *pages, metadata=META, user_handler=None, **kwargs):
    requests = []

    def stub(req):
        assert req.method == "GET" and "authorization" not in req.headers
        if str(req.url) == URL:
            if isinstance(metadata, int):
                return httpx.Response(metadata)
            return httpx.Response(200, json=metadata, headers={"Date": NOW})
        assert str(req.url.copy_with(query=None)) == URL + "/issues"
        requests.append(req)
        n = req.url.params.get("page")
        assert n == str(len(requests))
        params = req.url.params
        assert params["state"] == "all"
        assert params["sort"] == "updated"
        assert params["direction"] == "desc"
        assert params["per_page"] == "100"
        if user_handler:
            user_handler()
        data = pages[int(n) - 1]
        if isinstance(data, int):
            return httpx.Response(data)
        headers = {}
        if int(n) < len(pages):
            # Pagination uses the next relation but keeps the configured host.
            headers["Link"] = f'<{URL}/issues?page={int(n) + 1}>; rel="next"'
        return httpx.Response(200, json=data, headers=headers)

    with httpx.Client(transport=httpx.MockTransport(stub)) as client:
        result = intake.sync("example", "tools", root=root, client=client, **kwargs)
    return result, requests


def test_live_shape_pagination_incremental_and_projection(tmp_path):
    summary, requests = run(
        tmp_path,
        [issue(4), issue(3, pull_request={})],
        [issue(4), issue(2), issue(7, created_at="2024-12-02T00:00:00Z")],
        since=TIME,
    )
    assert summary == dict(
        pages=2,
        issues_seen=3,
        pull_requests_skipped=1,
        snapshot=3,
        held=0,
        since=CURSOR,
    )
    assert all(r.url.params["since"] == TIME for r in requests)
    path = tmp_path / NAME / "issues.json"
    rows = json.loads(path.read_text(encoding="utf8"))
    assert rows == snapshot(tmp_path)
    assert [r["number"] for r in rows] == [7, 2, 4]
    assert rows[-1] == dict(
        number=4, created=TIME, updated=TIME, subject="Not enough tokens", body=""
    )
    event(tmp_path, 6, updated_at=LATER)
    summary, requests = run(tmp_path, [issue(4, "Rename", updated_at=LATER)])
    assert requests[0].url.params["since"] == CURSOR
    assert summary["snapshot"] == 4
    assert snapshot(tmp_path)[2]["subject"] == "Rename"
    with pytest.raises(intake.IntakeError, match="--since"):
        run(tmp_path, [], since=TIME)


def test_archive_body_is_opt_in_redacted_limited_and_reversible(tmp_path):
    body = (
        "Intro\n~~~\ntrace\n~~~\n"
        "contact@example.invalid @someone https://example.invalid/ignored\n"
        "API_KEY=discarded\n" + "x" * 1900
    )
    run(tmp_path, [issue(8, body=body)], bodies=True)
    row = snapshot(tmp_path)[0]
    assert len(row["body"]) == 1500
    assert row["body"].startswith(
        "Intro [code] [redacted] [redacted] [redacted] [redacted] x"
    )
    assert "discarded" not in (tmp_path / NAME / "issues.json").read_text()
    with pytest.raises(intake.IntakeError, match="body retention"):
        run(tmp_path, [])
    event(tmp_path, 8, "Edited", body=body, updated_at=LATER)
    run(tmp_path, [issue(8, body=body)], full=True)
    assert snapshot(tmp_path)[0]["body"] == ""
    assert snapshot(tmp_path)[0]["subject"] == "Edited"


@pytest.mark.parametrize(
    "failure",
    [
        429,
        403,
        500,
        [issue(2, repository_url="other")],
        [issue(3, updated_at="Monday")],
        [issue(1, " ")],
    ],
)
def test_bad_second_page_preserves_checkpoint_and_export(tmp_path, failure):
    run(tmp_path, [issue(11)])
    store = intake.Store(tmp_path, NAME)
    before = store.read()
    path = tmp_path / NAME / "issues.json"
    original = path.read_bytes()
    with pytest.raises(intake.IntakeError):
        run(tmp_path, [issue(99)], failure, full=True)
    assert store.read() == before
    assert path.read_bytes() == original


def test_partial_full_refresh_never_deletes_issues(tmp_path):
    run(tmp_path, [issue(1), issue(4)])
    with pytest.raises(intake.IntakeError, match="Page limit"):
        run(tmp_path, [issue(1)], [issue(2)], full=True, max_pages=1)
    assert [r["number"] for r in snapshot(tmp_path)] == [1, 4]
    _, requests = run(tmp_path, [issue(1)], full=True)
    assert "since" not in requests[0].url.params
    assert event(tmp_path, 4)["outcome"] == "held"
    assert [r["number"] for r in snapshot(tmp_path)] == [1]


@pytest.mark.parametrize("action", ["deleted", "transferred"])
def test_reordered_delivery_cannot_undo_removal(tmp_path, action):
    assert event(tmp_path, 1, action="opened")["outcome"] == "updated"
    assert event(tmp_path, 1, action="opened")["outcome"] == "unchanged"
    assert event(tmp_path, 1, "Edit", updated_at=LATER)["outcome"] == "updated"
    assert event(tmp_path, 1, action="opened")["outcome"] == "unchanged"
    assert snapshot(tmp_path)[0]["subject"] == "Edit"
    event(tmp_path, 1, action=action)
    event(tmp_path, 1, action=action)
    assert event(tmp_path, 1, "Edit", updated_at=LATER)["outcome"] == "held"
    run(tmp_path, [issue(1, "Edit", updated_at=LATER)], full=True)
    assert not snapshot(tmp_path)


def test_comment_deletion_cannot_withdraw_the_parent_issue(tmp_path):
    event(tmp_path, 1)
    payload = dict(
        repository=META, issue=issue(1), action="deleted", comment={"id": 232}
    )
    with pytest.raises(intake.IntakeError):
        intake.ingest_event("example", "tools", payload, root=tmp_path)
    assert len(snapshot(tmp_path)) == 1


def test_same_second_different_content_requires_rest_reconciliation(tmp_path):
    event(tmp_path, 7)
    assert event(tmp_path, 7, "Corrected")["outcome"] == "held"
    assert not snapshot(tmp_path)
    run(tmp_path, [issue(7, "Current")])
    assert snapshot(tmp_path)[0]["subject"] == "Current"


def test_other_repository_event_cannot_clear_existing_state(tmp_path):
    event(tmp_path, 1)
    with pytest.raises(intake.IntakeError):
        event(
            tmp_path, 1, action="deleted", metadata=dict(META, full_name="example/beta")
        )
    assert len(snapshot(tmp_path)) == 1
    assert not intake.load_snapshot("example", "beta", tmp_path)


@pytest.mark.parametrize(
    "metadata",
    [
        301,
        404,
        410,
        451,
        dict(META, private=True),
        dict(META, archived=True),
        dict(META, id=555),
        dict(META, full_name="example/elsewhere"),
    ],
)
def test_repository_is_paused_and_old_snapshot_suppressed(tmp_path, metadata):
    run(tmp_path, [issue(8)])
    with pytest.raises(intake.IntakeError, match="paused"):
        run(tmp_path, [], metadata=metadata)
    assert not snapshot(tmp_path)
    with pytest.raises(intake.IntakeError, match="paused"):
        event(tmp_path, 8)
    with pytest.raises(intake.IntakeError, match="paused"):
        run(tmp_path, [issue(8)])
    run(tmp_path, [issue(9)], full=True)
    assert [r["number"] for r in snapshot(tmp_path)] == [9]


def test_concurrent_event_prevents_stale_sync_commit(tmp_path):
    run(tmp_path, [issue(1)])

    def retire():
        event(tmp_path, 1, action="transferred")

    with pytest.raises(intake.IntakeError, match="Concurrent"):
        run(tmp_path, [issue(1)], user_handler=retire)
    assert not snapshot(tmp_path)


def test_repair_interrupted_export_without_repull(tmp_path, monkeypatch):
    run(tmp_path, [issue(3)])

    def interrupted(*args):
        raise OSError("interrupted export")

    with monkeypatch.context() as m:
        m.setattr(intake.os, "replace", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            event(tmp_path, 3, action="deleted")
    path = tmp_path / NAME / "issues.json"
    assert len(json.loads(path.read_text())) == 1
    assert not snapshot(tmp_path)
    assert json.loads(path.read_text()) == []


@pytest.mark.parametrize(
    "repo", ["..", ".", "aux", "nul.test", "a\\b", "a/b", "dir.", ""]
)
def test_reject_bad_paths(tmp_path, repo):
    with pytest.raises(intake.IntakeError):
        intake.load_snapshot("example", repo, tmp_path)


def test_cli_event_reads_stdin_writes_counts_only(tmp_path, monkeypatch, capsys):
    from io import StringIO

    original = intake.ingest_event

    def isolated(owner, repo, data):
        return original(owner, repo, data, root=tmp_path)

    monkeypatch.setattr(intake, "ingest_event", isolated)
    monkeypatch.setattr(sys, "argv", ["intake", "event", NAME])
    data = {
        "action": "opened",
        "repository": META,
        "issue": issue(1, "Private example"),
    }
    monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(data)))
    intake.main()
    out = capsys.readouterr()
    assert json.loads(out.out) == {"outcome": "updated", "snapshot": 1, "held": 0}
    assert not out.err
