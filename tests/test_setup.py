"""harness setup / harness permissions: anyone can set it up, and the permission rules are the user's to change."""
import os

import yaml

from delegation.gate import Gate
from harness import setup as su
from harness.init import init_home
from harness.models.types import ModelConfig


def _home(tmp_path):
    home = str(tmp_path / "home")
    init_home(home)
    return home


def _gate(home):
    os.makedirs(os.path.join(home, "workspace"), exist_ok=True)
    return Gate(rules_path=os.path.join(home, "DELEGATION.md"), workspace=os.path.join(home, "workspace"))


def test_a_rule_the_user_moves_changes_what_the_gate_decides(tmp_path):
    home = _home(tmp_path)
    assert _gate(home).decide("bash", {"command": "git status"}).decision == "ask"
    assert su.permissions(home, ["set", "bash", "*", "do"], say=lambda *_: None) == 0
    assert _gate(home).decide("bash", {"command": "git status"}).decision == "do"
    su.permissions(home, ["set", "bash", "rm *", "ask"], say=lambda *_: None)    # the strictest match wins
    assert _gate(home).decide("bash", {"command": "rm -rf x"}).decision == "ask"
    assert _gate(home).decide("bash", {"command": "git status"}).decision == "do"
    su.permissions(home, ["set", "web_fetch", "*", "never"], say=lambda *_: None)
    assert _gate(home).decide("web_fetch", {"url": "https://example.com"}).decision == "never"
    assert os.path.exists(os.path.join(home, "DELEGATION.md.bak"))


def test_presets_loosen_asks_but_never_the_never_list_or_the_built_in_protections(tmp_path):
    home = _home(tmp_path)
    su.permissions(home, ["preset", "balanced"], say=lambda *_: None)
    g = _gate(home)
    assert g.decide("write_file", {"path": "notes.md"}).decision == "do"
    assert g.decide("bash", {"command": "ls"}).decision == "ask"
    su.permissions(home, ["preset", "autonomous"], say=lambda *_: None)
    g = _gate(home)
    assert g.decide("bash", {"command": "ls"}).decision == "do"
    assert g.decide("read_file", {"path": ".env"}).decision == "never"
    assert g.decide("write_file", {"path": os.path.join(home, "DELEGATION.md")}).decision == "never"


def test_setup_with_defaults_and_a_cloud_model_gives_a_working_home(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    home = str(tmp_path / "home")
    folder = tmp_path / "project"
    folder.mkdir()
    assert su.setup(home, {"provider": "openai", "model": "gpt-5", "api_key": "sk-test", "yes": True,
                           "permissions": "balanced", "about": "I sell candles.", "folder": str(folder)},
                    say=lambda *_: None) == 0
    doc = yaml.safe_load(open(os.path.join(home, "models.yaml"), encoding="utf-8"))
    cfg = ModelConfig.from_dict(doc["default"], doc["models"][doc["default"]])
    assert (cfg.provider, cfg.model, cfg.api_key_env) == ("openai", "gpt-5", "OPENAI_API_KEY")
    su.load_keys(home)
    assert os.environ["OPENAI_API_KEY"] == "sk-test"
    assert "I sell candles." in open(os.path.join(home, "USER.md"), encoding="utf-8").read()
    assert su.workspace_for(home) == str(folder)
    assert _gate(home).decide("read_file", {"path": os.path.join(home, ".env")}).decision == "never"


def test_a_local_openai_compatible_server_needs_no_key(tmp_path):
    home = str(tmp_path / "home")
    su.setup(home, {"provider": "openai", "model": "local", "base_url": "http://localhost:8080/v1", "yes": True},
             say=lambda *_: None)
    doc = yaml.safe_load(open(os.path.join(home, "models.yaml"), encoding="utf-8"))
    assert doc["models"]["main"]["api_key_env"] is None


def test_headless_run_without_a_task_says_how_to_give_one(tmp_path, capsys, monkeypatch):
    import io

    from harness import cli
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main(["--home", str(tmp_path / "h"), "run", "-"]) == 2
    assert "give a task" in capsys.readouterr().err
