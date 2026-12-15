"""Live end-to-end on the default (stock Qwen4) model. Run: pytest -m live"""
import os
import shutil
from pathlib import Path

import pytest

from delegation import Gate
from harness import REPO_DIR
from harness.loop import run
from harness.models import Registry
from harness.prompt import build_system_prompt
from harness.tools import Dispatcher


@pytest.mark.live
def test_e2e_stock_qwen4(tmp_path):
    shutil.copy(Path(REPO_DIR) / "DELEGATION.md", tmp_path / "DELEGATION.md")
    ws = tmp_path / "workspace"
    gate = Gate(str(tmp_path / "DELEGATION.md"), str(ws))
    approvals = []
    d = Dispatcher(str(ws), gate, approve=lambda c, r: approvals.append(c.name) or True)
    client = Registry.load(os.path.join(REPO_DIR, "models.yaml")).client("build_model")
    client.activate()
    msgs = [{"role": "system", "content": build_system_prompt(str(ws))},
            {"role": "user", "content": "Create hello.py that prints exactly: hello from vaultone\n"
                                        "Then run it with bash (python hello.py) and tell me the exact output."}]
    res = run(client, msgs, d, step_cap=10)
    print(res.stop_reason, res.steps, approvals, res.text)
    assert res.stop_reason == "done"
    assert (ws / "hello.py").exists()
    assert "hello from vaultone" in res.text
    assert "write_file" in approvals and "bash" in approvals      # both went through Ask
