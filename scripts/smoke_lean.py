"""A whole headless coding run without a model: python scripts/smoke_lean.py [--keep DIR]

A tiny OpenAI-compatible server plays the model. It reads a broken file, fixes it, runs the check and says so, while
the real `vaultone run --lean --trajectory` does the work in a temporary folder. Then this script checks that the file
is fixed, that every request carried what the settings said (model, key, effort, reply limit, earlier thinking), and
that the trajectory is complete. It proves the wiring, not how good an agent is. With Harbor installed, the
trajectory is also checked against Harbor's own schema."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = "not-a-real-key"
BROKEN, FIXED = "def add(a, b):\n    return a - b\n", "def add(a, b):\n    return a + b\n"
STEPS = [("read_file", {"path": "calc.py"}),
         ("edit_file", {"path": "calc.py", "old_string": "return a - b", "new_string": "return a + b"}),
         ("bash", {"command": f'"{Path(sys.executable).as_posix()}" -c "import calc; print(calc.add(2, 3))"'})]
DONE = "calc.add subtracted; it adds now, and add(2, 3) gives 5."


def reply(request: dict) -> dict:
    """The next scripted move, told by how many tool results the conversation already has."""
    n = sum(m["role"] == "tool" for m in request["messages"])
    message = {"role": "assistant", "content": DONE if n >= len(STEPS) else "", "reasoning_content": f"thought {n + 1}"}
    if n < len(STEPS):
        name, args = STEPS[n]
        message["tool_calls"] = [{"id": f"call_{n + 1}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]
    return {"choices": [{"index": 0, "message": message, "finish_reason": "stop" if n >= len(STEPS) else "tool_calls"}],
            "usage": {"prompt_tokens": 1000 + 100 * n, "completion_tokens": 20}}


@contextlib.contextmanager
def fake_server(port: int = 0):
    """Yields (port, the requests it got). Chat Completions only, with and without streaming."""
    seen: list[dict] = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if not self.path.endswith("/chat/completions"):
                self.send_error(404)
                return
            seen.append({**request, "authorization": self.headers.get("Authorization")})
            answer = reply(request)
            if request.get("stream"):
                message = answer["choices"][0].pop("message")
                calls = [{**c, "index": i} for i, c in enumerate(message.pop("tool_calls", []))]
                answer["choices"][0]["delta"] = {**message, **({"tool_calls": calls} if calls else {})}
                body, kind = f"data: {json.dumps(answer)}\n\ndata: [DONE]\n\n".encode(), "text/event-stream"
            else:
                body, kind = json.dumps(answer).encode(), "application/json"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", port), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server.server_port, seen
        finally:
            server.shutdown()


def settings(port: int) -> dict:
    return {"default": "board", "models": {"board": {
        "provider": "openai", "model": "org/fake-model", "base_url": f"http://127.0.0.1:{port}/v1", "api_key_env": "SMOKE_API_KEY",
        "context_length": 262144, "max_tokens": 32768, "native_tools": True, "thinking": "separate_field",
        "thinking_in_history": True, "think": "high"}}}


def check_requests(seen: list[dict], model: str = "org/fake-model", effort: str = "high", key: str = KEY, max_tokens: int = 32768) -> None:
    assert len(seen) == len(STEPS) + 1, f"{len(seen)} requests for {len(STEPS)} steps and an answer"
    for r in seen:
        assert (r["model"], r["reasoning_effort"], r["max_tokens"]) == (model, effort, max_tokens), r
        assert r["authorization"] == f"Bearer {key}" and "temperature" not in r and "top_p" not in r
    thoughts = [m.get("reasoning_content") for m in seen[-1]["messages"] if m["role"] == "assistant"]
    assert thoughts == [f"thought {i + 1}" for i in range(len(STEPS))], f"earlier thinking did not go back: {thoughts}"


def check_trajectory(path: Path) -> str:
    """Raises when the log is incomplete. Returns which schema it was held against."""
    d = json.loads(path.read_text(encoding="utf-8"))
    agent = [s for s in d["steps"] if s["source"] == "agent"]
    assert [s["step_id"] for s in d["steps"]] == list(range(1, len(d["steps"]) + 1))
    assert [s["source"] for s in d["steps"][:2]] == ["system", "user"] and len(agent) == len(STEPS) + 1
    assert [c["function_name"] for s in agent for c in s.get("tool_calls", [])] == [name for name, _ in STEPS]
    for s in agent[:-1]:
        assert [r["source_call_id"] for r in s["observation"]["results"]] == [c["tool_call_id"] for c in s["tool_calls"]]
    assert agent[-1]["message"] == DONE and d["final_metrics"]["total_completion_tokens"] == 20 * len(agent)
    try:
        from harbor.models.trajectories import Trajectory
    except ImportError:
        return f"{d['schema_version']}, own checks only (Harbor is not installed)"
    Trajectory.model_validate(d)
    return f"{d['schema_version']}, Harbor's schema"


def smoke(root: Path, command: list[str]) -> str:
    home, work, log = root / "home", root / "work", root / "logs" / "trajectory.json"
    home.mkdir(parents=True)
    work.mkdir()
    (work / "calc.py").write_text(BROKEN, encoding="utf-8")
    (home / "DELEGATION.md").write_text("## Do\n- *: *\n\n## Ask\n\n## Never\n", encoding="utf-8")
    with fake_server() as (port, seen):
        (home / "models.yaml").write_text(json.dumps(settings(port)), encoding="utf-8")      # JSON is YAML too
        run = subprocess.run([*command, "--home", str(home), "--workspace", str(work), "run", "--yes", "--lean", "--json",
                              "--trajectory", str(log), "-"], input="calc.add is wrong. Fix it.", text=True, encoding="utf-8",
                             capture_output=True, timeout=120, env={**os.environ, "SMOKE_API_KEY": KEY, "PYTHONUTF8": "1"})
    assert run.returncode == 0, run.stderr[-2000:]
    result = json.loads(run.stdout)
    assert result["stop_reason"] == "done" and result["text"] == DONE, result
    assert (work / "calc.py").read_text(encoding="utf-8") == FIXED
    check_requests(seen)
    return check_trajectory(log)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--keep", metavar="DIR", help="run in this new folder and leave it there")
    args = ap.parse_args()
    root = Path(args.keep).resolve() if args.keep else Path(tempfile.mkdtemp(prefix="vaultone-smoke-"))
    exe = Path(sys.executable).with_name("vaultone.exe" if os.name == "nt" else "vaultone")
    try:
        held = smoke(root, [str(exe)] if exe.is_file() else [sys.executable, "-m", "harness"])
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    print(f"ok: {len(STEPS)} tool calls, the file is fixed, trajectory {held}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
