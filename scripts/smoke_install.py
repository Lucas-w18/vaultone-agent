"""Verify the installed CLI and its JSON contract using a loopback model stub."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/v1/chat/completions" or request["messages"][-1]["content"] != "Reply with local-ok":
            self.send_error(400)
            return
        message = {"role": "assistant", "content": "local-ok"}
        body = json.dumps({"choices": [{"message": message, "finish_reason": "stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def smoke():
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Model) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            def cli(*args, stdin=None):
                result = subprocess.run(["harness", "--home", "home", *args], input=stdin, text=True,
                                        cwd=tmp, stdout=subprocess.PIPE, check=True, timeout=30)
                return result.stdout

            cli("init")
            cli("models", "list")
            assert (Path(tmp) / "home/skills/example-skill/SKILL.md").is_file()
            cli("setup", "--yes", "--provider", "openai", "--model", "fixture",
                "--base-url", f"http://127.0.0.1:{server.server_port}/v1")
            cli("permissions")
            reply = json.loads(cli("run", "--json", "-", stdin="Reply with local-ok"))
            assert {"text", "stop_reason", "reason", "model", "workspace"} <= reply.keys()
            assert reply["text"] == "local-ok" and reply["stop_reason"] != "error"
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    smoke()
