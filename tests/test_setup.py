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


def test_with_claude_code_there_is_one_question_and_then_the_app(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness import cli
    monkeypatch.setattr(su, "_apps", lambda: ["Claude Code"])
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    asked, opened, real, home = [], [], su.setup, str(tmp_path / "home")
    monkeypatch.setattr(su, "setup", lambda h, opts: real(h, opts, lambda p: asked.append(p) or "", lambda _: None))
    monkeypatch.setattr(cli, "cmd_serve", lambda args: opened.append((args.cmd, args.home, args.port)) or 0)
    assert cli.main(["--home", home]) == 0 and len(asked) == 1 and opened == [("app", home, 8765)]
    assert cli.main(["--home", home]) == 0 and len(asked) == 1 and len(opened) == 2          # the next start goes straight in
    assert _gate(home).decide("read_file", {"path": "a"}).decision == "do" and _gate(home).decide("write_file", {"path": "a"}).decision == "ask"
    su.write_models(home, su.model_entry("openai", "m", "http://localhost:1/v1"))
    assert not su.only_apps(home)
    assert real(home, {}, lambda _: "", lambda _: None) == 0 and not su.only_apps(home)      # a model that is there stays


def test_the_app_opens_logged_in(tmp_path, monkeypatch, capsys):
    import webbrowser

    from harness import cli
    from harness.gateway import pair
    home, links = str(tmp_path), []
    monkeypatch.setattr(webbrowser, "open", lambda link: links.append(link) or True)
    assert not cli._open_app(home)
    with pair.listening(home, ["127.0.0.1"], 8999):
        assert cli._open_app(home)
    url, _, code = links[0].partition("#pair=")
    assert url == "http://127.0.0.1:8999/" and code not in capsys.readouterr().out
    assert pair.redeem(home, code) and not pair.redeem(home, code)


def test_a_taken_port_is_no_wall_of_errors(tmp_path, monkeypatch, capsys):
    import socket

    from harness import cli
    from harness.gateway import server
    home, ports = _home(tmp_path), []
    monkeypatch.setattr(server, "serve", lambda project, port, binds, names, **_: ports.append(port) or 0)
    monkeypatch.setattr(cli, "_start_scheduled_agents", lambda *_: None)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert cli.main(["--home", home, "serve", "--no-tailscale", "--port", str(port)]) == 1 and not ports
        assert f"Port {port} is taken" in capsys.readouterr().out
        assert cli.main(["--home", home, "app", "--no-tailscale", "--port", str(port)]) == 0 and ports[0] > port


def test_setup_lists_the_ollama_it_found_after_install(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(su, "_ollama", lambda: "new-install/ollama")

    def run(cmd, **kw):
        if cmd != ["new-install/ollama", "list"]:
            raise FileNotFoundError
        return SimpleNamespace(stdout="NAME ID SIZE\nlocal:latest abc 1GB\n")

    monkeypatch.setattr(su.subprocess, "run", run)
    assert su.ollama_models() == ["local:latest"]


def test_setup_llamacpp_without_model(tmp_path):
    home = _home(tmp_path)
    assert su.setup(home, {"yes": True, "provider": "llamacpp"}) == 0
    assert yaml.safe_load(Path(home, "models.yaml").read_text())["models"]["main"]["model"]


def test_setup_preserves_other_models_and_roles(tmp_path):
    home = _home(tmp_path)
    path = Path(home, "models.yaml")
    other = su.model_entry("ollama", "small")
    path.write_text(yaml.safe_dump({"default": "second", "models": {"second": other}, "roles": {"fast": "second"}}))
    su.setup(home, {"yes": True, "provider": "ollama", "model": "new"})
    doc = yaml.safe_load(path.read_text())
    assert doc["models"]["second"] == other and doc["roles"]["fast"] == "second"
    assert doc["models"][doc["default"]]["model"] == "new"


def test_choosing_an_app_again_keeps_permissions(tmp_path, monkeypatch):
    home = _home(tmp_path)
    su.setup(home, {"yes": True, "provider": "ollama", "model": "m", "permissions": "balanced"})
    monkeypatch.setattr(su, "_apps", lambda: ["Codex"])
    su.setup(home, {}, lambda _: "")
    assert _gate(home).decide("write_file", {"path": "a"}).decision == "do"


def test_first_job_keeps_a_literal_apostrophe(tmp_path, monkeypatch):
    folder = tmp_path / "Müller 'Test'"
    folder.mkdir()
    monkeypatch.setattr(su, "glance", lambda _: "")
    assert su.first_job(lambda p, d: "1" if p == "Number" else str(folder), print) == (str(folder.resolve()), su.FIRST)


def test_cli_reports_unwritable_home(tmp_path, capsys):
    from harness import cli
    path = tmp_path / "not a folder"
    path.touch()
    assert cli.main(["--home", str(path), "init"]) == 1
    assert path.name in capsys.readouterr().err


def test_cli_reports_empty_models(tmp_path, capsys):
    from harness import cli
    home = _home(tmp_path)
    Path(home, "models.yaml").touch()
    assert cli.main(["--home", home]) == 1
    assert "vaultone setup" in capsys.readouterr().out


def test_bad_server_address_stops_before_first_job(tmp_path, monkeypatch):
    monkeypatch.setattr(su.pick, "servers", list)
    answers = iter(["5", "https://example.invalid:port/v1", "", "", "", "", "2"])
    monkeypatch.setattr(su, "answers", lambda _: "invalid")
    said = []
    assert su.setup(_home(tmp_path), {"first": True}, lambda _: next(answers), said.append) == 2
    assert "address" in said[-1].lower()


def test_custom_server_does_not_get_the_openai_key(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    home = _home(tmp_path)
    su.setup(home, {"yes": True, "provider": "openai", "model": "local", "base_url": "http://[::1]:8080/v1"})
    assert yaml.safe_load(Path(home, "models.yaml").read_text())["models"]["main"]["api_key_env"] is None


def test_cli_rejects_out_of_range_port(tmp_path):
    from harness import cli
    assert cli.main(["--home", _home(tmp_path), "serve", "--no-tailscale", "--port", "65536"]) == 2


@pytest.mark.parametrize("failure", ["offline", "archive"])
def test_failed_download_keeps_working_model(tmp_path, monkeypatch, failure):
    import zipfile
    home = _home(tmp_path)
    su.permissions(home, ["preset", "balanced"])
    path = Path(su.write_models(home, su.model_entry("ollama", "old")))
    monkeypatch.setattr(su, "ollama_models", list)
    monkeypatch.setattr(su, "_ollama", lambda: None)
    monkeypatch.setattr(su.pick, "look", su.pick.PC)
    monkeypatch.setattr(su.pick.Live, "best", lambda *_: [su.pick.Pick("a", "a", "q", [], 1, "")])
    monkeypatch.setattr(su.engine, "_free", lambda _: True)
    monkeypatch.setattr(su.engine, "running", lambda _: False)
    monkeypatch.setattr(su.pick, "taken", lambda: 0)
    monkeypatch.setattr(su, "answers", lambda _: "no model")

    def offline(*args):
        if failure == "archive":
            raise zipfile.BadZipFile("bad zip")
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(su.engine, "install", offline)
    typed = iter(["1", "", "", "", "2"])
    assert su.setup(home, {"first": True}, lambda _: next(typed)) == 1
    assert yaml.safe_load(path.read_text())["models"]["main"]["model"] == "old"
    assert _gate(home).decide("write_file", {"path": "a"}).decision == "do"


def test_setup_does_not_truncate_settings_on_disk_full(tmp_path, monkeypatch):
    path = tmp_path / "models.yaml"
    path.write_text("original")
    real = open

    def full(file, mode, **kw):
        f = real(file, mode, **kw)
        if mode == "w":
            def fail(text):
                raise OSError("disk full")
            f.write = fail
        return f
    monkeypatch.setattr("builtins.open", full)
    with pytest.raises(OSError):
        su._write(str(path), "replacement")
    assert path.read_text() == "original"


def test_private_settings_are_created_owner_only(tmp_path, monkeypatch):
    modes = []
    real = os.open

    def record(path, flags, mode=0o777):
        modes.append(mode)
        return real(path, flags, mode)
    monkeypatch.setattr(os, "open", record)
    su.save_key(str(tmp_path), "EMPTY", "")
    assert modes == [0o600]


def test_rejected_key_is_not_echoed(tmp_path, monkeypatch):
    home = _home(tmp_path)
    su.write_models(home, su.model_entry("openai", "m"))
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: httpx.Response(401, text="refused placeholder"))
    error = su.answers(home)
    assert "401" in error and "placeholder" not in error


def test_custom_server_never_inherits_provider_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    assert su._ask_key(str(tmp_path), "openai", "https://example.invalid/v1", {}, True, None) is None


def test_alternate_anthropic_host_never_inherits_provider_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder")
    assert su._ask_key(str(tmp_path), "anthropic", "https://example.invalid", {}, True, None) is None


def test_setup_identifies_nonlocal_host_before_folder_job(tmp_path, monkeypatch):
    monkeypatch.setattr(su.pick, "servers", list)
    monkeypatch.setattr(su, "answers", lambda _: "offline")
    typed = iter(["5", "http://localhost.example.invalid/v1", "", "", "", "", "2"])
    seen = []
    monkeypatch.setattr(su, "first_job", lambda q, say, cloud: seen.append(cloud))
    su.setup(_home(tmp_path), {"first": True}, lambda _: next(typed))
    assert seen == ["localhost.example.invalid"]


def test_windows_settings_read_the_same_before_startup(tmp_path):
    Path(tmp_path, "models.yaml").write_text("default: main\nmodels:\n  main: {model: none-yet}\n", encoding="utf-16")
    assert su.no_model(str(tmp_path))


def test_telegram_keeps_corrupt_settings(tmp_path):
    path = tmp_path / "notify.json"
    path.write_text("[]")
    http = _bot([[_from(1, 2, "Me")]], [])
    assert su.telegram(str(tmp_path), lambda _: "y", print, ask=lambda _: "placeholder", http=http) is None
    assert path.read_text() == "[]"


def test_setup_preserves_existing_permissions_on_unattended_repeat(tmp_path):
    home = _home(tmp_path)
    opts = {"yes": True, "provider": "ollama", "model": "m"}
    su.setup(home, dict(opts, permissions="balanced"))
    su.setup(home, opts)
    assert _gate(home).decide("write_file", {"path": "a"}).decision == "do"


def test_unattended_repeat_does_not_replace_model_with_placeholder(tmp_path, monkeypatch):
    home = _home(tmp_path)
    path = Path(su.write_models(home, su.model_entry("openai", "mine")))
    monkeypatch.setattr(su, "ollama_models", list)
    monkeypatch.setattr(su.engine, "_free", lambda _: True)
    su.setup(home, {"yes": True})
    assert yaml.safe_load(path.read_text())["models"]["main"]["model"] == "mine"


def test_first_interactive_start_after_an_install_without_models(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from harness import cli, repl
    home = _home(tmp_path)
    monkeypatch.setattr(su, "ollama_models", list)
    monkeypatch.setattr(su.engine, "_free", lambda _: True)
    assert su.setup(home, {"yes": True}) == 0 and su.no_model(home)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    steps = []
    monkeypatch.setattr(su, "setup", lambda h, opts: steps.append("setup") or 0)
    monkeypatch.setattr(repl, "main", lambda args: steps.append("chat") or 0)
    assert cli.main(["--home", home]) == 0
    assert steps == ["setup", "chat"]


def test_explicit_key_replaces_a_rejected_value(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "old")
    saved = []
    monkeypatch.setattr(su, "save_key", lambda h, k, v: saved.append(v == "replacement"))
    su._ask_key(str(tmp_path), "openai", su.PROVIDERS["openai"]["base_url"], {"api_key": "replacement"}, True, None)
    assert saved == [True]


def test_nonexistent_user_folder_is_rejected_without_crashing(monkeypatch):
    original = Path.expanduser

    def expand(path):
        if str(path) == "~unknown":
            raise RuntimeError("no such user")
        return original(path)
    monkeypatch.setattr(Path, "expanduser", expand)
    assert su.first_job(lambda p, d: "1" if p == "Number" else "~unknown", print) is None


def test_model_lookup_offline_preserves_existing_choice(tmp_path, monkeypatch):
    home = _home(tmp_path)
    path = Path(su.write_models(home, su.model_entry("ollama", "old")))
    monkeypatch.setattr(su, "_local_model", lambda *_: ("llamacpp", su.NO_MODEL, "http://localhost:1", None))
    monkeypatch.setattr(su, "answers", lambda _: "no model")
    monkeypatch.setattr(su.pick, "taken", lambda: 0)
    typed = iter(["1", "", "", "2"])
    assert su.setup(home, {"first": True}, lambda _: next(typed)) == 1
    assert yaml.safe_load(path.read_text())["models"]["main"]["model"] == "old"
