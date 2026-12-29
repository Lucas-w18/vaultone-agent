"""Sessions: append-only JSONL transcripts, resume, context compaction, and
an append-only HANDOFF.md per project.

sessions/<id>.jsonl lines:
    {"type": "meta", "id", "model", "created", "mode"}
    {"type": "mode", "mode", "ts"}                       # /mode switch (chat | agent)
    {"type": "model", "model", "ts"}                     # /model switch
    {"type": "wish", "tool", "words", "ts"}              # what the person wrote with a no
    {"type": "message", "message": {...}}
    {"type": "snapshot", "messages": [...], "reason"}   # after compaction
Resume = last snapshot (if any) + every message after it, with a freshly
built system prompt in slot 0.
"""
from __future__ import annotations

import contextlib
import json
import os
import secrets
from datetime import UTC, datetime

from .loop import MODES, RunResult, mend, run, run_chat, spec_tokens
from .models.client import ModelClient
from .tools import WANTS, Dispatcher

COMPACT_AT = 0.75          # fraction of context_length
KEEP_TAIL = 8              # recent messages kept verbatim
HANDOFF_MAX = 100_000        # a log nobody can open is no log: at 287 KB it was older than anything in it that mattered
CHARS_PER_TOKEN = 4
IMAGE_TOKENS = 1200          # a ~1280 px picture, as a vision model sees it

SUMMARY_PROMPT = """Summarize the conversation below so work can continue without it.
Keep: the user's goals and constraints, decisions made, files created or changed (with paths),
commands run and their results, anything that was blocked or denied and why, and open next steps.
Be factual and terse. Do not invent anything."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def estimate_tokens(messages: list[dict]) -> int:
    n = 0
    for m in messages:
        n += len(m.get("content") or "") + len(m.get("thinking") or "") + IMAGE_TOKENS * CHARS_PER_TOKEN * len(m.get("images") or ())
        for c in m.get("tool_calls") or []:
            n += len(json.dumps(c.get("arguments"), ensure_ascii=False)) + len(c.get("name", ""))
    return n // CHARS_PER_TOKEN + 4 * len(messages)


def _render(messages: list[dict]) -> str:
    out = []
    for m in messages:
        if m["role"] == "tool":
            out.append(f"[tool {m.get('name')} result] {(m.get('content') or '')[:2000]}")
        elif m.get("tool_calls"):
            calls = "; ".join(f"{c['name']}({json.dumps(c['arguments'], ensure_ascii=False)[:500]})"
                              for c in m["tool_calls"])
            out.append(f"[assistant] {m.get('content') or ''} [calls] {calls}")
        else:
            out.append(f"[{m['role']}] {m.get('content') or ''}")
    return "\n".join(out)


def compact(client: ModelClient, messages: list[dict], keep_tail: int = KEEP_TAIL) -> tuple[list[dict], str]:
    """Replace everything between the system prompt and the recent tail with a
    summary. The tail starts at a user message so no tool result is orphaned."""
    if len(messages) <= keep_tail + 2:
        return messages, "nothing to compact"
    cut = len(messages) - keep_tail
    while cut < len(messages) and messages[cut]["role"] != "user":
        cut += 1
    if cut >= len(messages):
        cut = len(messages) - 1
        while cut > 1 and messages[cut]["role"] != "user":
            cut -= 1
    head, old, tail = messages[:1], messages[1:cut], messages[cut:]
    if not old:
        return messages, "nothing to compact"
    r = client.complete([{"role": "system", "content": SUMMARY_PROMPT},
                         {"role": "user", "content": _render(old)}])
    if r.error or not r.text.strip():
        summary = (f"[{len(old)} earlier messages were dropped to fit the context window; "
                   f"summarization failed: {r.error or 'empty summary'}]")
        reason = "truncated (summary failed)"
    else:
        summary = r.text.strip()
        reason = f"summarized {len(old)} messages"
    note = {"role": "user", "content": f"[Summary of the earlier conversation]\n{summary}"}
    if tail and tail[0]["role"] == "user":
        tail = [{**tail[0], "content": note["content"] + "\n\n" + (tail[0].get("content") or "")}] + tail[1:]
        return head + tail, reason
    return head + [note] + tail, reason


class Session:
    def __init__(self, sessions_dir: str, model: str, sid: str | None = None, mode: str = "agent"):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode
        os.makedirs(sessions_dir, exist_ok=True)
        self.id = sid or datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        self.path = os.path.join(sessions_dir, f"{self.id}.jsonl")
        self.model = model
        self.messages: list[dict] = []
        self.turns = 0
        self.compactions = 0

    # ── persistence ──────────────────────────────────────────────────────────
    def _write(self, obj: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    @classmethod
    def create(cls, sessions_dir: str, model: str, system_prompt: str, mode: str = "agent",
               workspace: str = "") -> Session:
        """`workspace`: the folder a terminal chat was started in, for `vaultone --continue`."""
        s = cls(sessions_dir, model, mode=mode)
        s._write({"type": "meta", "id": s.id, "model": model, "created": now(), "mode": mode,
                  **({"workspace": workspace} if workspace else {})})
        s.messages = [{"role": "system", "content": system_prompt}]
        return s

    @classmethod
    def resume(cls, sessions_dir: str, sid: str, system_prompt: str) -> Session:
        path = os.path.join(sessions_dir, f"{sid}.jsonl")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"no session {sid!r} in {sessions_dir}")
        s = cls(sessions_dir, "", sid)
        msgs: list[dict] = []
        line = "\n"
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue                      # a torn last line from a crash
                if ev.get("type") == "meta":
                    s.model = ev.get("model", "")
                    s.mode = ev.get("mode") if ev.get("mode") in MODES else "agent"
                elif ev.get("type") == "mode" and ev.get("mode") in MODES:
                    s.mode = ev["mode"]
                elif ev.get("type") == "model" and ev.get("model"):
                    s.model = ev["model"]
                elif ev.get("type") == "message":
                    msgs.append(ev["message"])
                    s.turns += ev["message"].get("role") == "user"
                elif ev.get("type") == "snapshot":
                    msgs = list(ev["messages"])
                    s.compactions += 1
        if not line.endswith("\n"):                # the next line written must not join the torn one
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n")
        s.messages = [{"role": "system", "content": system_prompt}] + [m for m in msgs if m.get("role") != "system"]
        mend(s.messages)
        return s

    @staticmethod
    def latest(sessions_dir: str, workspace: str) -> str | None:
        """The id of the last terminal chat in this folder."""
        for name in sorted(os.listdir(sessions_dir), reverse=True) if os.path.isdir(sessions_dir) else []:
            if name.endswith(".jsonl"):
                with open(os.path.join(sessions_dir, name), encoding="utf-8") as f:
                    first = f.readline()
                with contextlib.suppress(ValueError, AttributeError):
                    if json.loads(first).get("workspace") == workspace:
                        return name[:-6]
        return None

    @staticmethod
    def list(sessions_dir: str, *, newest: int | None = None) -> list[dict]:
        if not os.path.isdir(sessions_dir):
            return []
        out = []
        with os.scandir(sessions_dir) as entries:
            files = [(e.name, int(e.stat().st_mtime)) for e in entries if e.name.endswith(".jsonl")]
        # The phone sorts by whole seconds, keeping reverse filename order on ties.
        files.sort(reverse=True)
        if newest is not None:
            files.sort(key=lambda f: f[1], reverse=True)
        for name, updated in files[:newest]:
            first_user, model, mode, n = "", "", "agent", 0
            with open(os.path.join(sessions_dir, name), encoding="utf-8") as f:
                for line in f:
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if ev.get("type") in ("meta", "mode", "model"):
                        model = ev.get("model", model)
                        mode = ev.get("mode") if ev.get("mode") in MODES else mode
                    elif ev.get("type") == "message":
                        n += 1
                        if not first_user and ev["message"].get("role") == "user":
                            first_user = ev["message"].get("content", "")[:80]
            out.append({"id": name[:-6], "model": model, "mode": mode, "messages": n, "first": first_user,
                        "updated": updated})
        return out

    def set_model(self, model: str) -> None:
        self.model = model
        self._write({"type": "model", "model": model, "ts": now()})

    def set_mode(self, mode: str, system_prompt: str | None = None) -> None:
        """Switch chat <-> agent. The system prompt in slot 0 follows the mode."""
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode
        if system_prompt is not None and self.messages:
            self.messages[0] = {"role": "system", "content": system_prompt}
        self._write({"type": "mode", "mode": mode, "ts": now()})

    # ── a turn ───────────────────────────────────────────────────────────────
    def maybe_compact(self, client: ModelClient, overhead: int = 0, *, force: bool = False) -> str | None:
        """Summarize the older messages once the context is nearly full. `overhead`: tokens of the tool list."""
        limit = int(client.cfg.context_length * COMPACT_AT)
        if not force and estimate_tokens(self.messages) + overhead < limit:
            return None
        self.messages, reason = compact(client, self.messages)
        self.compactions += 1
        self._write({"type": "snapshot", "messages": self.messages[1:], "reason": reason, "ts": now()})
        return reason

    def run_turn(self, client: ModelClient, dispatcher: Dispatcher | None, user_text: str, *,
                 images: list | None = None,
                 step_cap: int = 25, on_event=None, handoff_path: str | None = None, review=None,
                 stream: bool = False) -> RunResult:
        agent = self.mode != "chat"
        if agent and dispatcher is None:
            raise ValueError("agent mode needs a dispatcher (the gate)")
        self.maybe_compact(client, spec_tokens(dispatcher.specs()) if agent else 0)
        saved = len(self.messages)

        def save() -> None:
            nonlocal saved
            for m in self.messages[saved:]:
                self._write({"type": "message", "message": m})
            saved = len(self.messages)

        def on(kind: str, data: dict) -> None:
            if kind in ("thinking", "assistant"):    # before a call runs, not only after: whoever goes on must know that it may have been sent
                save()
            if on_event:
                on_event(kind, data)
        self.messages.append({"role": "user", "content": user_text, **({"images": images} if images else {})})
        calls = []
        try:
            if not agent:                        # no dispatcher is even passed down
                res = run_chat(client, self.messages, on_event=on)
            else:
                log_start = len(dispatcher.log)
                if dispatcher.mail is not None:
                    dispatcher.mail.sent = 0     # these limits are per run; a phone chat keeps its dispatcher
                if dispatcher.board is not None:
                    dispatcher.board.posted = 0
                res = run(client, self.messages, dispatcher, step_cap=step_cap, on_event=on, review=review,
                          stream=stream)
                calls = dispatcher.log[log_start:]
        except BaseException:                    # Ctrl-C included
            mend(self.messages)
            raise
        finally:
            save()
            self.turns += 1
        for c in calls:                          # written by the harness, so no tool's output can pose as the person
            if c["decision"] == "ask-denied" and c["reason"].startswith(WANTS):
                self._write({"type": "wish", "tool": c["tool"], "words": c["reason"][len(WANTS):], "ts": now()})
        if handoff_path:
            self.append_handoff(handoff_path, user_text, res, calls)
        return res

    def close(self, state_path: str, last: RunResult | None = None) -> None:
        """Session end: rewrite the state.md snapshot (model, session, last stop)."""
        from .state import write_snapshot
        write_snapshot(state_path, model=self.model, session=self.id,
                       stop=last.stop_reason if last else "no turns",
                       reason=(last.reason if last else "") or "")
        self._write({"type": "close", "ts": now()})

    def append_handoff(self, path: str, task: str, res: RunResult, calls: list[dict]) -> None:
        """Append-only. The harness writes it; the model cannot (it is outside
        the workspace, so the gate's built-in rule blocks model writes)."""
        if os.path.isfile(path) and os.path.getsize(path) > HANDOFF_MAX:      # whole and unchanged, beside the new one; search_sessions finds what was said
            old = os.path.join(os.path.dirname(path), "history", f"HANDOFF-{now()[:19].replace(':', '')}.md")
            os.makedirs(os.path.dirname(old), exist_ok=True)
            os.replace(path, old)
        new = not os.path.isfile(path) or os.path.getsize(path) == 0
        header_needed = self.turns == 1
        lines = []
        if new:
            lines.append("# HANDOFF\n\nAppend-only log of what each session did. Written by the harness.\n")
        if header_needed:
            lines.append(f"\n## Session {self.id} — model {self.model} — {now()}\n")
        done = [c for c in calls if c["decision"] in ("do", "ask-approved") and not c["is_error"]
                and c["tool"] not in ("read_file", "list_dir", "glob", "grep", "load_skill", "memory_read")]
        refused = [c for c in calls if c["decision"] in ("never", "ask-denied")]

        def fmt(c):
            a = c["args"] if isinstance(c["args"], dict) else {}
            what = a.get("path") or a.get("command") or a.get("name") or a.get("target") or a.get("to") or ""
            return f"{c['tool']} {str(what)[:120]}"
        lines.append(f"- turn {self.turns}: {task.strip().splitlines()[0][:160] if task.strip() else ''}")
        lines.append(f"  - stop: {res.stop_reason}" + (f" ({res.reason[:200]})" if res.reason else ""))
        if done:
            lines.append("  - did: " + "; ".join(fmt(c) for c in done[:20]))
        if refused:
            lines.append("  - refused: " + "; ".join(f"{fmt(c)} [{c['decision']}]" for c in refused[:20]))
        if res.text:
            lines.append("  - said: " + res.text.strip().replace("\n", " ")[:300])
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
