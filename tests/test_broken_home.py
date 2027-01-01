"""Files a person broke by hand: every command ends in a sentence that names the file, never in a traceback."""
import os

import pytest

from harness import cli
from harness.instructions import read_text
from harness.models import ConfigError


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("VAULTONE_MODELS", raising=False)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    return tmp_path / "home"


@pytest.mark.parametrize("text", ["{{{:", "- a\n- b", "models:\n  x:\n    model: y", "default: nope\nmodels: {}",
                                  "default: x\nmodels:\n  x: {provider: openai, model: y, context_length: lots}"])
def test_a_broken_model_list(home, capsys, text):
    (home / "models.yaml").write_text(text, encoding="utf-8")
    for command in (["models", "list"], ["run", "hi"]):
        assert cli.main(command) == 1
        assert "models.yaml can't be used" in capsys.readouterr().err
    cli.main(["report"])                                   # the command for when something is broken
    assert "models.yaml can't be read" in capsys.readouterr().out


def test_an_empty_model_list_and_broken_hooks(home, capsys):
    (home / "models.yaml").write_text("", encoding="utf-8")
    assert cli.main(["run", "hi"]) == 1 and "vaultone setup" in capsys.readouterr().err
    (home / "hooks.json").write_text("{", encoding="utf-8")
    assert cli.main(["run", "hi"]) == 1


def test_keys_written_by_windows_powershell(home, monkeypatch):
    from harness.setup import load_keys, save_key
    monkeypatch.delenv("FIRST_KEY", raising=False)
    (home / ".env").write_bytes("FIRST_KEY=abc\r\n".encode("utf-16"))
    load_keys(str(home))
    assert os.environ.pop("FIRST_KEY") == "abc"
    save_key(str(home), "SECOND", "d")
    assert read_text(str(home / ".env")) == "FIRST_KEY=abc\nSECOND=d\n"


def test_the_two_makers_are_commands(capsys):
    for argv in (["flight", "out.mp4", "gone.jpg"], ["clip", "out", "make it funny", "gone.mp4"]):
        with pytest.raises(SystemExit):
            cli.main(argv)
        assert "no such file: gone" in capsys.readouterr().err


@pytest.mark.parametrize("status, says", [(404, "does not have the model m"), (401, "The key was refused: check MY_KEY"), (None, "Nothing answers at http://x/v1")])
def test_a_model_that_is_not_there_says_what_to_do(status, says):
    import httpx

    from harness.models import ModelClient, ModelConfig

    def answer(request):
        if status is None:
            raise httpx.ConnectError("[WinError 10061]", request=request)
        return httpx.Response(status, json={"error": "no"})
    client = ModelClient(ModelConfig("x", "openai", "m", "http://x/v1", api_key_env="MY_KEY"), http=httpx.Client(transport=httpx.MockTransport(answer)))
    for r in (client.complete([{"role": "user", "content": "hi"}]), client.stream([{"role": "user", "content": "hi"}], lambda text: None)):
        assert says in r.error


def test_a_run_that_waits_for_the_graphics_card_says_so(home, monkeypatch, capsys):
    from harness import gpu
    (home / "models.yaml").write_text("default: x\nmodels:\n  x: {provider: openai, model: m, base_url: 'http://127.0.0.1:9/v1'}", encoding="utf-8")

    def busy(*a, on_wait=None, **k):
        on_wait()
        raise TimeoutError
    monkeypatch.setattr(gpu, "model_turn", busy)
    monkeypatch.setattr(gpu, "using", lambda home: {"who": "A film"})
    monkeypatch.delenv("VAULTONE_GPU_HELD", raising=False)
    with pytest.raises(TimeoutError):
        cli.main(["run", "hi"])
    assert "busy (A film)" in capsys.readouterr().err


@pytest.mark.parametrize("encoding", ["cp1252", "utf-16"])
def test_files_saved_by_an_old_windows_editor(home, encoding):
    from harness.app import Project
    from harness.scheduler import load_prompt_jobs
    for name, text in {"memory/shop.md": "# Café prices", "agents/cook.md": "You run a café.", "DELEGATION.md": "## Do\n- bash: echo café\n",
                       "schedule.yaml": "jobs:\n  - name: tea\n    every: 1d\n    prompt: café\n"}.items():
        (home / name).parent.mkdir(exist_ok=True)
        (home / name).write_bytes(text.encode(encoding))
    p = Project.at(str(home))
    assert "shop: Café prices" in p.system_prompt(p.skills(), "agent")
    assert p.agents()[0]["cook"].role == "You run a café."
    assert "tea" in [j.name for j in load_prompt_jobs(p)]
    assert p.dispatcher(p.skills()).gate.check("bash", {"command": "echo café"}) == "do"


def test_two_agents_add_to_one_note_at_once(home):
    from concurrent.futures import ThreadPoolExecutor

    from harness import notes
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: notes.write(str(home), "shop", "add", f"fact {i}", None), range(24)))
    assert sorted(notes.read(str(home), "shop").split()) == sorted(f"fact {i}".split()[j] for i in range(24) for j in (0, 1))


def test_the_app_starts_with_a_broken_sandbox_or_phone_file(home, capsys):
    """Each of these ended `vaultone serve` with a traceback (12-31)."""
    from rich.console import Console

    from harness import cli, notify, sandbox
    from harness.app import Project
    project = Project.at(str(home))
    for text in ("{", "[]", "3", '{"user": "x"}'):
        (home / "sandbox.json").write_text(text)
        cli._check_sandbox(project, Console())
        assert "can't be used" in " ".join(capsys.readouterr().out.split())
        with pytest.raises(ConfigError, match="can't be used"):               # and no command runs as the person instead
            sandbox.load(str(home))
    for text in ("3", '{"telegram": 3}'):
        (home / "notify.json").write_text(text)
        assert notify.config(str(home)) == {}


def test_a_work_folder_on_a_drive_that_is_not_there(home):
    from harness.app import Project
    (home / "file").write_text("")
    (home / "workspace.txt").write_text(str(home / "file" / "work"))
    with pytest.raises(ConfigError, match="Connect its drive"):
        Project.at(str(home))


@pytest.mark.parametrize("maker, work", [("clip", "clip_edit.Cut"), ("flight", "flight.Flight")])
def test_a_maker_without_a_model_says_so_in_one_sentence(maker, work, monkeypatch, capsys):
    import httpx

    def none(*a):
        raise httpx.ConnectError("get a model")
    monkeypatch.setattr(f"harness.{work}", none)
    assert cli.main([maker, "out", *(["a wish"] if maker == "clip" else []), __file__]) == 1 and capsys.readouterr().err == "get a model\n"


def test_a_question_left_unanswered_and_a_name_that_is_nothing_end_in_a_sentence(tmp_path, monkeypatch, capsys):
    from harness import bring, cli
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    for left in (EOFError, KeyboardInterrupt):           # Ctrl+D, Ctrl+C: a page of code came
        monkeypatch.setattr(bring, "offer", lambda home, ask, left=left: (_ for _ in ()).throw(left()))
        assert cli.main(["bring"]) == 1 and capsys.readouterr().err == "\nStopped.\n"
    assert cli.main(["My Projcts"]) == 2
    assert capsys.readouterr().err.startswith("No command and no folder is called My Projcts.")
    assert cli.main(["share", "nobody"]) == 1 and capsys.readouterr().out == "Cannot share: no agent is called nobody\n"
    cli.main(["permissions", "what"])
    assert "harness " not in capsys.readouterr().out       # no such command on a new computer
