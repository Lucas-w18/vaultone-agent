"""Text parsing helpers: thinking tags, JSON objects, prompted tool calls,
and a small JSON-schema validator for tool arguments."""
from __future__ import annotations

import json
import re

from .types import ToolCall

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)


def split_think_tags(text: str) -> tuple[str, str]:
    """Return (visible_text, thinking). Handles a missing opening tag (some
    templates put <think> in the prompt, so the reply starts mid-thought)."""
    if not text:
        return "", ""
    thoughts = [m.strip() for m in _THINK_RE.findall(text)]
    visible = _THINK_RE.sub("", text)
    low = visible.lower()
    if "</think>" in low and "<think>" not in low:
        i = low.index("</think>")
        thoughts.insert(0, visible[:i].strip())
        visible = visible[i + len("</think>"):]
    return visible.strip(), "\n\n".join(t for t in thoughts if t)


def extract_json_obj(raw: str, start: int = 0) -> tuple[str, int] | None:
    """First balanced {...} at or after `start`, string-aware. Returns (text, end)."""
    s = raw.find("{", start)
    if s == -1:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(s, len(raw)):
        c = raw[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return raw[s:i + 1], i + 1
    return None


_FENCE_RE = re.compile(r"```(?:tool_call|json|tool)?\s*\n?(.*?)```", re.DOTALL | re.IGNORECASE)


def parse_prompted_tool_calls(text: str) -> tuple[str, list[ToolCall]]:
    """Find tool calls the model wrote as JSON ({"name":..., "arguments":...})
    inside fenced blocks (preferred) or bare. Returns (text_without_calls, calls).
    A block that looks like a call but does not parse becomes a malformed call
    (arguments = the raw string) so validation can feed the error back."""
    calls: list[ToolCall] = []
    remaining = text

    def take(blob: str) -> bool:
        blob = blob.strip()
        try:
            obj = json.loads(blob, strict=False)
        except json.JSONDecodeError:
            if '"name"' in blob and ('"arguments"' in blob or '"args"' in blob):
                m = re.search(r'"name"\s*:\s*"([^"]+)"', blob)
                calls.append(ToolCall(m.group(1) if m else "?", blob))
                return True
            return False
        items = obj if isinstance(obj, list) else [obj]
        found = False
        for it in items:
            if isinstance(it, dict) and "name" in it and ("arguments" in it or "args" in it or "parameters" in it):
                args = it.get("arguments", it.get("args", it.get("parameters")))
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        pass
                calls.append(ToolCall(str(it["name"]), args))
                found = True
        return found

    for m in list(_FENCE_RE.finditer(text)):
        if take(m.group(1)):
            remaining = remaining.replace(m.group(0), "")
    if not calls:
        pos = 0
        while True:
            hit = extract_json_obj(text, pos)
            if not hit:
                break
            blob, pos = hit
            if take(blob):
                remaining = remaining.replace(blob, "")
    return remaining.strip(), calls


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
          "object": dict, "array": list, "null": type(None)}


def validate_args(schema: dict, args) -> list[str]:
    """Validate tool arguments against a (subset of) JSON schema: object
    properties, required, types, enum, minimum/maximum, additionalProperties."""
    errs: list[str] = []
    if not isinstance(args, dict):
        return [f"arguments must be a JSON object, got {type(args).__name__}: {str(args)[:120]}"]
    props = schema.get("properties", {}) or {}
    for r in schema.get("required", []) or []:
        if r not in args:
            errs.append(f"missing required argument '{r}'")
    if schema.get("additionalProperties") is False:
        for k in args:
            if k not in props:
                errs.append(f"unknown argument '{k}'")
    for k, v in args.items():
        ps = props.get(k)
        if not isinstance(ps, dict):
            continue
        t = ps.get("type")
        types = t if isinstance(t, list) else [t] if t else []
        if types:
            ok = False
            for tt in types:
                py = _TYPES.get(tt)
                if py is None:
                    ok = True
                elif tt in ("integer", "number") and isinstance(v, bool):
                    continue
                elif isinstance(v, py):
                    ok = True
            if not ok:
                errs.append(f"argument '{k}' must be {t}, got {type(v).__name__} {v!r}"[:200])
                continue
        if "enum" in ps and v not in ps["enum"]:
            errs.append(f"argument '{k}' must be one of {ps['enum']}, got {v!r}")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in ps and v < ps["minimum"]:
                errs.append(f"argument '{k}' must be >= {ps['minimum']}")
            if "maximum" in ps and v > ps["maximum"]:
                errs.append(f"argument '{k}' must be <= {ps['maximum']}")
    return errs


def validate_calls(calls: list[ToolCall], tools: list[dict]) -> list[str]:
    by_name = {t["name"]: t for t in tools or []}
    errs = []
    for c in calls:
        spec = by_name.get(c.name)
        if spec is None:
            errs.append(f"unknown tool '{c.name}' (available: {', '.join(sorted(by_name)) or 'none'})")
            continue
        errs += [f"{c.name}: {e}" for e in validate_args(spec.get("parameters") or {}, c.arguments)]
    return errs
