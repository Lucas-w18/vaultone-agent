"""Text parsing helpers: thinking tags, JSON objects, prompted tool calls,
and a small JSON-schema validator for tool arguments."""
from __future__ import annotations

import contextlib
import json
import re

from .types import ToolCall

_THINK_RE = re.compile(r"<think>(.*?)(?:</think>|\Z)", re.DOTALL | re.IGNORECASE)


def split_think_tags(text: str, *, strip: bool = True) -> tuple[str, str]:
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
    return (visible.strip() if strip else visible), "\n\n".join(t for t in thoughts if t)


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


def _calls_in(blob: str) -> list[ToolCall]:
    """The tool calls in one JSON blob; a blob that looks like a call but does not parse is one malformed call."""
    blob = blob.strip()
    try:
        obj = json.loads(blob, strict=False)
    except json.JSONDecodeError:
        if '"name"' in blob and ('"arguments"' in blob or '"args"' in blob):
            m = re.search(r'"name"\s*:\s*"([^"]+)"', blob)
            return [ToolCall(m.group(1) if m else "?", blob)]
        return []
    calls = []
    for it in obj if isinstance(obj, list) else [obj]:
        if isinstance(it, dict) and "name" in it and ("arguments" in it or "args" in it or "parameters" in it):
            args = it.get("arguments", it.get("args", it.get("parameters")))
            if isinstance(args, str):
                with contextlib.suppress(json.JSONDecodeError):
                    args = json.loads(args)
            calls.append(ToolCall(str(it["name"]), args))
    return calls


def parse_prompted_tool_calls(text: str) -> tuple[str, list[ToolCall]]:
    """Find tool calls the model wrote as JSON ({"name":..., "arguments":...})
    inside fenced blocks (preferred) or bare. Returns (text_without_calls, calls).
    A block that looks like a call but does not parse becomes a malformed call
    (arguments = the raw string) so validation can feed the error back."""
    calls: list[ToolCall] = []
    remaining = text
    for m in list(_FENCE_RE.finditer(text)):
        found = _calls_in(m.group(1))
        if found:
            calls += found
            remaining = remaining.replace(m.group(0), "")
    pos, fenced = 0, bool(calls)
    while not fenced and (hit := extract_json_obj(text, pos)):
        blob, pos = hit
        found = _calls_in(blob)
        if found:
            calls += found
            remaining = remaining.replace(blob, "")
    return remaining.strip(), calls


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
          "object": dict, "array": list, "null": type(None)}


# What models trained in other harnesses call the same thing. One went on with the wrong name until its run was ended:
# 164 of 165 such runs failed (Hugging Face, 150,000 agent runs).
ALIASES = {
    "path": ("file_path", "filePath", "filepath", "filename", "file", "absolute_path", "directory", "dir", "folder"),
    "command": ("cmd", "script", "shell_command"), "content": ("contents", "text", "data", "file_text"),
    "old_string": ("old_str", "oldText", "old_text", "oldString", "old", "search"),
    "new_string": ("new_str", "newText", "new_text", "newString", "new", "replace"),
    "timeout": ("timeout_seconds", "timeoutSeconds", "timeout_sec", "timeout_s"),
    "offset": ("start_line", "line", "start"), "limit": ("lines", "max_lines", "num_lines", "line_count"),
    "pattern": ("regex", "query"), "include": ("glob", "file_pattern"), "query": ("q", "search_query"),
    "replace_all": ("replaceAll",)}
REMARKS = ("description", "explanation", "reason", "purpose", "thought")      # a note to itself: nothing to do with it


def tidy_args(schema: dict, args):
    """The same arguments the way the tool spells them, where that is beyond doubt: another common name, a number
    written as text, a limit over the maximum. Anything else is left for validate_args to explain."""
    if not isinstance(args, dict):
        return args
    props, out = schema.get("properties") or {}, dict(args)
    for name in props:
        if name not in out and (other := next((a for a in ALIASES.get(name, ()) if a in out and a not in props), None)):
            out[name] = out.pop(other)
    for name in list(out):
        spec = props.get(name)
        if spec is True:                         # JSON Schema for "anything"
            continue
        if spec is None:
            if name in REMARKS and schema.get("additionalProperties") is False:
                del out[name]
            continue
        v, kind = out[name], spec.get("type")
        if v is None and name not in (schema.get("required") or ()):
            del out[name]
            continue
        if kind in ("integer", "number") and isinstance(v, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", v):
            v = float(v)
        if kind == "integer" and isinstance(v, float) and v.is_integer():
            v = int(v)
        if kind == "boolean" and isinstance(v, str) and v.strip().lower() in ("true", "false"):
            v = v.strip().lower() == "true"
        if kind in ("array", "object") and isinstance(v, str) and v.strip()[:1] in ("[", "{"):
            with contextlib.suppress(ValueError):
                v = json.loads(v)
        if name == "timeout" and isinstance(v, (int, float)) and not isinstance(v, bool) and v > spec.get("maximum", v):
            v = spec["maximum"]
        out[name] = v
    return out


def takes(schema: dict) -> str:
    """One line on what a tool expects, for the error of a call that got it wrong."""
    need = schema.get("required") or ()
    return ", ".join(f"{n} ({s.get('type', 'any') if isinstance(s, dict) else 'any'}, {'required' if n in need else 'optional'})"
                     for n, s in (schema.get("properties") or {}).items())


def validate_args(schema: dict, args) -> list[str]:
    """Validate tool arguments against a (subset of) JSON schema: object
    properties, required, types, enum, minimum/maximum, additionalProperties."""
    if not isinstance(args, dict):
        return [f"arguments must be a JSON object, got {type(args).__name__}: {str(args)[:120]}"]
    props = schema.get("properties", {}) or {}
    errs = [f"missing required argument '{r}'" for r in schema.get("required", []) or [] if r not in args]
    if schema.get("additionalProperties") is False:
        errs += [f"unknown argument '{k}'" for k in args if k not in props]
    for k, v in args.items():
        ps = props.get(k)
        if isinstance(ps, dict):
            errs += _check_value(k, v, ps)
    return errs


def _type_ok(v, types: list) -> bool:
    """True when v is one of the JSON types (an unknown type name accepts anything; a bool is no number)."""
    for t in types:
        py = _TYPES.get(t)
        if py is None or (isinstance(v, py) and not (t in ("integer", "number") and isinstance(v, bool))):
            return True
    return False


def _check_value(k: str, v, ps: dict) -> list[str]:
    t = ps.get("type")
    types = t if isinstance(t, list) else [t] if t else []
    if types and not _type_ok(v, types):
        return [f"argument '{k}' must be {t}, got {type(v).__name__} {v!r}"[:200]]
    errs = []
    if "enum" in ps and v not in ps["enum"]:
        errs.append(f"argument '{k}' must be one of {ps['enum']}, got {v!r}")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in ps and v < ps["minimum"]:
            errs.append(f"argument '{k}' must be >= {ps['minimum']}")
        if "maximum" in ps and v > ps["maximum"]:
            errs.append(f"argument '{k}' must be <= {ps['maximum']}")
    if isinstance(v, list) and isinstance(ps.get("items"), dict):
        for i, item in enumerate(v):
            errs += _check_value(f"{k}[{i}]", item, ps["items"])
    elif isinstance(v, dict) and ps.get("properties"):
        errs += [f"in '{k}': {e}" for e in validate_args(ps, v)]
    return errs


def validate_calls(calls: list[ToolCall], tools: list[dict]) -> list[str]:
    by_name = {t["name"]: t for t in tools or []}
    errs = []
    for c in calls:
        spec = by_name.get(c.name)
        if spec is None:
            errs.append(f"unknown tool '{c.name}' (available: {', '.join(sorted(by_name)) or 'none'})")
            continue
        schema = spec.get("parameters") or {}
        c.arguments = tidy_args(schema, c.arguments)
        if wrong := validate_args(schema, c.arguments):
            errs.append(f"{c.name}: {'; '.join(wrong)}. {c.name} takes: {takes(schema)}")
    return errs
