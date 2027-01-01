"""Every file VaultOne keeps, damaged the way a power cut, a full disk or a slip of the hand damages it: the app starts, every screen answers, the
schedule goes on."""
import contextlib
import http.client
import json
import os
import socket
import struct
import threading

import pytest

from harness import gpu
from harness.app import Project
from harness.gateway.security import Auth, allowed_hosts
from harness.gateway.server import ROUTES, build_servers
from harness.models import ConfigError
from harness.scheduler import Scheduler, load_prompt_jobs
from tests.test_gateway import TOKEN, make_gw, project  # noqa: F401

DAMAGE = {"empty": b"", "cut": b'{"a": [1, {"b', "zeros": b"\0" * 300, "bytes": b"\xff\xfe\xfa\x80", "null": b"null", "list": b"[]", "rows": b"[1, null, \"x\", {}]",
          "text": b'"x"', "number": b"7", "other": b'{"jobs": 7, "x": null, "items": [null, 3]}', "lines": b'null\n7\n[]\n"x"\n{}\n{"at": "x", "ts": null, "id": 5}\n{"cut'}
KEPT = ["gpu-log.jsonl", "schedule_state.json", "schedule_log.jsonl", "digest.json", "edits.jsonl", "learn_state.json", "scout_state.json", "studio-jobs.json",
        "speed.json", "cloud.json", "full_access.json", "terminal.json", "recap_one.json", "workspace.txt", "state.md", "taste.md", "HANDOFF.md", "board.md", "lessons.jsonl",
        "evals/results.jsonl", "running/_one.json", "live/one.jsonl", "model.lock.user",
        "model.lock.line", "model.lock.owner", "agent-inbox/one/1.json", "minds/.rooms/den.jsonl", "minds/.rooms/den.next", "sessions/20270101-000000-aaaa.jsonl", "sessions.db",
        "MEMORY.md", "USER.md", "SOUL.md", "agents/one.md"]
WRITTEN = ["models.yaml", "mcp.json", "media.json", "notify.json", "sandbox.json", "schedule.yaml", "hooks.json", "scout.json", "AGENTS.md"]      # by the owner, by hand
PAGES = [p.replace("/agents/<name>", "/agents/one").replace("<name>", "den") for (m, p) in ROUTES if m == "GET" and not any(x in p for x in ("<id>", "<file", "<key>", "events"))]


def look(home, models=None):
    """Start the app as it starts in the morning, open every screen, let the schedule look once. What went wrong, as text."""
    bad = []
    try:
        p = Project.at(str(home))
        gw, _ = make_gw(p, [])
    except ConfigError:                                       # says which file, and what to do
        return []
    except Exception as e:
        return [f"start: {type(e).__name__}: {e}"]
    auth, stop = Auth(TOKEN, set()), threading.Event()
    (srv,) = build_servers(gw, auth, ["127.0.0.1"], 0, stop)
    port = srv.server_address[1]
    auth.set_hosts(allowed_hosts(["127.0.0.1"], port))
    threading.Thread(target=srv.serve_forever, args=(.01,), daemon=True).start()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        for page in PAGES:
            try:
                c.connect()                                   # dropped at once when read: 17,000 that lingered for two minutes used up every port Windows has
                c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
                c.request("GET", page, headers={"Cookie": f"vaultone_gw={auth.cookie_value}"})
                r = c.getresponse()
                body = r.read()
                if r.status >= 500 or r.status == 401:
                    bad.append(f"{page}: {r.status} {body[:150]!r}")
            except Exception as e:
                bad.append(f"{page}: {type(e).__name__}")
            finally:
                c.close()
    finally:
        stop.set()
        srv.shutdown()
        srv.server_close()
    try:
        for job in (s := Scheduler(load_prompt_jobs(p, warn=str), str(home / "schedule_state.json"), str(home / "schedule_log.jsonl"))).jobs:
            s.next_run(job)
        gpu.spent(str(home))
        gpu.allowance(str(home), ["@one"], 1)
    except Exception as e:
        bad.append(f"schedule: {type(e).__name__}: {e}")
    return bad


@pytest.mark.parametrize("name", KEPT + WRITTEN)
def test_one_damaged_file_stops_nothing(project, temp_home, name, monkeypatch):  # noqa: F811
    damage(temp_home, name, monkeypatch)


def damage(temp_home, name, monkeypatch):
    (temp_home / "agents").mkdir(exist_ok=True)
    (temp_home / "agents" / "one.md").write_text("---\nisolated: true\npermissions: auto\nroom: den\nevery: 4h\ngpu_hours: 1\ntask: Free time.\n---\nYou are one.", encoding="utf-8")
    monkeypatch.delenv("VAULTONE_CARD", raising=False)
    monkeypatch.chdir(temp_home)                              # a damaged workspace.txt names a folder, and it is made
    at = temp_home / name
    at.parent.mkdir(parents=True, exist_ok=True)
    bad = {}
    for kind, data in DAMAGE.items():
        at.write_bytes(data)
        errors = temp_home / "errors.log"
        with contextlib.suppress(OSError):
            errors.unlink()
        if got := look(temp_home):
            if errors.is_file():
                got.append([x for x in errors.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][-4:])
            bad[kind] = got
    assert not bad, json.dumps({name: bad}, indent=1)


def test_a_typo_in_the_schedule_costs_only_its_own_jobs_and_a_damaged_list_of_jobs_is_kept(project, temp_home):  # noqa: F811
    from harness.gateway.studio import Studio
    (temp_home / "agents").mkdir(exist_ok=True)
    (temp_home / "agents" / "one.md").write_text("---\npermissions: auto\nevery: 4h\ntask: Look around.\n---\nYou are one.", encoding="utf-8")
    (temp_home / "schedule.yaml").write_text("jobs: [", encoding="utf-8")
    said = []
    assert [j.name for j in load_prompt_jobs(Project.at(str(temp_home)), warn=said.append)] == ["@one"] and "schedule.yaml" in said[0]
    (temp_home / "studio-jobs.json").write_bytes(b'[{"id": "a", "status": "done"')
    Studio(str(temp_home), lambda job: str(temp_home))
    assert (temp_home / "studio-jobs.json.damaged").read_bytes().startswith(b'[{"id": "a"')


def test_a_bad_edit_keeps_the_jobs_and_is_named_once(temp_home):
    temp_home.mkdir(exist_ok=True)
    looks = []

    def reload():
        looks.append(1)
        raise ValueError("line 3: what is this?")
    s = Scheduler([], str(temp_home / "schedule_state.json"), reload=reload, sleep=lambda _: None)
    s.run_forever(stop=lambda: len(looks) >= 3)
    assert (temp_home / "errors.log").read_text(encoding="utf-8").count("ValueError: line 3") == 1


def test_a_search_of_a_whole_drive_ends_and_says_so(project, monkeypatch):  # noqa: F811
    from harness import tools
    d = project.dispatcher(project.skills())
    for n in ("one", "two"):
        os.makedirs(os.path.join(d.workspace, n))
        with open(os.path.join(d.workspace, n, "a.txt"), "w") as f:
            f.write("fog")
    monkeypatch.setattr(tools, "GREP_SECONDS", -1)
    assert "stopped after" in d._t_grep("fog") and "stopped after" in d._t_grep("fog", include="*.py")
