"""Files a person broke by hand: every command ends in a sentence that names the file, never in a traceback."""
import os

import pytest

from harness import cli
from harness.instructions import read_text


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
