"""The first screen of the app: the main chat and every agent like contacts, with what each is doing and whether it waits for you."""
from __future__ import annotations

import re

from .. import inbox, live
from ..helper_apps import brains
from ..room import Room
from . import cloud_chat, dashboard

LINE = 140
_NOTES = re.compile(r" \[(?:memory|the harness saw): .*", re.S)      # what scheduler.py adds behind a run's own words
_SAY = re.compile(r'^\s*(?:```(?:json)?\s*)?\{\s*"say"\s*:\s*"((?:[^"\\]|\\.)*)', re.S)      # an agent that answers in JSON, cut off or whole
_MARKS = re.compile(r"\*\*|(?<!\w)\*(?=[\w\"“‘'])|(?<=[\w\"”’'.!?])\*(?!\w)|`+|(?<!\w)__(?=\w)|(?<=\w)__(?!\w)|(?:^|(?<=\n)|(?<=: ))(?:#{1,6}|[-*>])\s+")


def _preview(text: str) -> str:
    """One line in plain words: marks, the notes for the record and an agent's JSON stood in the list as they are (12-31)."""
    if said := _SAY.match(text):
        text = re.sub(r"\\(.)", lambda m: " " if m[1] in "nrt" else m[1], said[1])
    return " ".join(_MARKS.sub("", re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", _NOTES.sub("", text))).split())


def _said(run: dict | None) -> str:
    text = str((run or {}).get("result") or (run or {}).get("error") or "").partition(": ")
    return " ".join((text[2] if text[0] == "done" else "".join(text)).replace("HEARTBEAT_OK", "Nothing to report").split())


def _groups(gw, rows: list[dict]) -> list[dict]:
    """A group chat for the sealed agents of each room."""
    names, works, rooms = {r["who"]: r["name"] for r in rows}, {r["who"] for r in rows if r["state"] == "works"}, {}
    for a in gw.project.agents()[0].values():
        if a.room:
            rooms.setdefault(a.room, []).append("@" + a.name)
    out = []
    for room, who in rooms.items():
        if len(who) < 2:
            continue
        last, busy = next(iter(Room(gw.project.home, room).notes()[-1:]), None), [n for n in who if n in works]
        line = (("You" if last["from"] == inbox.YOU else names.get("@" + last["from"], last["from"])) + ": " + _preview(last["text"])) if last else ""
        out.append({"who": "#" + room, "name": " & ".join(names[n] for n in who), "about": "A group chat: what you write, each of them answers", "sid": None,
                    "line": " and ".join(names[n] for n in busy) + " at work" if busy else line[:LINE], "ts": last["ts"] if last else 0, "state": "works" if busy else "rest",
                    "run": None, "every": "", "next": None, "isolated": True, "mode": "agent", "auto": False, "group": {n[1:]: names[n] for n in who}})
    return out


def contacts(gw) -> dict:
    """{"contacts": [...], "doing": what each tool is called in plain words}. The main chat first, then who needs you or spoke last."""
    asks = {p.sid: p.action for p in list(gw._pending.values())}
    works = {sid for sid, x in list(gw._live.items()) if x.working}
    talks: dict[str, dict] = {}
    # the talk that waits for you, else the one at work, else the last: an older one's question was hidden behind a newer chat until it ran out
    for s in sorted(gw.sessions(), key=lambda s: 0 if s["id"] in asks else 1 if s["id"] in works else 2):
        if not s["scheduled"]:
            talks.setdefault(s["model"] if s["model"].startswith("@") or "folder" in s else "", s)
    letters = {"@" + m["from"]: m for m in inbox.unread(gw.project.home, inbox.YOU)}      # the newest from each
    runs: dict[str, dict] = {}
    for r in dashboard.runs(gw.project.home, None, 500):
        runs.setdefault(r.get("job"), r)

    def row(who: str, name: str, about: str, **more) -> dict:
        talk, run, running = talks.get(who), runs.get(who) if who else None, bool(who and gw.scheduler and gw.scheduler.running == who)
        sid = talk["id"] if talk else None
        line, ts = (_preview(talk["last"]), talk["updated"]) if talk else ("", 0)
        if run and (at := dashboard.stamp(run.get("ts"))) > ts:
            line, ts = _preview(_said(run)) or line, at
        state = "rest" if not run or run.get("ok") or ts != dashboard.stamp(run.get("ts")) else "failed"
        if sid in works:
            state, line = "works", "Working on your message"
            goal = gw._live[sid].session.goal
            if goal.active:
                line = f"Working on your goal, round {max(1, goal.p.number)}"
        elif running:
            state, line = "works", live.now(live.read(gw.project.home, who), live.latest_stage(gw._ws(who[1:])))
        if sid in asks:
            state, line = "asks", "Wants your OK: " + live.PLAIN.get(asks[sid]["tool"], asks[sid]["tool"]).lower()
        elif letter := letters.get(who):
            state, line, ts = "asks", _preview(letter["text"]), max(ts, letter["ts"])
        return {"who": who, "name": name, "about": about, "sid": sid, "line": line[:LINE], "ts": ts, "state": state,
                "run": {"ts": dashboard.stamp(run.get("ts")), "ok": bool(run.get("ok")), "text": _said(run)[:2000]} if run else None, **more}
    agents = [row("@" + a.name, (a.name[:1].upper() + a.name[1:]).replace("-", " "), a.about(), every=a.every or "", at=a.at, on=[{k: v} for k, v in a.on], next=gw._next("@" + a.name), isolated=a.isolated, mode=a.mode, auto=a.auto)
              for a in gw.project.agents()[0].values()]
    agents.extend(_groups(gw, agents))
    left = cloud_chat.limits(gw) if gw.apps else {}
    agents.extend(row(key, cloud_chat.label(gw.apps, key), "Works in your project, on your subscription",
                      every="", next=None, isolated=False, mode="agent", auto=False, provider="cloud",
                      brains=brains(key) if key in cloud_chat.LABELS else app["brains"], limits=left.get(key, [])) for key, app in gw.apps.items())
    agents.sort(key=lambda r: ({"asks": 0, "works": 1}.get(r["state"], 2), -r["ts"], r["name"]))
    bare = gw.bare
    main = row("", "VaultOne", "Needs a model first: type `vaultone setup` in a terminal" if bare else "Does everything, and calls the others",
               every="", next=None, isolated=False, mode="agent", auto=gw.project.full_access(), bare=bare)
    # without a model of its own only the apps can answer: they come first, and nobody meets an agent that can't
    contacts = [*(a for a in agents if a.get("provider") == "cloud"), main] if bare else [main, *agents]
    return {"contacts": contacts, "doing": live.PLAIN,
            "warnings": [*gw.project.agents()[1], *gw.acp_warnings]}
