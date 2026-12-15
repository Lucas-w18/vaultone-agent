"""Push a short message to your phone. Configured in <home>/notify.json:

    {"ntfy": "https://ntfy.sh/<a-long-random-topic>"}                 # ntfy app (or your own server)
    {"telegram": {"bot_token": "123:ABC...", "chat_id": "123456789"}}  # a Telegram bot

Both may be set. No file = notifications off. A failed push is logged and
never breaks the run that sent it. The file is host-protected: agents can
neither read the token nor change where messages go.
"""
from __future__ import annotations

import json
import os
import sys

import httpx

MAX = 1500


def config(home: str) -> dict:
    p = os.path.join(home, "notify.json")
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError) as e:
        print(f"notify.json unreadable: {e}", file=sys.stderr)
        return {}


def send(home: str, title: str, text: str, *, client: httpx.Client | None = None) -> int:
    """Returns how many backends accepted the message."""
    cfg = config(home)
    if not cfg:
        return 0
    text = text.strip()[:MAX] or "(no text)"
    own = client is None
    client = client or httpx.Client(timeout=15)
    sent = 0
    try:
        if cfg.get("ntfy"):
            try:
                client.post(cfg["ntfy"], content=text.encode("utf-8"),
                            headers={"Title": title.encode("ascii", "replace").decode()[:120]}).raise_for_status()
                sent += 1
            except Exception as e:
                print(f"notify (ntfy) failed: {e}", file=sys.stderr)
        tg = cfg.get("telegram") or {}
        if tg.get("bot_token") and tg.get("chat_id"):
            try:
                client.post(f"https://api.telegram.org/bot{tg['bot_token']}/sendMessage",
                            json={"chat_id": tg["chat_id"], "text": f"{title}\n\n{text}"}).raise_for_status()
                sent += 1
            except Exception as e:
                print(f"notify (telegram) failed: {type(e).__name__}", file=sys.stderr)   # never print the token
    finally:
        if own:
            client.close()
    return sent
