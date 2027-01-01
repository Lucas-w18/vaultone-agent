"""Newline-delimited JSON-RPC over UTF-8 pipes for MCP and ACP."""
import contextlib
import json
import sys
import threading

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


@contextlib.contextmanager
def stdio(inp=None, out=None, *, client=False):
    inp, out = inp or sys.stdin.buffer, out or sys.stdout.buffer
    lock = threading.Lock()

    def send(message):
        with lock:
            out.write(json.dumps(message).encode() + b"\n")
            out.flush()

    def messages():
        for line in inp:
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError as exc:
                    if client:
                        raise ValueError("Invalid JSON from ACP agent.") from exc
                    send(error(None, PARSE_ERROR, "parse error"))

    # A client owns child pipes. Redirecting the gateway's stdout would affect every thread.
    with contextlib.nullcontext() if client else contextlib.redirect_stdout(sys.stderr):
        yield messages(), send


def ok(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}
