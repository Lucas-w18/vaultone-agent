import io
import shutil
from pathlib import Path

import pytest
from rich.console import Console

from harness.app import Project
from harness.models import Registry
from harness.models.types import ToolCall
from harness.repl import State, handle_command
from harness.screen import Screen
from harness.sessions import Session

REPO = Path(__file__).resolve().parents[1]


class NullClient:
    def __init__(self, cfg):
        self.cfg = cfg
        self.unloaded = False

    def unload(self):
        self.unloaded = True

    def activate(self):
        pass


@pytest.fixture()
def st(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    sk = tmp_path / "skills" / "demo-skill"
    sk.mkdir(parents=True)
    (sk / "SKILL.md").write_text("---\nname: demo-skill\ndescription: demo\n---\nbody")
    p = Project.at(str(tmp_path), models_path=str(REPO / "models.yaml"))
    reg = Registry.load(p.models_path)
    skills = p.skills()
    s = Session.create(p.sessions_dir, "build_model", "SYS")
    return State(p, reg, "build_model", NullClient(reg.get("build_model")), skills, s)


def test_help_and_unknown(st):
    assert "/delegation" in handle_command(st, "/help")
    assert "unknown command" in handle_command(st, "/nope")
    with pytest.raises(SystemExit):
        handle_command(st, "/exit")


def test_model_list_and_switch(st, monkeypatch):
    out = handle_command(st, "/model")
    assert "* build_model" in out and "(disabled)" in out
    assert "cannot switch" in handle_command(st, "/model anthropic_example")
    assert "cannot switch" in handle_command(st, "/model nonexistent")
    old = st.client
    monkeypatch.setattr("harness.models.client.ModelClient.activate", lambda self: None)
    assert "model -> test_model" in handle_command(st, "/model test_model")
    assert st.model == "test_model" and st.session.model == "test_model"
    assert st.replaced is old and not old.unloaded      # another agent may be using it: the next turn unloads it


def test_skills_and_delegation(st):
    assert "demo-skill" in handle_command(st, "/skills") and "trusted" in handle_command(st, "/skills")
    out = handle_command(st, "/delegation")
    assert "NEVER" in out and "bash: *curl *" in out and "BUILT-IN NEVER" in out and "unmatched calls: ASK" in out


def test_resume(st):
    st.session._write({"type": "message", "message": {"role": "user", "content": "earlier task"}})
    assert "earlier task" in handle_command(st, "/resume")
    assert "resumed" in handle_command(st, f"/resume {st.session.id}")
    assert "no session" in handle_command(st, "/resume missing-id")


def test_resume_does_not_copy_last_stop_into_another_session(st):
    from types import SimpleNamespace

    other = Session.create(st.project.sessions_dir, st.model, "SYS")
    st.last = SimpleNamespace(stop_reason="error", reason="older failure")
    handle_command(st, f"/resume {other.id}")
    handle_command(st, "/new")
    assert "older failure" not in Path(st.project.state_path).read_text(encoding="utf8")


def test_models_command_reads_the_home_models_yaml(tmp_path, monkeypatch):
    """`harness models` must resolve models.yaml like Project.at(): the home file wins over the engine default."""
    from harness.cli import models_path
    home = tmp_path / "home"
    home.mkdir()
    (home / "models.yaml").write_text("default: a\nmodels:\n  a: {provider: ollama, model: x, base_url: http://h}\n")
    monkeypatch.delenv("VAULTONE_MODELS", raising=False)
    assert models_path(None, str(home)) == str(home / "models.yaml")
    assert models_path(str(REPO / "models.yaml"), str(home)) == str(REPO / "models.yaml")   # explicit still wins


def test_undo_puts_the_workspace_back(st, tmp_path):
    from types import SimpleNamespace

    from harness.checkpoints import checkpoint
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("before")
    st.dispatcher = SimpleNamespace(workspace=str(ws))
    assert handle_command(st, "/undo") == "nothing to undo"
    checkpoint(str(ws), st.project.home, "edit a")
    (ws / "a.txt").write_text("after")
    (ws / "new.txt").write_text("made by the turn")
    assert handle_command(st, "/undo").startswith("undone")
    assert (ws / "a.txt").read_text() == "before" and not (ws / "new.txt").exists()


# ── the screen ───────────────────────────────────────────────────────────────
def screen(answers=()):
    con = Console(file=io.StringIO(), width=200)
    answers = list(answers)
    con.input = lambda *_: answers.pop(0)
    return Screen(con), con.file


def bash(command):
    return ToolCall("bash", {"command": command})


def test_always_covers_the_same_command_and_nothing_wider():
    s, _ = screen(["a", "n", "n", "n"])
    assert s.approve(bash("git commit -m one"), "ask")
    assert s.approve(bash("git commit -m two"), "ask")              # not asked again
    assert not s.approve(bash("git push"), "ask")
    assert not s.approve(bash("git commit -m x; rm -rf ."), "ask")
    assert not s.approve(ToolCall("write_file", {"path": "a", "content": ""}), "ask")


def test_always_is_never_offered_for_connectors_and_posts():
    s, out = screen(["a", "a"])
    assert not s.approve(ToolCall("mcp__shop__create_checkout", {"total": 5}), "ask")
    assert not s.approve(ToolCall("queue_post", {"text": "hi"}), "ask")
    assert "always" not in out.getvalue() and not s.allowed


def test_streamed_text_is_shown_once():
    s, out = screen()
    s.begin()
    s.on_event("thinking", {"step": 1})
    for t in ("Hel", "lo"):
        s.on_event("delta", {"text": t})
    s.on_event("assistant", {"text": "Hello", "calls": [], "usage": {"input_tokens": 900, "output_tokens": 100}})
    s.end(4000)
    assert out.getvalue().count("Hello") == 1 and "context 25%" in out.getvalue()


def test_new_and_continue(st, tmp_path):
    assert Session.latest(st.project.sessions_dir, st.project.workspace) is None      # another folder's chat
    old = st.session.id
    assert "new chat" in handle_command(st, "/new") and st.session.id != old
    assert Session.latest(st.project.sessions_dir, st.project.workspace) == st.session.id


def test_a_folder_starts_the_chat_there(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("harness.repl.main", lambda args: seen.append(args) or 0)
    from harness import cli
    assert cli.main([str(tmp_path), "--mode", "chat", "--continue"]) == 0
    assert seen[0].workspace == str(tmp_path) and seen[0].mode == "chat" and seen[0].last
    assert cli.main(["--resume", "20261221-x"]) == 0 and seen[1].resume == "20261221-x"


def test_the_chat_runs_commands_as_you_and_agents_stay_in_the_sandbox(st):
    Path(st.project.home, "sandbox.json").write_text('{"user": "agent", "key": "k", "bash": "bash"}')
    assert st.project.dispatcher(st.skills, as_owner=True).sandbox is None
    assert st.project.dispatcher(st.skills).sandbox["user"] == "agent"


def test_always_in_this_chat_ends_with_the_chat(st):
    st.screen = Screen(Console(file=io.StringIO()))
    first = st.session.id
    for line in ("/new", f"/resume {first}"):
        st.screen.allowed.add(("write_file", ""))
        handle_command(st, line)
        assert not st.screen.allowed


def test_a_goal_goes_on_only_in_its_own_folder(st, tmp_path, monkeypatch):
    from harness import repl
    started, said = [], []
    monkeypatch.setattr(repl, "_start_goal", started.append)
    for folder in (str(tmp_path / "elsewhere"), st.project.workspace):
        s = Session.create(st.project.sessions_dir, "build_model", "SYS", workspace=folder)
        assert s.goal.request("Create result.txt", "terminal")[0]
        s.goal.release()
        handle_command(st, f"/resume {s.id}")
        repl._go_on(st, said.append)
        st.session.goal.release()
    assert len(started) == 1 and len(said) == 1 and "elsewhere" in said[0]


def test_two_runs_started_together_both_have_an_undo_point(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from harness.checkpoints import Checkpoints
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("1", encoding="utf-8")
    with ThreadPoolExecutor(4) as pool:
        assert all(pool.map(lambda n: Checkpoints(str(ws), str(tmp_path / "home")).mark(f"before turn: {n}"), range(4)))
