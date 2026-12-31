"""harness setup / harness permissions: anyone can set it up, and the permission rules are the user's to change."""
import json
import os
from pathlib import Path

import httpx
import pytest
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
    doc = yaml.safe_load(Path(os.path.join(home, "models.yaml")).read_text(encoding="utf-8"))
    cfg = ModelConfig.from_dict(doc["default"], doc["models"][doc["default"]])
    assert (cfg.provider, cfg.model, cfg.api_key_env) == ("openai", "gpt-5", "OPENAI_API_KEY")
    su.load_keys(home)
    assert os.environ["OPENAI_API_KEY"] == "sk-test"
    assert "I sell candles." in Path(os.path.join(home, "USER.md")).read_text(encoding="utf-8")
    assert su.workspace_for(home) == str(folder)
    assert _gate(home).decide("read_file", {"path": os.path.join(home, ".env")}).decision == "never"


def test_a_local_openai_compatible_server_needs_no_key(tmp_path):
    home = str(tmp_path / "home")
    su.setup(home, {"provider": "openai", "model": "local", "base_url": "http://localhost:8080/v1", "yes": True},
             say=lambda *_: None)
    doc = yaml.safe_load(Path(os.path.join(home, "models.yaml")).read_text(encoding="utf-8"))
    assert doc["models"]["main"]["api_key_env"] is None


def test_headless_run_without_a_task_says_how_to_give_one(tmp_path, capsys, monkeypatch):
    import io

    from harness import cli
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main(["--home", str(tmp_path / "h"), "run", "-"]) == 2
    assert "give a task" in capsys.readouterr().err


def test_headless_run_says_which_asks_it_denied(tmp_path, capsys, monkeypatch):
    import httpx

    from harness import cli
    from harness.app import Project
    from harness.models import ModelClient, ModelConfig
    replies = iter([{"message": {"role": "assistant", "content": "", "tool_calls": [
                        {"function": {"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}}]}},
                    {"message": {"role": "assistant", "content": "I could not write it."}}])
    http = httpx.Client(transport=httpx.MockTransport(   # only chat calls take a scripted reply
        lambda req: httpx.Response(200, json=next(replies) if req.url.path == "/api/chat" else {})))
    client = ModelClient(ModelConfig(name="m", provider="ollama", model="x", base_url="http://h",
                                     native_tools=True), http=http)
    monkeypatch.setattr(Project, "client", lambda self, name=None: client)
    home, ws = tmp_path / "h", tmp_path / "ws"
    ws.mkdir()
    assert cli.main(["--home", str(home), "--workspace", str(ws), "init"]) == 0
    assert cli.main(["--home", str(home), "--workspace", str(ws), "run", "write a.txt"]) == 0
    out = capsys.readouterr()
    assert "I could not write it." in out.out and "write_file" in out.err and "--yes" in out.err
    assert not (ws / "a.txt").exists()


def test_the_phone_step_waits_for_tailscale_and_then_gives_the_address():
    said, found = [], iter([(None, None), ("100.64.0.7", None)])
    url = su.app_on_phone(lambda _p: "", said.append, find=lambda: next(found))
    assert url == "http://100.64.0.7:8765/" and "tailscale.com/download" in said[0] and url in said[-1]
    assert su.app_on_phone(lambda _p: "s", said.append, find=lambda: (None, None)) is None


def test_the_phone_question_leads_to_what_was_chosen(monkeypatch):
    went = []
    monkeypatch.setattr(su, "app_on_phone", lambda *_: went.append("app"))
    monkeypatch.setattr(su, "telegram", lambda *_: went.append("telegram"))
    for typed, want in (("", []), ("2", ["app"]), ("3", ["telegram"]), ("4", ["app", "telegram"])):
        went.clear()
        su.phone("home", lambda _p, default="", typed=typed: typed or default, lambda _s: None)
        assert went == want


def _bot(updates, asked):
    def handler(req):
        asked.append(req.url)
        if req.url.path.endswith("getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "my_bot"}})
        return httpx.Response(200, json={"ok": True, "result": updates.pop(0) if updates else []})
    return httpx.Client(transport=httpx.MockTransport(handler))


def _from(update, chat, name, kind="private"):
    return {"update_id": update, "message": {"text": "hi", "chat": {"id": chat, "first_name": name, "type": kind}}}


def test_telegram_is_connected_to_the_person_who_says_it_is_them(tmp_path):
    (tmp_path / "notify.json").write_text('{"digest": "18:30"}', encoding="utf-8")
    said, asked = [], []
    http = _bot([[], [_from(4, 5, "A group", "group"), _from(5, 6, "Stranger")], [_from(6, 7, "Me")]], asked)
    answers = iter(["", "n", "", "y"])                                     # look again; not me; look again; me
    assert su.telegram(str(tmp_path), lambda _p: next(answers), said.append, ask=lambda _p: "1:SECRET", http=http) == "my_bot"
    assert json.loads((tmp_path / "notify.json").read_text(encoding="utf-8")) == {"digest": "18:30", "telegram": {"bot_token": "1:SECRET", "chat_id": "7"}}
    assert asked[-1].params["offset"] == "7"                               # the hello is not a task for the agent
    assert not any("SECRET" in s for s in said) and not list(tmp_path.glob("*.bak"))


def test_a_wrong_telegram_token_is_said_without_showing_it(tmp_path):
    said = []
    for http in (httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"ok": False, "description": "Unauthorized"}))),
                 httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError(str(r.url)))))):
        assert su.telegram(str(tmp_path), lambda _p: "", said.append, ask=lambda _p: "1:SECRET", http=http) is None
    assert "Unauthorized" in said[1] and "ConnectError" in said[3] and not any("SECRET" in s for s in said)
    assert not (tmp_path / "notify.json").exists()


def test_a_space_in_a_file_name_makes_another_rule():
    text = "## Do\n- read_file: **\n## Never\n- read_file: work notes.txt\n"
    assert "## Never\n- read_file: work notes.txt" in su.set_rule(text, "read_file", "worknotes.txt", "do")
    assert "work notes.txt" not in su.set_rule(text, "read_file", "work notes.txt", "ask").split("## Never")[1].split("## Ask")[0]


def test_a_stricter_preset_takes_the_wider_ones_back_and_keeps_your_own_rules():
    text = "## Do\n- bash: git status\n## Ask\n- bash: rm *\n## Never\n- read_file: x\n"
    wide = su.preset(text, "autonomous")
    back = su.preset(wide, "cautious")
    assert "- *: *" in wide and "- *: *" not in back and "- write_file: **" not in su.preset(su.preset(text, "balanced"), "cautious")
    assert all(r in back for r in ("- bash: git status", "- bash: rm *", "- read_file: x"))


def test_connectors_are_not_written_over_a_file_with_a_mistake_in_it(tmp_path):
    from harness import bring
    broken = '{"mcpServers": {"existing": {"command": "old"}},}'
    (tmp_path / "mcp.json").write_text(broken, encoding="utf-8")
    said = []
    bring.take(str(tmp_path), bring.Found(connectors={"added": ("Cursor", {"command": "new"})}), said.append)
    assert (tmp_path / "mcp.json").read_text(encoding="utf-8") == broken and "can't be read" in said[0]


def test_the_model_can_be_named_before_or_after_the_command():
    from harness import cli
    for argv in (["--model", "m", "run", "hi"], ["run", "--model", "m", "hi"]):
        assert cli._parser().parse_args(argv).model == "m"
    assert cli._parser().parse_args(["run", "hi"]).model is None


def _first_start(tmp_path, monkeypatch, typed, model_answers=True):
    """`vaultone` on an empty PC with a key for a cloud model: what was asked, what was said, what the chat was given."""
    from types import SimpleNamespace

    from harness import cli, repl
    asked, said, chat = [], [], []
    typed = iter(typed)

    def ask(prompt):
        asked.append(prompt)
        return next(typed)
    real = su.setup
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setattr(su, "answers", lambda _home: "" if model_answers else "the API key was not accepted")
    monkeypatch.setattr(su, "setup", lambda home, opts: real(home, opts, ask, said.append))
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(repl, "main", lambda args: chat.append(args) or 0)
    assert cli.main(["--home", str(tmp_path / "home")]) == 0
    return asked, "\n".join(said), chat[0]


def test_the_first_start_ends_in_a_job_and_not_in_an_empty_prompt(tmp_path, monkeypatch):
    (tmp_path / "work").mkdir()
    asked, said, args = _first_start(tmp_path, monkeypatch, ["3", "", "", "", "", str(tmp_path / "nowhere"), f'"{tmp_path / "work"}"'])
    assert args.workspace == str((tmp_path / "work").resolve()) and args.first == su.FIRST
    assert "go to api.openai.com" in said and "There is no folder" in said and "4. Reach it" not in said


@pytest.mark.parametrize(("typed", "works"), [(["3", "", "", "", "2"], True), (["3", "", "", "", "", "."], False)])
def test_no_first_job_when_nobody_wants_one_or_the_model_is_silent(tmp_path, monkeypatch, typed, works):
    assert not getattr(_first_start(tmp_path, monkeypatch, typed, works)[2], "first", "")


def test_every_question_comes_before_the_download_and_the_folder_is_glanced_at_without_a_model(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    for i in range(5):
        (work / f"list {i}.csv").write_text("the same")
    order = []
    monkeypatch.setattr(su, "_local_model", lambda *_: ("llamacpp", "m", "http://127.0.0.1:1/v1", lambda: order.append("download")))
    monkeypatch.setattr(su, "answers", lambda _home: order.append("model tried") or "")
    typed = iter(["1", "", "I bake", "", str(work)])

    def ask(prompt):
        order.append("question")
        return next(typed)
    opts = {"first": True}
    assert su.setup(str(tmp_path / "home"), opts, ask, order.append) == 0 and opts["job"] == (str(work.resolve()), su.FIRST)
    first = next(i for i, x in enumerate(order) if "At first glance" in x)
    assert "5 files" in order[first] and "The same file more than once" in order[first] and max(map(len, order[first].splitlines()[3:])) < 112      # below the path
    assert first < order.index("download") < order.index("model tried") and "question" not in order[order.index("download"):]


def test_the_first_job_is_said_once_and_then_the_person_types(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness import repl
    turns, prompts = [], iter(["hello"])

    def prompt(_):
        try:
            return next(prompts)
        except StopIteration:
            raise EOFError from None
    home = _home(tmp_path)
    su.write_models(home, su.model_entry("openai", "m", "http://localhost:1/v1"))
    monkeypatch.setattr("prompt_toolkit.PromptSession", lambda **_: SimpleNamespace(prompt=prompt))
    monkeypatch.setattr(repl, "_turn", lambda st, line: turns.append(line) or SimpleNamespace(stop_reason="done", reason="", text=""))
    args = SimpleNamespace(home=home, workspace=str(tmp_path), models=None, model=None, step_cap=None, resume=None, last=False, mode="agent", first="look around")
    assert repl.main(args) == 0 and turns == ["look around", "hello"]
