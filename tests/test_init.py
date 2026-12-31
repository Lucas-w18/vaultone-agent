

def test_init_without_templates_says_how_to_install(tmp_path):
    import pytest

    from harness.init import init_home
    with pytest.raises(SystemExit, match="pip install -e"):
        init_home(str(tmp_path / "home"), templates=str(tmp_path / "none"))


def test_the_installed_command_answers_through_a_server_that_does_not_stream(monkeypatch):
    """What GitHub runs first after an install. It failed there a day after every test here had passed (12-31)."""
    import runpy
    import subprocess
    import sys
    from pathlib import Path
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: real([sys.executable, "-m", *cmd] if cmd[0] == "harness" else cmd, **k))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    runpy.run_path(str(Path(__file__).parent.parent / "scripts" / "smoke_install.py"))["smoke"]()
