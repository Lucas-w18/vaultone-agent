"""The one-line installers, piped as users pipe them: they must clone and hand over to the clone's own installer.
The clone here is a stub, so nothing is installed."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SH = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("sh")


@pytest.fixture
def piped(tmp_path):
    """A stub repo to clone, and a folder holding somebody else's Python project to run from."""
    repo, cwd = tmp_path / "repo", tmp_path / "their-app"
    repo.mkdir()
    cwd.mkdir()
    (cwd / "pyproject.toml").write_text('[project]\nname = "their-app"\n')
    (repo / "install.sh").write_text('pwd > ran.txt; cat > stdin.txt; echo "$@" > args.txt\n', newline="\n")
    (repo / "install.ps1").write_text('Set-Content "$PSScriptRoot/ran.txt" yes; exit 3\n')
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([*git, *cmd], check=True)
    env = {**os.environ, "VAULTONE_DIR": (tmp_path / "dest").as_posix(), "VAULTONE_REPO": repo.as_posix()}
    return cwd, tmp_path / "dest", env


@pytest.mark.skipif(not SH or not os.path.exists(SH), reason="no sh")
def test_sh_piped_from_someone_elses_project(piped):
    cwd, dest, env = piped
    script = (ROOT / "install.sh").read_bytes().replace(b"\r\n", b"\n")
    for _ in range(2):                                    # the second run updates the clone
        # no controlling terminal, whoever runs the tests
        p = subprocess.run([SH], input=script, cwd=cwd, env=env, capture_output=True, timeout=60,
                           start_new_session=os.name != "nt")
        assert p.returncode == 0, p.stderr
    assert (cwd / "ran.txt").exists()                     # the clone's installer took over
    assert (cwd / "stdin.txt").read_text() == ""          # and doesn't read the script as answers
    assert (cwd / "args.txt").read_text().strip() == "--yes"
    assert (dest / ".git").is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Windows installer")
def test_ps1_piped_keeps_the_window_open(piped):
    cwd, dest, env = piped
    p = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-Content '{ROOT / 'install.ps1'}' -Raw | Invoke-Expression; 'still open'"],
                       cwd=cwd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert (dest / "ran.txt").exists(), p.stderr
    assert "still open" in p.stdout


@pytest.fixture
def newcomer(tmp_path):
    """No clone, no settings; `uv` and `vaultone` only write down how they were called."""
    tools, home = tmp_path / "bin", tmp_path / "user"
    tools.mkdir()
    home.mkdir()
    for n in ("uv", "vaultone"):
        (tools / n).write_text(f'#!/bin/sh\necho {n} "$@" >> "$CALLS"\n', newline="\n")
        (tools / n).chmod(0o755)
        (tools / f"{n}.cmd").write_text(f"@echo {n} %*>> \"%CALLS%\"\r\n")
    env = {k: v for k, v in os.environ.items() if k not in ("VAULTONE_DIR", "VAULTONE_REPO", "VAULTONE_PACKAGE")}
    env |= {"PATH": str(tools) + os.pathsep + os.environ["PATH"], "CALLS": (tmp_path / "calls.txt").as_posix(), "HOME": home.as_posix(), "LOCALAPPDATA": str(home), "VAULTONE_HOME": (home / "vo").as_posix()}
    return env, home, tmp_path / "calls.txt"


@pytest.mark.parametrize("shell", ["sh", "ps1"])
def test_a_newcomer_needs_no_git_and_no_python_and_keeps_settings_later(newcomer, shell):
    env, home, calls = newcomer
    if shell == "sh":
        if not SH or not os.path.exists(SH) or os.name == "nt":
            pytest.skip("Git Bash would find this PC's own uv first")
        run = lambda: subprocess.run([SH], input=(ROOT / "install.sh").read_bytes().replace(b"\r\n", b"\n"), env=env, capture_output=True, timeout=60, start_new_session=True)  # noqa: E731
    else:
        if os.name != "nt":
            pytest.skip("Windows installer")
        run = lambda: subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Variable HOME '{home}' -Force; Get-Content '{ROOT / 'install.ps1'}' -Raw | Invoke-Expression"], env=env,  # noqa: E731
                                     capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    p = run()
    said = calls.read_text().splitlines()
    assert p.returncode == 0 and said[0].startswith("uv tool install") and said[0].endswith("vaultone") and said[-1] == "vaultone setup --yes", p.stderr
    (home / "vo").mkdir()
    (home / "vo" / "models.yaml").write_text("mine")
    calls.unlink()
    assert b"settings are kept" in run().stdout and "vaultone setup" not in calls.read_text()


@pytest.mark.skipif(os.name != "nt", reason="Windows installer")
def test_ps1_failed_setup_does_not_announce_success(newcomer):
    env, home, calls = newcomer
    (home.parent / "bin" / "vaultone.cmd").write_text("@exit /b 1\n")
    p = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Set-Variable HOME '{home}' -Force; Get-Content '{ROOT / 'install.ps1'}' -Raw | Invoke-Expression"],
                       env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
    assert calls.exists() and b"Setup failed" in p.stdout and b"From now on" not in p.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows installer")
def test_ps1_stops_at_failed_venv_in_literal_folder(tmp_path):
    project = tmp_path / "Müller's [copy]"
    project.mkdir()
    shutil.copy(ROOT / "install.ps1", project)
    (tmp_path / "py.cmd").write_text('@if "%2"=="-c" (echo True) else (echo %cd% & exit /b 1)\n')
    p = subprocess.run(["powershell", "-NoProfile", "-File", str(project / "install.ps1")], cwd=tmp_path,
                       env={**os.environ, "PATH": str(tmp_path), "PIP_NO_INDEX": "1"},
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
    assert p.returncode and b"[copy]" in p.stdout and b"Could not make .venv" in p.stdout
    assert b"Installing VaultOne" not in p.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows installer")
def test_windows_next_steps_resolve_in_powershell(tmp_path):
    (tmp_path / "run.cmd").touch()
    lines = (ROOT / "install.ps1").read_text().split('Say "Done"')[-1].splitlines()
    command = next(line.split()[0] for line in lines if "run.cmd" in line)
    p = subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-Command '{command}' -ErrorAction Stop"],
                       env={**os.environ, "PATH": ""}, cwd=tmp_path, capture_output=True)
    assert p.returncode == 0
