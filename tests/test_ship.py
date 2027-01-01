"""From a chat's changes to a commit and a pull request: only what was ticked, never on the main line, and what came back is read by the person first."""
import json
import os
import time

import pytest

from harness import cloud
from harness.gateway import GatewayError, cloud_chat, ship
from tests.test_cloud import apps, gw, repo  # noqa: F401
from tests.test_gateway import project  # noqa: F401
from tests.test_helper import git


def text(path, *args):
    return git(path, *args).decode()


@pytest.fixture
def pushed(repo, tmp_path):  # noqa: F811
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(repo, "branch", "-M", "main")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "main")
    return origin


def test_a_commit_takes_only_what_was_ticked(gw, repo):  # noqa: F811
    live = gw.create("codex", "agent", folder=str(repo))
    (repo / "a").write_text("after\n")
    (repo / "new [1].txt").write_text("new")
    (repo / "mine").write_text("the person's own, staged")
    git(repo, "add", "mine")
    did = cloud_chat.action(gw, live.session.id, "commit", {"message": "Better", "files": ["a", "new [1].txt"]})
    assert did["ok"] and sorted(text(repo, "show", "--format=", "--name-only").split("\n")) == ["a", "new [1].txt"]
    assert text(repo, "status", "--porcelain") == "A  mine"
    for bad in ({"message": "", "files": ["mine"]}, {"message": "x", "files": []}, {"message": "x", "files": ["../out"]}, {"message": "x", "files": ["DELEGATION.md"]}):
        with pytest.raises(GatewayError):
            cloud_chat.action(gw, live.session.id, "commit", bad)


def test_a_hidden_file_is_not_committed(gw, repo):  # noqa: F811
    (repo / "secret").write_text("mine")
    live = gw.create("codex", "agent", folder=str(repo), hide=[str(repo / "secret")])
    with pytest.raises(GatewayError):
        cloud_chat.action(gw, live.session.id, "commit", {"message": "x", "files": ["secret"]})


def test_a_pull_request_leaves_the_main_line_alone(gw, repo, pushed, monkeypatch):  # noqa: F811
    live, before = gw.create("codex", "agent", folder=str(repo)), text(repo, "rev-parse", "main")
    (repo / "a").write_text("after\n")
    did = cloud_chat.action(gw, live.session.id, "pr", {"message": "Fix the word!", "files": ["a"]})
    assert did["branch"] == "vaultone/fix-the-word" and text(repo, "rev-parse", "main") == before == text(pushed, "rev-parse", "main")
    assert text(pushed, "log", "-1", "--format=%s", did["branch"]) == "Fix the word!"
    asked = []
    git(repo, "remote", "set-url", "origin", "https://user" + "@github.com/me/it.git")
    git(repo, "remote", "set-url", "--push", "origin", str(pushed))
    monkeypatch.setattr(ship.shutil, "which", lambda name: None)
    (repo / "a").write_text("again\n")
    did = cloud_chat.action(gw, live.session.id, "pr", {"message": "More", "files": ["a"]})
    assert did["url"] == "https://github.com/me/it/pull/new/vaultone/fix-the-word"
    monkeypatch.setattr(ship.shutil, "which", lambda name: name)
    monkeypatch.setattr(ship, "_gh", lambda cwd, *args: asked.append(args) or "https://github.com/me/it/pull/7")
    did = cloud_chat.action(gw, live.session.id, "pr", {"message": "Title\n\nWhy", "files": []})
    assert did["url"].endswith("/pull/7") and asked[0][:6] == ("pr", "create", "--title", "Title", "--body", "Why")


def test_what_came_back_is_one_message(monkeypatch, tmp_path):
    pr = dict(url="u", number=7, state="OPEN", statusCheckRollup=[
        dict(name="tests", conclusion="FAILURE", detailsUrl="https://github.com/me/it/actions/runs/5/job/6"), dict(name="lint", conclusion="SUCCESS")],
        reviews=[dict(author=dict(login="ann"), body="Too long")], comments=[])
    line = [dict(user=dict(login="bo"), path="a.py", line=3, body="Why?")]
    monkeypatch.setattr(ship.shutil, "which", lambda name: name)
    monkeypatch.setattr(ship, "_gh", lambda cwd, *a: {"pr": json.dumps(pr), "api": json.dumps(line), "run": "assert 1 == 2"}[a[0]])
    back = ship.feedback(tmp_path)
    assert all(x in back["text"] for x in ('"tests" failed', "assert 1 == 2", "ann: Too long", "bo on a.py:3: Why?")) and "lint" not in back["text"]
    pr.update(statusCheckRollup=[], reviews=[])
    line.clear()
    assert ship.feedback(tmp_path)["text"] == ""


def test_what_is_left_of_a_subscription(monkeypatch, tmp_path, gw):  # noqa: F811
    info = {"unifiedWindows": {"five_hour": {"utilization": 0.48, "resetsAt": 10}, "seven_day": {"utilization": 0.28, "resetsAt": 20}}}
    assert cloud.claude_limits(info) == [dict(name="5 hours", used=0.48, resets=10), dict(name="Week", used=0.28, resets=20)]
    assert cloud.claude_limits({}) == []
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    day = tmp_path / "sessions/2026/12/31"
    day.mkdir(parents=True)
    limits = dict(primary=dict(used_percent=7.0, window_minutes=300, resets_at=10), secondary=None)
    (day / "rollout-x-abc.jsonl").write_text(json.dumps({"payload": {"rate_limits": limits}}, separators=(",", ":")) + "\n{}\n")
    assert cloud.codex_limits("abc") == [dict(name="5 hours", used=0.07, resets=10)] and cloud.codex_limits("none") == []
    cloud_chat.save_limits(gw, "codex", [1])
    assert cloud_chat.limits(gw) == {"codex": [1]}


@pytest.mark.parametrize("pr", [False, True])
def test_failed_hook_keeps_branch_and_staging(repo, pushed, pr):  # noqa: F811
    hook = repo / ".git/hooks/pre-commit"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (repo / "a").write_text("staged")
    git(repo, "add", "a")
    (repo / "a").write_text("working")
    (repo / "new").write_text("new")
    before = git(repo, "ls-files", "-s")
    files = ["a", "new"]
    with pytest.raises(ValueError):
        (ship.pull_request if pr else ship.commit)(repo, "change", files, files)
    assert text(repo, "branch", "--list") == "* main"
    assert git(repo, "ls-files", "-s") == before and (repo / "a").read_text() == "working"


def test_ticking_a_child_cannot_delete_an_unticked_parent(repo):  # noqa: F811
    (repo / "a").unlink()
    (repo / "a").mkdir()
    (repo / "a/new").write_text("new")
    with pytest.raises(ValueError):
        ship.commit(repo, "replace", ["a/new"], ["a", "a/new"])
    assert text(repo, "show", "HEAD:a") == "before"


def test_ticking_new_file_cannot_delete_unticked_children(repo):  # noqa: F811
    folder = repo / "old"
    folder.mkdir()
    (folder / "private").write_text("mine")
    git(repo, "add", "old")
    git(repo, "commit", "-qm", "folder")
    (folder / "private").unlink()
    folder.rmdir()
    folder.write_text("file")
    with pytest.raises(ValueError):
        ship.commit(repo, "replace", ["old"], ["old", "old/private"])
    assert text(repo, "show", "HEAD:old/private") == "mine"


def test_replacing_a_file_with_a_directory_cannot_commit_its_children(gw, repo):  # noqa: F811
    (repo / "a").unlink()
    (repo / "a").mkdir()
    (repo / "a/private").write_text("mine")
    live = gw.create("codex", None, folder=str(repo), hide=["a/private"])
    with pytest.raises(GatewayError):
        cloud_chat.action(gw, live.session.id, "commit", {"message": "delete", "files": ["a"]})
    assert not git(repo, "ls-files", "a/private")


def test_kept_copy_is_read_only(gw, repo):  # noqa: F811
    from pathlib import Path
    live = gw.create("codex", None, folder=str(repo), copy=True)
    (Path(live.session.cloud["cwd"]) / "a").write_text("edit")
    cloud_chat.action(gw, live.session.id, "keep")
    with pytest.raises(GatewayError, match="already kept"):
        cloud_chat.action(gw, live.session.id, "commit", {"message": "later", "files": ["a"]})


def test_pr_does_not_push_unticked_commit_in_copy(gw, repo, pushed):  # noqa: F811
    from pathlib import Path
    live = gw.create("codex", None, folder=str(repo), copy=True)
    cwd = Path(live.session.cloud["cwd"])
    (cwd / "private").write_text("mine")
    git(cwd, "add", "private")
    git(cwd, "commit", "-qm", "mine")
    (cwd / "a").write_text("edit")
    with pytest.raises(GatewayError):
        cloud_chat.action(gw, live.session.id, "pr", {"message": "change", "files": ["a"]})
    assert not git(pushed, "branch", "--list", "vaultone/*")


def test_failed_push_without_commit_does_not_leave_new_branch(repo, pushed):  # noqa: F811
    git(repo, "remote", "set-url", "--push", "origin", str(repo / "missing"))
    with pytest.raises(ValueError):
        ship.pull_request(repo, "change", [], [])
    assert text(repo, "branch", "--list") == "* main"


def test_pr_of_already_committed_copy(gw, repo, pushed):  # noqa: F811
    from pathlib import Path
    live = gw.create("codex", None, folder=str(repo), copy=True)
    (Path(live.session.cloud["cwd"]) / "a").write_text("edit")
    form = {"message": "edit", "files": ["a"]}
    cloud_chat.action(gw, live.session.id, "commit", form)
    did = cloud_chat.action(gw, live.session.id, "pr", form)
    assert text(pushed, "show", did["branch"] + ":a") == "edit"


def test_only_shared_files_can_be_sent_from_changes(gw, repo):  # noqa: F811
    live = gw.create("codex", None, folder=str(repo), see=["a"])
    (repo / "a").write_text("shared")
    (repo / "personal").write_text("outside selection")
    changes = cloud_chat.action(gw, live.session.id, "changes")
    assert "+shared" in changes["diff"] and "outside selection" not in changes["diff"]
    with pytest.raises(GatewayError):
        cloud_chat.action(gw, live.session.id, "commit", {"message": "change", "files": ["personal"]})


def test_failed_checkout_hook_restores_branch(repo, pushed):  # noqa: F811
    hook = repo / ".git/hooks/post-checkout"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (repo / "a").write_text("change")
    with pytest.raises(ValueError):
        ship.pull_request(repo, "change", ["a"], ["a"])
    assert text(repo, "branch", "--list") == "* main"


def test_open_tasks_of_a_project(gw, repo, monkeypatch):  # noqa: F811
    issue = dict(number=3, title="Broken", body="x" * 9000, url="u", author=dict(login="ann"))
    monkeypatch.setattr(ship.shutil, "which", lambda name: name)
    monkeypatch.setattr(ship, "_gh", lambda cwd, *a: json.dumps([issue] if a[0] == "issue" else [dict(issue, number=4, headRefName="fix")]))
    rows = cloud_chat.tasks(gw, str(repo))["tasks"]
    assert [(t["kind"], t["number"], t["branch"]) for t in rows] == [("issue", 3, ""), ("pr", 4, "fix")] and len(rows[0]["body"]) == ship.LOG
    with pytest.raises(GatewayError):
        cloud_chat.tasks(gw, gw.project.home)


def test_an_edit_of_the_same_length_in_the_same_second_is_committed(repo):  # noqa: F811
    def put(words, at):
        (repo / "a").write_text(words)
        os.utime(repo / "a", (at, at))
    at = int(time.time()) - 10
    put("after\n", at)
    ship.commit(repo, "one", ["a"], ["a"])
    os.utime(repo / ".git/index", (at, at))      # the commit ended in the second of the edit
    put("again\n", at)
    ship.commit(repo, "two", ["a"], ["a"])
    assert text(repo, "show", "HEAD:a") == "again"
    with pytest.raises(ValueError, match="nothing to commit|no changes"):
        ship.commit(repo, "three", ["a"], ["a"])


def test_the_first_commit_of_a_new_project(gw, tmp_path):  # noqa: F811
    new = tmp_path / "new"
    new.mkdir()
    git(new, "init", "-q")
    for key, value in (("user.name", "T"), ("user.email", "t@example.com")):
        git(new, "config", key, value)
    (new / "a").write_text("one\n")
    (new / "b").write_text("two\n")
    sid = gw.create("codex", "agent", folder=str(new)).session.id
    assert cloud_chat.action(gw, sid, "changes")["files"] == ["A a", "A b"]
    assert cloud_chat.action(gw, sid, "commit", {"message": "First", "files": ["a"]})["ok"]
    assert text(new, "show", "--format=", "--name-only") == "a" and cloud_chat.action(gw, sid, "changes")["files"] == ["A b"]
    git(new, "checkout", "-q", "--orphan", "empty")
    with pytest.raises(GatewayError, match="with a commit"):
        gw.create("codex", "agent", folder=str(new), copy=True)
