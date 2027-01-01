"""Push a short message to your phone. Configured in <home>/notify.json:

    {"ntfy": "https://ntfy.sh/<a-long-random-topic>"}                 # ntfy app (or your own server)
    {"telegram": {"bot_token": "123:ABC...", "chat_id": "123456789"}}  # a Telegram bot

Both may be set. No file = notifications off. "detail": false keeps message
text off the ntfy relay: the phone gets the title and opens VaultOne to read it. A failed push is logged and
never breaks the run that sent it. The file is host-protected: agents can
neither read the token nor change where messages go.

What can't wait is sent at once: approvals, questions, urgent messages. The
rest goes into one message a day (digest.py), at 08:00 or at "digest": "18:30"
in the same file. "digest": false sends everything at once.
"""
from __future__ import annotations

import json
import os
import re
import sys

import httpx

from .instructions import read_text

MAX = 1500
DIGEST_AT = "08:00"


def config(home: str) -> dict:
    p = os.path.join(home, "notify.json")
    if not os.path.isfile(p):
        return {}
    try:
        cfg = json.loads(read_text(p)) or {}
        if not isinstance(cfg, dict) or not isinstance(cfg.get("telegram") or {}, dict):
            raise ValueError('it needs {"ntfy": address} or {"telegram": {"bot_token": ..., "chat_id": ...}}')
        return cfg
    except (OSError, ValueError) as e:
        print(f"notify.json unreadable: {e}", file=sys.stderr)
        return {}


def digest_at(home: str) -> str:
    """When the daily digest goes out, as HH:MM; "" if it is off or there is no phone to send it to."""
    cfg = config(home)
    at = cfg.get("digest", True)
    if not (cfg.get("ntfy") or cfg.get("telegram")) or at is False:
        return ""
    if isinstance(at, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        return at
    if at is not True:
        print(f'notify.json: "digest" must be a time like "08:00" or false, not {at!r}; using {DIGEST_AT}',
              file=sys.stderr)
    return DIGEST_AT


def later(home: str, title: str, text: str) -> None:
    """News that can wait. The digest reads it from its own records, so it is pushed only if the digest is off."""
    if not digest_at(home):
        send(home, title, text)


def send(home: str, title: str, text: str, *, client: httpx.Client | None = None,
         buttons: list[tuple[str, str]] | None = None) -> int:
    """Returns how many backends accepted the message. buttons: (label, callback data), shown by Telegram only:
    an ntfy topic is no place for anything that can answer on your behalf."""
    cfg = config(home)
    if not cfg:
        return 0
    text = text.strip()[:MAX] or "(no text)"
    own = client is None
    client = client or httpx.Client(timeout=15)
    sent = 0
    try:
        if cfg.get("ntfy"):
            body = text if cfg.get("detail", True) else "Open VaultOne to read it."
            try:
                client.post(cfg["ntfy"], content=body.encode("utf-8"),
                            headers={"Title": title.encode("ascii", "replace").decode()[:120]}).raise_for_status()
                sent += 1
            except Exception as e:
                print(f"notify (ntfy) failed: {e}", file=sys.stderr)
        tg = cfg.get("telegram") or {}
        if tg.get("bot_token") and tg.get("chat_id"):
            body = {"chat_id": tg["chat_id"], "text": f"{title}\n\n{text}"}
            if buttons:
                body["reply_markup"] = {"inline_keyboard": [[{"text": label, "callback_data": data}]
                                                            for label, data in buttons]}
            try:
                client.post(f"https://api.telegram.org/bot{tg['bot_token']}/sendMessage", json=body).raise_for_status()
                sent += 1
            except Exception as e:
                print(f"notify (telegram) failed: {type(e).__name__}", file=sys.stderr)   # never print the token
    finally:
        if own:
            client.close()
    return sent
