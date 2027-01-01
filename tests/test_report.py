"""What a person pastes into an issue helps, and tells nothing about them."""
import os
from pathlib import Path

from harness import doctor, engine, pick, report


def test_private_things_are_taken_out(monkeypatch):
    monkeypatch.setattr(report.getpass, "getuser", lambda: "marguerite")
    monkeypatch.setattr(report.platform, "node", lambda: "BLUE-TOWER")
    home = os.path.join(os.path.expanduser("~"), "secret-place")
    dirty = (f"{home}\\x.gguf in {os.path.expanduser('~')}/Documents by Marguerite on blue-tower, me" "@mail.example, 100.101.102.103, box.tail1.ts" ".net, "
             "sk-or-v1-abcdef123456, Bearer abcdefgh1234, api_key=verysecret99, " + "a1" * 30)
    got = report.clean(dirty + " at 127.0.0.1:8090", home)
    for gone in ("secret-place", os.path.expanduser("~"), "arguerite", "blue-tower", "mail.example", "100.101", "tail1", "abcdef", "verysecret", "a1a1"):
        assert gone not in got
    assert "127.0.0.1:8090" in got and "x.gguf" in got


def test_the_report_names_the_facts_but_not_agents_and_connectors(tmp_path, monkeypatch):
    home = str(tmp_path)
    Path(home, "models.yaml").write_text("default: main\nmodels:\n  main: {provider: openai, model: big-one, base_url: 'https://llm.my-firm.example/v1', context_length: 1000}\n")
    engine._save(home, exe=os.path.join(home, "engine", "llama", "b99", "llama-server"))
    Path(home, "engine", "server.log").write_text("all fine\n0.00.233.998 E error: out of memory while loading\n")
    monkeypatch.setattr(pick, "look", lambda: pick.PC("a card", 8, 16, 100, 8))
    monkeypatch.setattr(doctor, "run", lambda h, m: [doctor.Check("agents", "ok", "@divorce-lawyer"), doctor.Check("mcp.json", "warn", "my-bank"), doctor.Check("GPU", "ok", "a card")])
    said = []
    assert report.show(home, os.path.join(home, "models.yaml"), say=said.append) == 0
    got = "\n".join(said)
    assert "big-one (elsewhere" in got and "llama.cpp b99" in got and "\nE error: out of memory" in got and "all fine" not in got and "Nothing was sent" in got
    assert not [x for x in ("divorce", "my-bank", "my-firm", home) if x in got]


def test_an_error_of_the_app_is_kept_and_told_without_its_words(tmp_path):
    for _ in range(2):
        try:
            report.clean(None)
        except Exception:
            report.keep_error(str(tmp_path), "POST /api/x")
    try:
        raise ValueError("what somebody wrote in a chat")
    except ValueError:
        report.keep_error(str(tmp_path), "POST /api/y")
    assert "what somebody wrote" in (tmp_path / "errors.log").read_text(encoding="utf-8")
    told = report._errors(str(tmp_path))
    assert len(told) == 2 and "report.py:" in told[0] and not any("somebody" in t for t in told)
