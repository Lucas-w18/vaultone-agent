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
import functools
import json
import os
import secrets
from datetime import UTC, datetime

from .loop import INTERRUPTED, MODES, RunResult, mend, run, run_chat, spec_tokens
from .models.client import ModelClient
from .scheduler import SCHEDULED_NOTE
from .shell import middle_out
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
SUMMARY_INSIDE = SUMMARY_PROMPT.replace("the conversation below", "our conversation so far") + "\nCall no tool: write only the summary."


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


def _from_copy(client: ModelClient, old: list[dict]):
    # what is summarized must itself fit the model, or the summary fails and all of it is lost
    return client.complete([{"role": "system", "content": SUMMARY_PROMPT},
                            {"role": "user", "content": middle_out(_render(old), client.cfg.context_length * 2)}])


def compact(client: ModelClient, messages: list[dict], keep_tail: int = KEEP_TAIL, specs: list[dict] | None = None) -> tuple[list[dict], str]:
    """Replace everything between the system prompt and the recent tail with a
    summary. The tail starts at a user message so no tool result is orphaned.
    With `specs`, the tools of this chat, the model is asked inside the chat: it sees every tool result whole and the server
    has the chat read already. From the cut copy it kept 5 of 10 facts, from inside 10 of 10 (12-31)."""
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
    r = client.complete([*messages, {"role": "user", "content": SUMMARY_INSIDE}], specs) if specs else None
    if r is None or r.error or r.tool_calls or r.cut or not r.text.strip():
        r = _from_copy(client, old)
    if r.error or r.cut or not r.text.strip():
        summary = (f"[{len(old)} earlier messages were dropped to fit the context window; "
                   f"summarization failed: {r.error or ('summary cut off' if r.cut else 'empty summary')}]")
        reason = "truncated (summary failed)"
    else:
        summary = r.text.strip()
        reason = f"summarized {len(old)} messages"
    note = {"role": "user", "content": f"[Summary of the earlier conversation]\n{summary}"}
    if tail and tail[0]["role"] == "user":
        first = tail[0]
        tail = [{**first, "display": first.get("display", first.get("content")),
                 "content": note["content"] + "\n\n" + (first.get("content") or "")}] + tail[1:]
        return head + tail, reason
    return head + [note] + tail, reason


def _record(ev) -> bool:
    if isinstance(ev, dict) and ev.get("type") == "snapshot":
        return isinstance(ev.get("messages"), list) and all(isinstance(m, dict) and "role" in m for m in ev["messages"])
    return isinstance(ev, dict) and (ev.get("type") != "message" or isinstance(ev.get("message"), dict) and "role" in ev["message"])


def _records(f):
    """Resume, search and the chat list must count a waiting request exactly once."""
    waiting = None
    for line in f:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not _record(ev):
            continue
        kind = ev.get("type")
        if waiting:
            if kind == "snapshot" and "points" in ev:
                waiting = None                       # taken back
            elif ev.get("resumed") or kind in ("waiting", "message"):
                msg = ev.get("message") or {}
                if not ev.get("resumed") and msg.get("role") == "user" and msg.get("content") == waiting["message"]["content"]:
                    ev["waiting"] = False        # its turn came
                else:
                    yield waiting
                waiting = None
        if kind == "waiting" and ev.get("text"):
            msg = {"role": "user", "content": str(ev["text"])}
            if ev.get("images"):
                msg["images"] = ev["images"]
            waiting = {"type": "message", "message": msg, "waiting": True}
        else:
            yield ev
    if waiting:
        yield waiting


@functools.lru_cache(maxsize=1024)
def _row(path: str, _changed: int, _size: int) -> dict:
    """What a list of chats says about one. The app asks every few seconds and nearly all are as they were."""
    first_user, last, model, mode, n, scheduled = "", "", "", "agent", 0, False
    folder = ""
    with open(path, "rb") as f:
        for ev in _records(f):
            if ev.get("type") in ("meta", "mode", "model"):
                folder = ev.get("cloud", {}).get("folder", folder)
                model = ev.get("model", model)
                mode = ev.get("mode") if ev.get("mode") in MODES else mode
            elif ev.get("type") == "message":
                n += 1
                role, text = ev["message"].get("role"), ev["message"].get("display", ev["message"].get("content"))
                if role == "user" and not first_user:
                    first_user = (text or "")[:80]
                    scheduled = SCHEDULED_NOTE in (text or "")
                if role in ("user", "assistant") and isinstance(text, str) and text.strip():
                    last = text
            elif ev.get("type") == "snapshot" and "points" in ev:            # rewound: what came after is not what this chat says last
                n = len(ev["messages"])
                if not n:
                    first_user, scheduled = "", False
                last = next((text for m in reversed(ev["messages"]) if m.get("role") in ("user", "assistant")
                             and (text := m.get("display", m.get("content")))), "")
    return {"id": os.path.basename(path)[:-6], "model": model, "mode": mode, "messages": n, "first": first_user, "last": " ".join(last[:400].split()), "scheduled": scheduled,
            **({"folder": folder} if folder else {})}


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
        from .goals import Goal
        self.goal = Goal(self)
        self.turns = 0
        self._recovered = False
        self.workspace = ""                            # the folder a terminal chat was started in
        self.cloud: dict | None = None
        self.compactions = 0
        self.points: list[tuple[str, str]] = []       # the person's messages, each with the files as they were before it
        self.scale = 1.0      # real tokens per estimated one, as the server last counted: code packs ~1.3x more than 4 chars a token

    # ── persistence ──────────────────────────────────────────────────────────
    def _write(self, obj: dict) -> None:
        if self._recovered:                    # a new turn can say the very same words, or compact the recovered chat
            obj = dict(obj, resumed=True)
        with open(self.path, "x" if obj["type"] == "meta" else "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self._recovered = False

    def waits(self, text: str, images: list | None = None) -> None:
        """Written before the turn has the card and the model: a restart in those minutes lost what the person had sent."""
        self._write({"type": "waiting", "text": text, **({"images": images} if images else {})})

    @classmethod
    def create(cls, sessions_dir: str, model: str, system_prompt: str, mode: str = "agent",
               workspace: str = "", *, cloud: dict | None = None) -> Session:
        """`workspace`: the folder a terminal chat was started in, for `vaultone --continue`."""
        while True:
            s = cls(sessions_dir, model, mode=mode)
            try:
                s._write({"type": "meta", "id": s.id, "model": model, "created": now(), "mode": mode,
                          **({"cloud": cloud} if cloud else {}),
                          **({"workspace": workspace} if workspace else {})})
                break
            except FileExistsError:  # two chats picked the same four digits in one second
                continue
        s.cloud = cloud
        s.messages = [{"role": "system", "content": system_prompt}]
        return s

    @classmethod
    def resume(cls, sessions_dir: str, sid: str, system_prompt: str, *, history: list | None = None) -> Session:
        """For editor replay, keep the full conversation across compactions. A rewind still discards its tail."""
        path = os.path.join(sessions_dir, f"{sid}.jsonl")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"no session {sid!r} in {sessions_dir}")
        s = cls(sessions_dir, "", sid)
        msgs: list[dict] = []
        files = None
        with open(path, "rb") as f:
            for ev in _records(f):
                s._recovered = ev.get("waiting", False)
                if ev.get("type") == "meta":
                    s.cloud = ev.get("cloud")
                    s.model, s.workspace = ev.get("model", ""), ev.get("workspace") or ""
                    s.mode = ev.get("mode") if ev.get("mode") in MODES else "agent"
                elif ev.get("type") == "cloud":
                    s.cloud = ev["cloud"]
                elif ev.get("type") == "mode" and ev.get("mode") in MODES:
                    s.mode = ev["mode"]
                elif ev.get("type") == "model" and ev.get("model"):
                    s.model = ev["model"]
                elif ev.get("type") == "files":
                    files = ev.get("sha") or ""
                elif ev.get("type") == "message":
                    msg = ev["message"]
                    if (files is not None or "waiting" in ev) and msg.get("role") == "user":
                        s.points.append((msg.get("content") or "", files or ""))
                        files = None
                        # Only a new turn needs a closing answer. The harness also writes user prompts within a turn.
                        for log in (msgs, history):
                            if log and log[-1]["role"] == "user":
                                log.append({"role": "assistant", "content": INTERRUPTED})
                    if "prompt" in ev:
                        msg = dict(msg, display=msg["content"], content=ev["prompt"])
                    msgs.append(msg)
                    if history is not None:
                        history.append(msg)
                    s.turns += ev["message"].get("role") == "user"
                elif ev.get("type") == "snapshot":
                    msgs = list(ev["messages"])
                    if "points" in ev:
                        files = None
                        if history is not None:
                            history[:] = msgs
                        s.points = [tuple(p) for p in ev["points"]]
                    else:
                        s.compactions += 1
            torn = False
            if f.tell():
                f.seek(-1, os.SEEK_END)
                torn = f.read(1) != b"\n"
        if torn:                # the next line written must not join the torn one
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n")
        s.messages = [{"role": "system", "content": system_prompt}] + [m for m in msgs if m.get("role") != "system"]
        if not s.cloud:
            mend(s.messages)
        if history is not None:
            mend(history)
        return s

    @staticmethod
    def latest(sessions_dir: str, workspace: str) -> str | None:
        """The id of the last terminal chat in this folder."""
        if not os.path.isdir(sessions_dir):
            return None
        with os.scandir(sessions_dir) as entries:
            files = [(e.stat().st_mtime_ns, e.name) for e in entries if e.name.endswith(".jsonl")]
        for _, name in sorted(files, reverse=True):
            with contextlib.suppress(FileNotFoundError):
                with open(os.path.join(sessions_dir, name), "rb") as f:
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
            sizes = {e.name: ((st := e.stat()).st_mtime_ns, st.st_size) for e in entries if e.name.endswith(".jsonl")}
        files = [(n, ns // 10**9) for n, (ns, _) in sizes.items()]
        # The phone sorts by whole seconds, keeping reverse filename order on ties.
        files.sort(reverse=True)
        if newest is not None:
            files.sort(key=lambda f: f[1], reverse=True)
        for name, updated in files[:newest]:
            with contextlib.suppress(FileNotFoundError):  # deleted since scandir
                out.append(dict(_row(os.path.join(sessions_dir, name), *sizes[name]), updated=updated))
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
    def maybe_compact(self, client: ModelClient, overhead: int = 0, *, force: bool = False, specs: list[dict] | None = None) -> str | None:
        """Summarize the older messages once the context is nearly full. `overhead`: tokens of the tool list `specs`."""
        used, size = (estimate_tokens(self.messages) + overhead) * self.scale, client.cfg.context_length
        if not force and used < int(size * COMPACT_AT):
            return None
        self.messages, reason = compact(client, self.messages, specs=specs if used < size * 0.9 else None)       # the summary needs room too
        self.compactions += 1
        self._write({"type": "snapshot", "messages": self.messages[1:], "reason": reason, "ts": now()})
        return reason

    def moment(self, text: str, nth: int = 1) -> tuple[int, str]:
        """Where the person said this (the nth time, counted from the end) and the files as they were before it, "" if not kept."""
        said = [i for i, m in enumerate(self.messages) if m.get("role") == "user" and (m.get("display", m.get("content")) or "") == text]
        kept = [i for i, (t, _) in enumerate(self.points) if t == text]
        if not 1 <= nth <= len(said):
            raise LookupError("that message is not in this chat any more: older ones were summarized")
        return said[-nth], self.points[kept[-nth]][1] if nth <= len(kept) else ""

    def rewind(self, text: str, nth: int = 1) -> None:
        """Forget that message and everything after it. The file only grows: what was said stays in it."""
        at, _ = self.moment(text, nth)
        kept = [i for i, (t, _) in enumerate(self.points) if t == text]
        self.points = self.points[:kept[-nth]] if nth <= len(kept) else []
        self.messages = self.messages[:at]
        self._write({"type": "snapshot", "messages": self.messages[1:], "points": self.points, "reason": "rewound", "ts": now()})

    def run_turn(self, client: ModelClient, dispatcher: Dispatcher | None, user_text: str, *,
                 images: list | None = None,
                 step_cap: int = 25, on_event=None, handoff_path: str | None = None, review=None,
                 stream: bool = False, files: str = "", goal_input: str | None = None) -> RunResult:
        """`files`: the workspace as it was before this turn, from checkpoint(). `goal_input`: what the person wrote, where `user_text` is a goal's prompt."""
        agent = self.mode != "chat"
        if agent and dispatcher is None:
            raise ValueError("agent mode needs a dispatcher (the gate)")
        specs = dispatcher.specs() if agent else None
        if self.messages and self.messages[-1]["role"] == "user":  # a failed request had no answer
            mend(self.messages)
        self.maybe_compact(client, spec_tokens(specs) if agent else 0, specs=specs)
        saved = len(self.messages)

        def save() -> None:
            nonlocal saved
            for m in self.messages[saved:]:
                # The owner did not write the checker feedback. Keep it out of learning and the phone transcript.
                if goal_input is not None and m["role"] == "user":
                    m["display"] = goal_input if m is request else ""
                    self._write({"type": "message", "message": dict(m, content=m["display"]), "prompt": m["content"]})
                else:
                    if goal_input is not None and m["role"] == "assistant" and not m.get("tool_calls"):
                        m["display"] = ""
                    self._write({"type": "message", "message": m})
            saved = len(self.messages)

        overhead = spec_tokens(dispatcher.specs()) if agent else 0

        def on(kind: str, data: dict) -> None:
            nonlocal saved
            if kind == "assistant" and (used := (data.get("usage") or {}).get("input_tokens")):
                self.scale = max(1.0, used / max(1, estimate_tokens(self.messages[:-1]) + overhead))
            if kind == "compacted":              # the loop summarized in the middle of a turn: what was written no longer matches
                self.compactions += 1
                self._write({"type": "snapshot", "messages": self.messages[1:], "reason": data.get("reason", ""), "ts": now()})
                saved = len(self.messages)
            if kind in ("thinking", "assistant", "tool"):  # a stop in the next call must not lose this result
                save()
            if on_event:
                on_event(kind, data)
        if goal_input != "":                     # the later rounds of a goal are nobody's message
            self.points.append((goal_input or user_text, files))
            self._write({"type": "files", "sha": files})
        request = {"role": "user", "content": user_text, **({"images": images} if images else {})}
        self.messages.append(request)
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
            with contextlib.suppress(OSError):   # a log: failing here, a finished answer became an error and a scheduled agent did it all again
                self.append_handoff(handoff_path, user_text, res, calls)
        return res

    def close(self, state_path: str, last: RunResult | None = None) -> None:
        """Session end: rewrite the state.md snapshot (model, session, last stop)."""
        from .state import write_snapshot
        with contextlib.suppress(OSError):       # a summary for people: failing here, a scheduled agent did its work again
            write_snapshot(state_path, model=self.model, session=self.id,
                           stop=last.stop_reason if last else "no turns",
                           reason=(last.reason if last else "") or "")
        self._write({"type": "close", "ts": now()})

    def append_handoff(self, path: str, task: str, res: RunResult, calls: list[dict]) -> None:
        """Append-only. The harness writes it; the model cannot (it is outside
        the workspace, so the gate's built-in rule blocks model writes)."""
        if os.path.isfile(path) and os.path.getsize(path) > HANDOFF_MAX:      # whole and unchanged, beside the new one; search_sessions finds what was said
            old = os.path.join(os.path.dirname(path), "history", f"HANDOFF-{now()[:19].replace(':', '')}-{secrets.token_hex(4)}.md")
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
