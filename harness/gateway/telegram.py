"""Telegram: a second front door to the same gateway (OpenClaw/Hermes-style).

Turned on by "telegram" in <home>/notify.json (the same bot that sends
notifications). Only the configured chat_id is served; every other chat is
ignored. Long polling, so no inbound port or webhook is needed.

In the chat:
    any text          -> a turn in your Telegram session (agent mode)
    /new [model|@agent] -> start a fresh session
    /yes  /no         -> answer the approval the agent is waiting on
    /goal [task|stop] -> work until checked, show progress, or stop
    /mode, /model, /auto, /undo -> as in the phone app
    /digest           -> the last 24 hours: what waits for you, what failed, what got done
    @agent text       -> a message for that agent's next run
An agent's question arrives with its options as buttons. Tap one, or use
Telegram's reply on the question to answer in your own words.
"""
from __future__ import annotations

import contextlib
import hashlib
import re
import threading
import time
from pathlib import Path

import httpx

from .. import digest, notify

POLL = 50
CHUNK = 3900
MESSAGE_ID = re.compile(r"^(?:question|message) from @\S+ \((m[0-9a-f]{8})\)\n")       # as inbox.Mailbox titles them


class TelegramBridge:
    def __init__(self, gw, token: str, chat_id: str, client: httpx.Client | None = None):
        self.gw, self.chat = gw, str(chat_id)
        self.api = f"https://api.telegram.org/bot{token}/"
        self.http = client or httpx.Client(timeout=POLL + 10)
        self.offset = 0
        self.live = None
        self.waiting: list[str] = []            # pending approval ids, oldest first
        self.stop = threading.Event()
        self.saved = None
        if hasattr(gw, "project"):
            key = hashlib.sha256(self.chat.encode()).hexdigest()[:16]
            self.saved = Path(gw.project.home, f"telegram-{key}.sid")
            if self.saved.exists():
                from .core import GatewayError
                with contextlib.suppress(OSError, GatewayError):
                    self.live = gw.get(self.saved.read_text(encoding="ascii"))
                    if self.live.session.goal.active:
                        self.forward(self.live, 0)

    # ── telegram ────────────────────────────────────────────────────────────
    def say(self, text: str) -> None:
        text = text.strip() or "(empty)"
        for i in range(0, len(text), CHUNK):
            with contextlib.suppress(httpx.HTTPError):
                self.http.post(self.api + "sendMessage", json={"chat_id": self.chat, "text": text[i:i + CHUNK]})

    def updates(self) -> list[dict]:
        r = self.http.get(self.api + "getUpdates", params={"timeout": POLL, "offset": self.offset,
                                                             "allowed_updates": '["message","callback_query"]'})
        r.raise_for_status()
        out = r.json().get("result") or []
        if out:
            self.offset = out[-1]["update_id"] + 1
        return out

    # ── gateway ─────────────────────────────────────────────────────────────
    def session(self):
        if self.live is None:
            self.live = self.gw.create(None, "agent")
        return self.live

    def on_update(self, u: dict) -> None:
        tap = u.get("callback_query") or {}
        m = tap.get("message") or u.get("message") or {}
        if str((m.get("chat") or {}).get("id")) != self.chat:
            return
        if tap:
            kind, _, rest = (tap.get("data") or "").partition(":")
            mid, _, n = rest.partition(":")
            if kind == "answer" and n.isdigit():
                self.answer(mid, {"option": int(n)})
            with contextlib.suppress(httpx.HTTPError):  # stops the button's spinner; the answer is already in
                self.http.post(self.api + "answerCallbackQuery", json={"callback_query_id": tap.get("id")})
        elif m.get("text"):
            replied = m.get("reply_to_message") or {}
            about = MESSAGE_ID.match(replied.get("text") or "") if (replied.get("from") or {}).get("is_bot") else None
            if about:
                self.answer(about.group(1), {"text": m["text"]})
            else:
                self.handle(m["text"])

    def answer(self, mid: str, form: dict) -> None:
        try:
            self.say(self.gw.answer_message(mid, form)["text"])
        except Exception as e:                       # noqa: BLE001
            self.say(str(e))

    def handle(self, text: str) -> None:
        text = text.strip()
        cmd, _, arg = text.partition(" ")
        if cmd in ("/yes", "/no"):
            if not self.waiting:
                self.say("nothing is waiting for approval")
                return
            try:
                self.gw.resolve(self.waiting.pop(0), cmd == "/yes")
            except Exception as e:                   # noqa: BLE001
                self.say(str(e))
            return
        if cmd == "/new":
            self.live = self.gw.create(arg.strip() or None, "agent")
            if self.saved:
                self.saved.unlink(missing_ok=True)
            self.say(f"new session: {self.live.session.model}")
            return
        if cmd == "/start":
            self.say("Connected. Send a message to start; /new @agent to talk to one of your agents.")
            return
        if cmd == "/digest":
            self.say(digest.render(self.gw.digest()) or "nothing in the last 24 hours")
            return
        live = self.session()
        after = live.next_id()
        try:
            started = self.gw.send(live, text).get("started")
        except Exception as e:                       # noqa: BLE001  (busy, bad command)
            self.say(str(e))
            return
        if self.saved and cmd == "/goal" and started:
            self.saved.write_text(live.session.id, encoding="ascii")
        if not started:                              # a /command: its answer is already there
            self.say("\n".join(e["data"].get("text", "") for e in live.wait_events(after, 0) if e["kind"] == "info"))
            return
        self.forward(live, after)

    def forward(self, live, after):
        threading.Thread(target=self.relay, args=(live, after), daemon=True, name="tg-relay").start()

    def relay(self, live, after: int) -> None:
        """Forward what matters from one turn: approvals, notices, the answer."""
        deadline = time.monotonic() + 7 * 3600
        while time.monotonic() < deadline and not self.stop.is_set():
            for e in live.wait_events(after, 30):
                after = e["id"] + 1
                k, d = e["kind"], e["data"]
                if k == "ask":
                    self.waiting.append(d["id"])
                    self.say(f"Approve {d['tool']}?\n{str(d.get('arguments'))[:600]}\n\n{d.get('reason', '')}\n/yes or /no")
                elif k in ("notice", "error"):
                    self.say(d.get("text") or d.get("error") or "")
                elif k == "info" and d.get("text", "").startswith("waiting for the model"):
                    self.say(d["text"])
                elif k == "done":
                    if d.get("goal"):  # notify.send already delivers the report to this bot
                        return
                    self.say(d.get("text") or f"(stopped: {d.get('reason') or d.get('stop')})")
                    return

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                for u in self.updates():
                    try:
                        self.on_update(u)
                    except Exception as e:           # noqa: BLE001  a bad `/new name` says so, and the messages after it are still read
                        self.say(str(e))
            except Exception:                        # noqa: BLE001  network blips: wait and retry
                self.stop.wait(15)


def start(gw, out=print) -> TelegramBridge | None:
    tg = notify.config(gw.project.home).get("telegram") or {}
    if not (tg.get("bot_token") and tg.get("chat_id")):
        return None
    b = TelegramBridge(gw, tg["bot_token"], tg["chat_id"])
    threading.Thread(target=b.run, daemon=True, name="telegram").start()
    out("telegram: on (chat " + str(tg["chat_id"])[-4:].rjust(len(str(tg["chat_id"])), "*") + ")")
    return b
