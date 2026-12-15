"""Telegram: a second front door to the same gateway (OpenClaw/Hermes-style).

Turned on by "telegram" in <home>/notify.json (the same bot that sends
notifications). Only the configured chat_id is served; every other chat is
ignored. Long polling, so no inbound port or webhook is needed.

In the chat:
    any text          -> a turn in your Telegram session (agent mode)
    /new [model|@agent] -> start a fresh session
    /yes  /no         -> answer the approval the agent is waiting on
    /mode, /model, /auto, /undo -> as in the phone app
"""
from __future__ import annotations

import threading
import time

import httpx

from .. import notify

POLL = 50
CHUNK = 3900


class TelegramBridge:
    def __init__(self, gw, token: str, chat_id: str, client: httpx.Client | None = None):
        self.gw, self.chat = gw, str(chat_id)
        self.api = f"https://api.telegram.org/bot{token}/"
        self.http = client or httpx.Client(timeout=POLL + 10)
        self.offset = 0
        self.live = None
        self.waiting: list[str] = []            # pending approval ids, oldest first
        self.stop = threading.Event()

    # ── telegram ────────────────────────────────────────────────────────────
    def say(self, text: str) -> None:
        text = text.strip() or "(empty)"
        for i in range(0, len(text), CHUNK):
            try:
                self.http.post(self.api + "sendMessage", json={"chat_id": self.chat, "text": text[i:i + CHUNK]})
            except httpx.HTTPError:
                pass

    def updates(self) -> list[dict]:
        r = self.http.get(self.api + "getUpdates", params={"timeout": POLL, "offset": self.offset,
                                                             "allowed_updates": '["message"]'})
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

    def handle(self, text: str) -> None:
        text = text.strip()
        cmd, _, arg = text.partition(" ")
        if cmd in ("/yes", "/no"):
            if not self.waiting:
                return self.say("nothing is waiting for approval")
            try:
                self.gw.resolve(self.waiting.pop(0), cmd == "/yes")
            except Exception as e:                   # noqa: BLE001
                self.say(str(e))
            return
        if cmd == "/new":
            self.live = self.gw.create(arg.strip() or None, "agent")
            return self.say(f"new session: {self.live.session.model}")
        if cmd == "/start":
            return self.say("Connected. Send a message to start; /new @agent to talk to one of your agents.")
        live = self.session()
        after = live.next_id()
        try:
            started = self.gw.send(live, text).get("started")
        except Exception as e:                       # noqa: BLE001  (busy, bad command)
            return self.say(str(e))
        if not started:                              # a /command: its answer is already there
            return self.say("\n".join(e["data"].get("text", "") for e in live.wait_events(after, 0)
                                      if e["kind"] == "info"))
        threading.Thread(target=self.relay, args=(live, after), daemon=True, name="tg-relay").start()

    def relay(self, live, after: int) -> None:
        """Forward what matters from one turn: approvals, notices, the answer."""
        deadline = time.monotonic() + 3600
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
                    self.say(d.get("text") or f"(stopped: {d.get('reason') or d.get('stop')})")
                    return

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                for u in self.updates():
                    m = u.get("message") or {}
                    if str((m.get("chat") or {}).get("id")) == self.chat and m.get("text"):
                        self.handle(m["text"])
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
