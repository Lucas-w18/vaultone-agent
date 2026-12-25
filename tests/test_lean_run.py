"""A whole headless run against a made-up model, and the same through the Harbor adapter when Harbor is installed."""
import asyncio
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


smoke = load(ROOT / "scripts" / "smoke_lean.py")


def test_a_headless_run_fixes_the_file_and_leaves_a_complete_log(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    assert "ATIF-v1.7" in smoke.smoke(tmp_path / "run", [sys.executable, "-m", "harness"])


def test_a_log_with_a_missing_result_is_noticed(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    smoke.smoke(tmp_path / "run", [sys.executable, "-m", "harness"])
    log = tmp_path / "run" / "logs" / "trajectory.json"
    log.write_text(log.read_text(encoding="utf-8").replace('"source_call_id": "call_2"', '"source_call_id": "lost"'), encoding="utf-8")
    with pytest.raises(AssertionError):
        smoke.check_trajectory(log)


@pytest.mark.skipif(os.name == "nt", reason="the adapter runs in Linux containers")
def test_the_harbor_adapter_runs_a_task(tmp_path, monkeypatch):
    pytest.importorskip("harbor")
    adapter = load(ROOT / "examples" / "harbor" / "vaultone_agent.py")
    logs, work = tmp_path / "logs", tmp_path / "work"
    logs.mkdir()
    work.mkdir()
    (work / "calc.py").write_text(smoke.BROKEN)
    monkeypatch.setattr(adapter, "ROOT", str(tmp_path / "root"))
    monkeypatch.setattr(adapter, "LOGS", str(logs))
    (tmp_path / "root" / "home").mkdir(parents=True)
    exe = tmp_path / "root" / "venv" / "bin" / "vaultone"
    exe.parent.mkdir(parents=True)
    exe.write_text(f'#!/bin/sh\nPYTHONPATH="{ROOT}" exec "{sys.executable}" -m harness "$@"\n')
    exe.chmod(0o755)

    class Here:
        """Harbor's environment, on this machine instead of in a container."""
        default_user = None

        async def exec(self, command, cwd=None, env=None, **_):
            r = subprocess.run(["bash", "-c", command], cwd=cwd or work, env={**os.environ, **(env or {})}, capture_output=True, text=True)
            return SimpleNamespace(stdout=r.stdout, stderr=r.stderr, return_code=r.returncode)

        async def upload_file(self, source, target):
            Path(target).write_bytes(Path(source).read_bytes())

    with smoke.fake_server() as (port, seen):
        agent = adapter.VaultOne(logs_dir=logs, model_name="openai/org/fake-model", reasoning_effort="high", max_tokens=32768,
                                 extra_env={"OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1", "OPENAI_API_KEY": smoke.KEY})
        context = SimpleNamespace()
        asyncio.run(agent.run("calc.add is wrong. Fix it.", Here(), context))
    assert (work / "calc.py").read_text() == smoke.FIXED
    smoke.check_requests(seen)
    assert "Harbor's schema" in smoke.check_trajectory(logs / "trajectory.json")
    agent.populate_context_post_run(context)
    assert (context.n_input_tokens, context.n_output_tokens) == (4600, 80)
    assert smoke.KEY not in "".join(p.read_text() for p in (tmp_path / "root" / "home").glob("*.*"))
