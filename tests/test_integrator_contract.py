"""P0b integrator contract: docs/INTEGRATOR.md, examples/reference_adapter.py
and harness/cli.py cmd_run.

No model, network or GPU: cmd_run is driven with a scripted ModelClient
exactly as test_setup.py does, and the adapter is driven with a fake
executable (a python -c stub written to tmp_path). The point is to pin
the contract, not the model: if the CLI stops printing `v`, stops
keeping the denial note on stderr, or starts exiting 1 for a blocked
turn, these tests fail before a listing integrator notices.
"""
import importlib.util
import json
import os
import sys

import httpx
import pytest

from harness import cli
from harness.app import Project
from harness.models import ModelClient, ModelConfig

_ADAPTER = importlib.util.spec_from_file_location("reference_adapter", "examples/reference_adapter.py")
adapter = importlib.util.module_from_spec(_ADAPTER)
sys.modules["reference_adapter"] = adapter
_ADAPTER.loader.exec_module(adapter)


def _client_factory(replies):
    """ModelClient answering from a queue of /api/chat payloads (ollama)."""
    http = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json=next(replies) if req.url.path == "/api/chat" else {})))
    client = ModelClient(ModelConfig(name="m", provider="ollama", model="x", base_url="http://h",
                                     native_tools=True), http=http)
    return lambda self, name=None: client


def _setup(monkeypatch, tmp_path, replies):
    home, ws = tmp_path / "h", tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    assert cli.main(["--home", str(home), "--workspace", str(ws), "init"]) == 0
    monkeypatch.setattr(Project, "client", _client_factory(iter(replies)))
    return home, ws


def test_json_result_carries_v1_contract_fields(monkeypatch, tmp_path, capsys):
    home, ws = _setup(monkeypatch, tmp_path, [{"message": {"role": "assistant", "content": "hello back"}}])
    capsys.readouterr()  # drop init output
    assert cli.main(["--home", str(home), "--workspace", str(ws), "run", "--json", "say hello"]) == 0
    out = capsys.readouterr().out.strip()
    result = json.loads(out)  # exactly one JSON object on stdout
    assert result["v"] == 1
    assert result["text"] == "hello back"
    assert result["stop_reason"] == "done"
    assert result["reason"] == ""
    assert result["model"] == "m"
    assert os.path.realpath(result["workspace"]) == os.path.realpath(str(ws))
    adapter.validate_result(result)


def test_empty_task_exits_2_without_json(monkeypatch, tmp_path, capsys):
    import io
    home, ws = tmp_path / "h", tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main(["--home", str(home), "--workspace", str(ws), "run", "--json", "-"]) == 2
    assert "give a task" in capsys.readouterr().err


def test_denied_ask_keeps_json_on_stdout_and_note_on_stderr(monkeypatch, tmp_path, capsys):
    replies = [
        {"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}}]}},
        {"message": {"role": "assistant", "content": "could not write it"}},
    ]
    home, ws = _setup(monkeypatch, tmp_path, replies)
    capsys.readouterr()
    assert cli.main(["--home", str(home), "--workspace", str(ws), "run", "--json", "write a.txt"]) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out.strip())  # stdout stays parseable
    assert result["text"] == "could not write it" and result["stop_reason"] == "blocked"
    assert "write_file" in captured.err and "--yes" in captured.err
    assert not (ws / "a.txt").exists()


def test_blocked_turn_exits_0_but_json_says_blocked(monkeypatch, tmp_path, capsys):
    # Three refused Asks in a row -> loop returns blocked, exit still 0.
    call = {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}}]}}
    replies = [dict(call) for _ in range(3)] + [
        {"message": {"role": "assistant", "content": "could not write it"}}]
    home, ws = _setup(monkeypatch, tmp_path, replies)
    capsys.readouterr()
    assert cli.main(["--home", str(home), "--workspace", str(ws), "run", "--json", "write a.txt"]) == 0
    result = json.loads(capsys.readouterr().out.strip())
    assert result["stop_reason"] == "blocked"
    assert result["reason"]  # carries the last refusal


# ── reference adapter, against a fake executable ──────────────────────────────

def _run_adapter(monkeypatch, tmp_path, payload, exit_code=0, stderr=""):
    """Run adapter.run_task with a stub executable that prints payload."""
    stub = tmp_path / "stub.py"
    stub.write_text(
        "import json, sys\n"
        f"print(json.dumps({payload!r}))\n"
        f"print({stderr!r}, file=sys.stderr)\n"
        f"sys.exit({exit_code})\n", encoding="utf-8")
    # run_task calls [executable, ...] directly, so point it at a python
    # script through sys.executable by patching subprocess.run.
    import subprocess as sp
    real_run = sp.run

    def fake_run(argv, **kw):
        return real_run([sys.executable, str(stub), *argv[1:]], **kw)

    monkeypatch.setattr(sp, "run", fake_run)
    return adapter.run_task("do a thing", home=str(tmp_path), workspace=str(tmp_path))


_GOOD = {"v": 1, "text": "done it", "stop_reason": "done", "reason": "", "model": "m",
         "workspace": "/ws"}


def test_adapter_accepts_v1_result_and_maps_exit_codes(tmp_path, monkeypatch):
    assert _run_adapter(monkeypatch, tmp_path, _GOOD) == _GOOD
    assert adapter.exit_code_for(_GOOD) == 0
    for reason in ("blocked", "step_cap"):
        assert adapter.exit_code_for({**_GOOD, "stop_reason": reason}) == 0
    assert adapter.exit_code_for({**_GOOD, "stop_reason": "error"}) == 1


@pytest.mark.parametrize("bad", [
    None, "done", [], {**_GOOD, "v": 2}, {**_GOOD, "stop_reason": "cancelled"},
    {k: v for k, v in _GOOD.items() if k != "workspace"}, {**_GOOD, "text": 42},
])
def test_adapter_rejects_out_of_contract_results(bad):
    with pytest.raises(adapter.ContractError):
        adapter.validate_result(bad)


def test_adapter_tolerates_extra_fields(tmp_path, monkeypatch):
    assert _run_adapter(monkeypatch, tmp_path, {**_GOOD, "steps": 3})["steps"] == 3
