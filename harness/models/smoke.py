"""`harness models test`: three probes per enabled model.

1. plain     — a plain reply ("PONG").
2. tool      — one correct native/prompted tool call (add 2 + 3).
3. recovery  — the history already holds a malformed call and the validation
               error; the model must re-issue a valid call.
"""
from __future__ import annotations

import time

from .client import ModelClient
from .types import Response

ADD = {"name": "add", "description": "Add two integers.",
       "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                      "required": ["a", "b"], "additionalProperties": False}}
SET_LEVEL = {"name": "set_level", "description": "Set the volume level.",
             "parameters": {"type": "object",
                            "properties": {"level": {"type": "integer", "minimum": 1, "maximum": 5}},
                            "required": ["level"], "additionalProperties": False}}


def _call(r: Response, name: str):
    return next((c for c in r.tool_calls if c.name == name and isinstance(c.arguments, dict)), None)


def probe_plain(client: ModelClient) -> tuple[bool, str]:
    r = client.complete([{"role": "system", "content": "Be brief."},
                         {"role": "user", "content": "Reply with exactly the word PONG and nothing else."}])
    return (not r.error and "PONG" in r.text.upper()), r.error or r.text[:60]


def probe_tool(client: ModelClient) -> tuple[bool, str]:
    r = client.complete([{"role": "user", "content": "Use the add tool to compute 2 + 3. Do not answer directly."}],
                        [ADD])
    c = _call(r, "add")
    ok = bool(c) and c.arguments.get("a") == 2 and c.arguments.get("b") == 3
    return ok, r.error or (f"add({c.arguments})" if c else f"no call: {r.text[:60]!r}")


def probe_recovery(client: ModelClient) -> tuple[bool, str]:
    msgs = [{"role": "user", "content": "Set the volume level to three with set_level."},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_bad1", "name": "set_level", "arguments": {"level": "three"}}]},
            {"role": "tool", "tool_call_id": "call_bad1", "name": "set_level", "is_error": True,
             "content": "error: invalid arguments — 'level' must be an integer from 1 to 5, got 'three'. "
                        "The call was not executed. Call set_level again with valid arguments."}]
    r = client.complete(msgs, [SET_LEVEL])
    c = _call(r, "set_level")
    ok = bool(c) and c.arguments.get("level") == 3 and isinstance(c.arguments.get("level"), int)
    return ok, r.error or (f"set_level({c.arguments})" if c else f"no call: {r.text[:60]!r}")


def run(client: ModelClient) -> dict:
    row = {"model": client.cfg.name, "provider": client.cfg.provider, "id": client.cfg.model,
           "native_tools": client.cfg.native_tools, "thinking": client.cfg.thinking}
    t0 = time.time()
    try:
        client.activate()
        for key, fn in (("plain", probe_plain), ("tool", probe_tool), ("recovery", probe_recovery)):
            s = time.time()
            ok, note = fn(client)
            row[key] = ok
            row[key + "_note"] = note
            row[key + "_s"] = round(time.time() - s, 1)
    finally:
        client.unload()
    row["total_s"] = round(time.time() - t0, 1)
    return row
