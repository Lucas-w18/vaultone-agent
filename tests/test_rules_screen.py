"""The phone's rules screen: plain words in front of DELEGATION.md, which stays the one source."""
import pytest

from delegation import Gate
from harness.gateway import rules

TEXT = """# Rules
## Do
<!-- safe -->
- read_file: **
- list_dir: **
- glob: **
- grep: **

## Ask
<!-- changes things -->
- write_file: **
- edit_file: **
- bash: *

## Never
<!-- secrets -->
- read_file: **/.env
- bash: *rm -rf ~*
"""


@pytest.fixture
def home(tmp_path):
    (tmp_path / "DELEGATION.md").write_text(TEXT, encoding="utf-8")
    return str(tmp_path)


def _states(v):
    return {t["label"]: t["state"] for t in v["things"]}


def test_a_tap_changes_what_the_gate_decides(home, tmp_path):
    gate = Gate(rules_path=str(tmp_path / "DELEGATION.md"), workspace=str(tmp_path / "ws"))
    assert _states(rules.view(home))["Run commands on the PC"] == "ask" and gate.decide("bash", {"command": "ls"}).decision == "ask"
    v = rules.change(home, "Run commands on the PC", "do")
    assert _states(v)["Run commands on the PC"] == "do" and gate.decide("bash", {"command": "ls"}).decision == "do"
    assert gate.decide("bash", {"command": "rm -rf ~/x"}).decision == "never" and v["never"] == 2      # the narrow walls stay
    rules.change(home, "Run commands on the PC", "never")
    assert gate.decide("bash", {"command": "ls"}).decision == "never"


def test_a_change_moves_one_rule_and_leaves_the_file_as_it_was(home, tmp_path):
    rules.change(home, "Write and change files", "do")
    now = (tmp_path / "DELEGATION.md").read_text(encoding="utf-8")
    assert "- grep: **\n- write_file: **\n- edit_file: **\n\n## Ask\n<!-- changes things -->\n- bash: *" in now
    rules.change(home, "Write and change files", "ask")
    back = (tmp_path / "DELEGATION.md").read_text(encoding="utf-8")
    assert sorted(back.split("\n")) == sorted(TEXT.split("\n")) and (tmp_path / "DELEGATION.md.bak").read_text(encoding="utf-8") == now


def test_only_known_things_can_be_set(home, tmp_path):
    for label, to in (("Read files", "maybe"), ("bash", "do")):
        with pytest.raises(ValueError):
            rules.change(home, label, to)
    assert (tmp_path / "DELEGATION.md").read_text(encoding="utf-8") == TEXT


def test_a_hugging_face_token_is_saved_only_when_it_works(tmp_path, monkeypatch):
    import types

    import httpx

    from harness.gateway.core import Gateway, GatewayError
    monkeypatch.setenv("HF_TOKEN", "")
    gw = types.SimpleNamespace(project=types.SimpleNamespace(home=str(tmp_path)))
    reply = [httpx.Response(401), httpx.Response(200, json={"name": "me"})]
    monkeypatch.setattr(httpx, "get", lambda *a, **k: reply.pop(0))
    good = {"token": "hf_" + "a" * 30}
    for form in ({"token": "sk-123"}, good):                       # not one of theirs; refused by them
        with pytest.raises(GatewayError):
            Gateway.connect_huggingface(gw, form)
    assert not (tmp_path / ".env").exists()
    assert Gateway.connect_huggingface(gw, good) == {"connected": "me"}
    assert "HF_TOKEN=hf_" in (tmp_path / ".env").read_text(encoding="utf-8")
