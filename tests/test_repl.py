import shutil
from pathlib import Path

import pytest

from harness.app import Project
from harness.models import Registry
from harness.repl import State, handle_command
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
    assert old.unloaded and st.model == "test_model" and st.session.model == "test_model"


def test_skills_and_delegation(st):
    assert "demo-skill" in handle_command(st, "/skills") and "trusted" in handle_command(st, "/skills")
    out = handle_command(st, "/delegation")
    assert "NEVER" in out and "bash: *curl *" in out and "BUILT-IN NEVER" in out and "unmatched calls: ASK" in out


def test_resume(st):
    st.session._write({"type": "message", "message": {"role": "user", "content": "earlier task"}})
    assert "earlier task" in handle_command(st, "/resume")
    assert "resumed" in handle_command(st, f"/resume {st.session.id}")
    assert "no session" in handle_command(st, "/resume missing-id")


def test_models_command_reads_the_home_models_yaml(tmp_path, monkeypatch):
    """`harness models` must resolve models.yaml like Project.at(): the home file wins over the engine default."""
    from harness.cli import models_path
    home = tmp_path / "home"
    home.mkdir()
    (home / "models.yaml").write_text("default: a\nmodels:\n  a: {provider: ollama, model: x, base_url: http://h}\n")
    monkeypatch.delenv("VAULTONE_MODELS", raising=False)
    assert models_path(None, str(home)) == str(home / "models.yaml")
    assert models_path(str(REPO / "models.yaml"), str(home)) == str(REPO / "models.yaml")   # explicit still wins
