"""Exercise the export against a small repository with real Git paths."""
import importlib.util
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("swap_fails, leftover", [(False, False), (True, False), (False, True)])
def test_export_omits_internal_files_even_on_failure(tmp_path, monkeypatch, swap_fails, leftover):
    script = Path(__file__).resolve().parents[1] / "scripts" / "release.py"
    if not script.exists():
        pytest.skip("release tooling is omitted from the public snapshot")
    spec = importlib.util.spec_from_file_location("release", script)
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    source, out = tmp_path / "dev", tmp_path / "snapshot"
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    private = {"docs/agents/VISION.md", "docs/agents/nested/notes.md", "scripts/astra_loop.ps1",
               "scripts/cloud_drill.py", "tests/test_cloud_drill.py",
               "scripts/release.py", "redteam_results.jsonl", "docs/ROADMAP.md"}
    public = {"docs/agents-guide.md", "docs/MEDIA.md", "scripts/check_public.py", "README.md"}
    for name in private | public:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture\n", encoding="utf-8")
    if leftover:                                 # its only use is cut out: the public style check would be red
        public.add("harness/a.py")
        (source / "harness").mkdir()
        (source / "harness/a.py").write_text("import json\n# private>\njson.dumps(1)\n# <private\n", encoding="utf-8")
    git = ["git", "-C", str(source), "-c", "user.name=fixture", "-c", "user.email=test@example.com"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "fixture"], check=True)
    here = str(script.parents[1])
    assert release.makers_missing(here) == [] and "film" in release.makers_missing(str(source))      # every creation tool is there, or no release
    monkeypatch.setattr(release, "makers_missing", lambda out: [])
    release.ROOT = str(source)
    release.SWAPS = {"README.md": [("missing" if swap_fails else "fixture", "public")]}
    assert release.main(str(out)) == int(swap_fails or leftover)
    assert not (out / "docs/agents").exists()
    assert all(not (out / name).exists() for name in private)
    if not swap_fails:
        staged = subprocess.check_output(["git", "-C", str(out), "ls-files"], text=True)
        assert set(staged.splitlines()) == public
        assert (out / "README.md").read_text(encoding="utf-8") == "# public\n"
