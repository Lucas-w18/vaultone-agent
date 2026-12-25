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
