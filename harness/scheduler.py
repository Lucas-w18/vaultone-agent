"""Wake-up loop: run jobs by time or event, one at a time.

Last-run times, observations and pending events persist in a JSON
file, so a restart neither re-runs everything at once nor forgets a job. A job
that raises is logged and retried with backoff; it never kills the loop. One
scheduler per state file (an OS file lock), so two copies cannot double-run.

    harness wake            runs the prompt jobs in <home>/schedule.yaml:

    jobs:
      - name: morning-check
        every: 1d                      # s / m / h / d
        prompt: "Read state.md and list what is left to do."
        model: build_model             # optional, default model otherwise
        push: now                      # optional: its answer skips the daily digest

Agents with a schedule and `task:` (<home>/agents/*.md) are jobs too, named
@agent. Jobs run unattended through the normal gate. Nobody is there to
answer an Ask, so every Ask is denied and lands in HANDOFF.md as refused,
unless the agent has `permissions: auto` (every Ask approved; Nevers still refuse).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from . import events, inbox, notify
from .agents import after_cycle, clock_time, triggers
from .instructions import read_text
from .room import CHECK_IN_STEPS, Room
from .state import _atomic_write, append_row

_EVERY = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*$")
DAY = 86400.0
_UNIT = {"": 1, "s": 1, "m": 60, "h": 3600, "d": DAY}


def parse_every(v) -> float:
    if type(v) in (int, float) and v > 0:
        return float(v)
    m = _EVERY.match(str(v))
    if not m or float(m.group(1)) <= 0:
        raise ValueError(f"bad interval {v!r} (use e.g. 90s, 15m, 6h, 1d)")
    return float(m.group(1)) * _UNIT[m.group(2)]


def next_at(hhmm: str, after: float) -> float:
    """The first time the local clock shows hhmm after `after`."""
    day = time.localtime(after)
    hour, minute = map(int, hhmm.split(":"))

    def slot(offset):
        # Libc can pick either occurrence in autumn and can move a missing spring time backwards. A Mac in a zone
        # that never had summer time refuses dst=1 altogether.
        times = []
        for dst in (-1, 0, 1):
            with contextlib.suppress(OverflowError):
                times.append(time.mktime((day.tm_year, day.tm_mon, day.tm_mday + offset, hour, minute, 0, 0, 0, dst)))
        times.sort()
        return next((t for t in times if time.localtime(t)[3:5] == (hour, minute)), times[-1])
    today = slot(0)
    return today if today > after else slot(1)


@dataclass
class Job:
    name: str
    every: float                       # seconds between successful runs, zero for events alone
    fn: Callable[[], object]           # its return value is logged (str() of it, clipped)
    backoff: float = 300.0             # first retry after a failure; doubles, capped at `every`
    woken: Callable[[float], bool] | None = None   # (last start) -> was an early run asked for since then?
    at: str = ""                       # HH:MM: after a success, run at that local time instead of after `every`
    gpu: bool = False                  # needs the GPU: not started while the owner has paused it
    eases: bool = False                # comes less often while it finds nothing to do
    on: tuple = ()
    dispatcher: Callable | None = None
    details: str = ""
    isolated: bool = False
    rest: Callable[[float], float] | None = None   # (when it is due) -> when its share of the card for the day and the work of others allow it


QUIET = "HEARTBEAT_OK"
PATIENCE = 6 * 3600.0                  # how long an agent for the off time lets a busy card go first
QUIET_RUNS, QUIET_MOST = 3, 6 * 3600.0     # an agent with an empty queue came every hour: 74 of 75 runs for nothing, 14 minutes in the line each, the others behind it (12-28)
RESULT_CHARS = 1500                    # of each run's result, in the log that the app and the digest read


class SchedulerBusy(RuntimeError):
    pass


class _Lock:
    """Exclusive, non-blocking OS lock on a file; released when the process dies."""
    def __init__(self, path: str):
        self.path, self.f = path, None

    def __enter__(self):
        self.f = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            raise SchedulerBusy(f"another scheduler holds {self.path}") from None
        return self

    def __exit__(self, *exc):
        self.f.close()


class Scheduler:
    def __init__(self, jobs: list[Job], state_path: str, log_path: str | None = None, *,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 reload: Callable[[], list[Job]] | None = None, paused: Callable[[], object] = lambda: False):
        names = [j.name for j in jobs]
        if len(set(names)) != len(names):
            raise ValueError("job names must be unique")
        self.jobs, self.state_path, self.log_path = jobs, state_path, log_path
        self.clock, self.sleep, self.reload, self.paused = clock, sleep, reload, paused
        self.state = self._load()
        self._waiting_since = {}
        self.running: str | None = None                   # the job running right now (for the dashboard)
        self._wake = threading.Event()
        self._state_lock = threading.Lock()

    def run_soon(self, name: str) -> None:
        """Make a job due now ("Run now" on the phone); the loop wakes for it."""
        if name not in {j.name for j in self.jobs}:
            raise KeyError(name)
        with self._state_lock:
            self.state[name] = {**self.state.get(name, {}), "manual": True, "ok": True, "failures": 0}
            self._save()
        self._wake.set()

    def look(self) -> None:
        """Somebody waits: see now who is due, not at the next round."""
        self._wake.set()

    def from_now(self, name: str) -> None:
        """A job somebody just made or moved waits for its time; one without a past would run at once."""
        with self._state_lock:
            self.state[name] = {"last": self.clock(), "ok": True}
            self._save()
        self._wake.set()

    def wake(self) -> None:
        """Look at the schedule now instead of after the current sleep."""
        self._wake.set()

    def _nap(self, seconds: float) -> None:
        if self.sleep is time.sleep:                      # the real loop: sleep, but wake for run_soon
            self._wake.wait(seconds)
            self._wake.clear()
        else:
            self.sleep(seconds)

    def _load(self) -> dict:
        try:
            data = json.loads(read_text(self.state_path))
            if not isinstance(data, dict):
                return {}
            return {name: s for name, s in data.items() if isinstance(s, dict) and isinstance(s.get("last", 0), (int, float))}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        _atomic_write(self.state_path, json.dumps(self.state, separators=(",", ":")))

    def next_run(self, job: Job) -> float | None:
        s = self.state.get(job.name, {})
        last = s.get("last", 0)
        if s.get("manual") or job.woken and job.woken(last):    # somebody asked for it: that does not wait out a failure
            return 0.0
        due = self._due(job, s, last)
        if due is None or not job.rest:
            return due
        # Zero means newly due. Counting patience from 1970 put the first shift ahead of a film.
        since = due or self._waiting_since.setdefault(job.name, self.clock())
        return max(due, job.rest(since))

    def _due(self, job: Job, s: dict, last: float) -> float | None:
        pending = events.details(job, s.get("sources", {}))
        if s.get("retry_events") and not pending and not job.every:
            return None
        if not s.get("ok", True):
            return last + min(job.backoff * 2 ** min(s.get("failures", 1) - 1, 20), job.every or DAY)
        if pending:
            return 0.0
        if not job.every and not job.at:
            return None
        if "last" not in s:
            return 0.0
        idle = s.get("quiet", 0) - QUIET_RUNS + 1 if job.eases else 0
        wait = max(job.every, min(job.every * 2 ** min(idle, 9), QUIET_MOST)) if idle > 0 else job.every
        return next_at(job.at, last) if job.at else last + wait

    def _log(self, rec):
        if self.log_path:
            append_row(self.log_path, rec)

    def _finished(self, job, result):
        # Record delivery in the same atomic save as the producer's success.
        if not job.name.startswith("@") or job.isolated or result.startswith(("blocked:", "step_cap:", "error:")):
            return
        name = job.name[1:]
        for other in self.jobs:
            if ("after", name) in other.on and not other.isolated:
                sources = self.state.setdefault(other.name, {}).setdefault("sources", {})
                sources["after:" + name] = {"pending": [f"{job.name} finished: {result[:500]}"]}

    def tick(self) -> list[dict]:
        """Look before starting any work so changes during a long job survive."""
        out = []
        pages = events.Pages()
        for job in self.jobs:
            if job.on:
                # Polling a page can take seconds. Publish the changes together without blocking Run now.
                sources = {k: v.copy() for k, v in self.state.get(job.name, {}).get("sources", {}).items()}

                def warn(message, name=job.name):
                    self._log({"job": name, "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.clock())),
                               "ok": False, "error": message})

                if events.poll(job, sources, self.clock(), warn, pages):
                    with self._state_lock:
                        self.state.setdefault(job.name, {})["sources"] = sources
                        self._save()
        for job in self.jobs:
            due = self.next_run(job)
            if due is None or self.clock() < due or job.gpu and self.paused():
                continue
            t0 = self.clock()
            self._waiting_since.pop(job.name, None)
            with self._state_lock:
                prev = self.state.get(job.name, {})
                # recorded before it runs: a run cut short (gateway restart) waits for its next
                # slot instead of starting over on every restart
                self.state[job.name] = {**prev, "manual": False, "last": t0, "ok": prev.get("ok", True)}
                self._save()
            sources = prev.get("sources", {})
            job.details = events.details(job, sources)
            has_events = bool(job.details)
            self.running = job.name
            try:
                result, ok = job.fn(), True
                rec = {"result": str(result)[:RESULT_CHARS] if result is not None else ""}
            except Exception as e:                        # a job never kills the loop
                ok = False
                rec = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
            finally:
                self.running = None
                job.details = ""
            with self._state_lock:
                if ok:
                    for kind, value in job.on:
                        source = sources.get(kind + ":" + value, {})
                        if not source.get("blocked"):
                            source.pop("pending", None)
                    self._finished(job, rec["result"])
                quiet = ok and rec["result"].partition(": ")[2].upper().startswith(QUIET)
                manual = self.state[job.name].get("manual")
                self.state[job.name] = {"last": t0, "manual": manual, "ok": ok, "failures": 0 if ok else prev.get("failures", 0) + 1,
                                        **({"retry_events": True} if has_events and not ok else {}),
                                        **({"sources": sources} if job.on else {}),
                                        **({"quiet": prev.get("quiet", 0) + 1} if quiet else {})}
                self._save()
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)), "job": job.name,
                   "ok": ok, "seconds": round(self.clock() - t0, 1), **rec}
            self._log(rec)
            out.append(rec)
        return out

    def run_forever(self, *, stop: Callable[[], bool] = lambda: False, max_sleep: float = 60.0,
                    on_run: Callable[[dict], None] | None = None, once: bool = False, ready=None) -> None:
        with _Lock(self.state_path + ".lock"):
            with self._state_lock:
                self.state = self._load()
            if ready:
                ready()
            told = ""
            while not stop():
                if self.reload:                           # pick up new/changed schedules without a restart
                    try:
                        self.jobs, told = self.reload(), ""
                    except Exception as e:                # a bad edit keeps the last good job list, and is named once: it had no effect and nothing said why
                        if told != str(e):
                            from .report import keep_error
                            keep_error(os.path.dirname(self.state_path), "schedule.yaml")
                            told = str(e)
                try:
                    ran = self.tick()
                    for rec in ran:
                        if on_run:
                            with contextlib.suppress(Exception):  # showing a result must never stop the schedule
                                on_run(rec)
                    if once:
                        return
                    # Looking at the card log between ticks can fail while another process rotates it.
                    wait = min((t for j in self.jobs if (t := self.next_run(j)) is not None), default=self.clock() + max_sleep)
                except Exception:                         # one write refused by a virus scanner ended the schedule of every agent until the next start (12-31)
                    if once:
                        raise
                    from .report import keep_error
                    keep_error(os.path.dirname(self.state_path), "the schedule")
                    self._nap(max_sleep)
                    continue
                self._nap(max(1.0, min(max_sleep, wait - self.clock())))


# ── prompt jobs from <home>/schedule.yaml ───────────────────────────────────
MAIL_TASK = "You have new messages. Handle them within your role."
MAIL_RETRY = "1h"          # a run cut short before it read its messages starts again after this long
SCHEDULED_STEPS = 60       # unattended shifts: research and builds take more steps than a chat turn
GO_ON = ("You were cut off in the middle of this task: the computer or the program stopped. Everything above is what you did. The last call may have gone "
         "through or not: look before you do it again, above all when it sends, posts, sells or deletes something. Then finish the task.")
GO_ON_WITHIN = 24 * 3600   # seconds: later than this the world has moved on, and a fresh start is right
SCHEDULED_NOTE = (f"\n\n(This is a scheduled run; nobody is watching. Your final answer is sent to the user's "
                  f"phone. If there is nothing worth telling them, reply exactly {QUIET}.)")


class _Enough(Exception):
    """A run whose share of the card for the day ran out in the middle."""


class _Open:
    """The run that is going on right now, as a small file. It is still there after a crash or a power cut, and says which session to go on with.
    Once only: a task that brings the program down must not do so on every start."""
    def __init__(self, home: str, name: str):
        # Punctuation, case on Windows and the suffix of a duplicate job all distinguish sessions.
        key = name.replace("@", "_") if re.fullmatch(r"@?[a-z0-9][a-z0-9_-]*", name) else "." + hashlib.sha256(name.encode()).hexdigest()
        self.path = os.path.join(home, "running", key + ".json")
        self.why = ""

    def cut_off(self) -> str:
        """The session to go on with, or ''."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.why = d.get("why", "")
            return d["session"] if not d["again"] and time.time() - d["since"] < GO_ON_WITHIN else ""
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return ""

    def start(self, session: str, again: bool, why: str = "") -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        _atomic_write(self.path, json.dumps({"session": session, "again": again, "since": time.time(), "why": why}))

    def end(self) -> None:
        with contextlib.suppress(OSError):
            os.remove(self.path)


def prompt_job(project, name: str, every, prompt, model: str | None = None, agent=None, urgent: bool = False,
               *, on=(), at="") -> Job:
    """A job that runs one unattended agent turn in a fresh session. Its final
    answer (unless it is HEARTBEAT_OK) or its failure goes into the daily digest,
    or to the phone at once if urgent. prompt may be a function (read at run time)."""
    from .sessions import Session

    def fn():
        from .gpu import LongTurn
        going = _Open(project.home, job.name)
        tell = notify.send if urgent else notify.later
        room = Room(project.home, agent.room, agent.name) if agent and agent.room else None
        before = going.cut_off()
        why = ""
        if room:
            # A resumed answer is still the owner's turn. Its posts must not wake the others again.
            why = going.why if before else room.take(parse_every(agent.every) if agent.every else 0.0)
        try:
            with LongTurn(project.home, who=name, owner=why == "user", room=agent.room if agent else "") as turn:
                out, text = run(turn, going, why, before)
            going.end()
        except Exception as e:                           # it failed and is over; a crash or a stopped program never gets here
            going.end()
            if why in ("user", "note"):
                room.give_back(why)
            tell(project.home, f"{name} failed", f"{type(e).__name__}: {e}")
            raise
        if text and not text.upper().startswith(QUIET):
            tell(project.home, name, text)
        return out

    def run(turn, going, why, before):
        proj = project.for_agent(agent)
        skills = proj.skills()
        client = proj.client(model or (agent.model if agent else None))
        client.activate()
        d = proj.dispatcher(skills, approve=lambda _call, _reason: False, agent=agent)   # Ask = no, unless auto
        mail = d.mail
        from .memory_files import condense_all
        condensed = condense_all(d.workspace, agent.memory, client) if agent else []
        mode = agent.mode if agent else "agent"
        system, s = proj.system_prompt(skills, mode, agent, client.cfg.context_length), None
        if before:
            with contextlib.suppress(OSError):
                s = Session.resume(proj.sessions_dir, before, system)
        again = s is not None and len(s.messages) > 1
        if not again:
            s = Session.create(proj.sessions_dir, f"@{agent.name}" if agent else client.cfg.name, system, mode=mode)
        elif s.mode != mode:
            s.set_mode(mode, system)
        going.start(s.id, again, why)
        task = GO_ON if again else prompt() if callable(prompt) else prompt
        save_recap = None
        if isinstance(task, tuple):
            task, save_recap = task
        if mail:
            mail.unattended = True
            task += mail.load()
        if d.room:
            d.room.brief = why in ("user", "note")
        if why in ("user", "note") and not again:
            task, save_recap = d.room.task(why), None
        elif d.room and not again:
            left, _, by = share()
            task += d.room.load(f"\n\nThe graphics card is yours together for up to {agent.gpu_hours:g} hours in 24, and {max(0, left) / 60:.0f} minutes of that are left. Used: "
                                + ", ".join(f"{n} {s / 60:.0f} min" for n, s in by.items()) + f". Without room_next you have a session {'every ' + agent.every if agent.every else 'at ' + agent.at}. "
                                "None of it has to be used, and how you share it is up to you." if by else "")
        if d.offers("board_finish"):
            task += d.board.held()
        from .checkpoints import checkpoint
        checkpoint(d.workspace, proj.home, f"{name}: {task[:200]}")
        from . import live
        from .gpu import turn_seconds
        rec = live.Recorder(project.home, job.name)      # the phone's Live view of this run
        bound = why != "user" and share()[0] > 0                 # what you ask for is never cut off

        def on_event(kind, data):
            if why == "user" and kind == "thinking" and data.get("step", 1) == 1:
                d.room.started()
            rec(kind, data)
            if kind == "thinking" and bound and share()[0] < turn_seconds():
                raise _Enough
            if kind == "thinking" and data.get("step", 1) > 1:
                turn.next_step(client)                   # a phone message waits for one step, not for the shift
        try:
            res = s.run_turn(client, d, task + job.details + SCHEDULED_NOTE, step_cap=CHECK_IN_STEPS if why == "note" else SCHEDULED_STEPS,
                             handoff_path=proj.handoff_path, on_event=on_event)
        except _Enough:
            rec.end("stopped", "Its time on the graphics card is used up for today.")
            return "stopped: its time on the graphics card is used up for today", ""
        except Exception as e:
            rec.end("error", f"{type(e).__name__}: {e}")
            raise
        rec.end(res.stop_reason, res.text or res.reason or "")
        s.close(proj.state_path, res)
        if res.stop_reason == "error" or job.details and res.stop_reason != "done":
            raise RuntimeError(res.reason or "model error")
        if save_recap:
            save_recap()
        if mail:
            mail.done()                                  # a failed run leaves its messages for the retry
        text = res.text.strip() or res.reason            # a run cut short has no answer, only a reason
        kept = f" [memory: {'; '.join(condensed)}]" if condensed else ""
        from . import receipt
        saw = f" [the harness saw: {seen}]" if (seen := receipt.short(d.log)) else ""
        return f"{res.stop_reason}: {text}{kept}{saw}", text

    def names() -> list[str]:
        return ["@" + a.name for a in project.agents()[0].values() if a.room == agent.room] if agent.room else [name]

    def rest(due: float) -> float:
        """An agent with a daily share works in the off time: it starts when nobody else uses the card. On a day without any, it gets its turn after PATIENCE."""
        from .gpu import idle
        now, again = time.time(), share()[1]
        return again if again > now or now > due + PATIENCE or idle(project.home, names()) else now + 60

    def share() -> tuple[float, float, dict]:
        """What is left of the day for this agent, or for its room together."""
        if not agent or not agent.gpu_hours:
            return 0.0, 0.0, {}
        from .gpu import allowance
        return allowance(project.home, names(), agent.gpu_hours, agent.room)

    def woken(last):
        return bool(_Open(project.home, job.name).cut_off()) or bool(agent and inbox.wake_asked(project.home, agent.name, last)) \
            or bool(agent and agent.room and (r := Room(project.home, agent.room, agent.name)).due()) and (r.called() or not agent.gpu_hours or rest(time.time()) <= time.time())

    def dispatcher():
        if agent and agent.mode == "chat":
            raise PermissionError("chat has no tools")
        proj = project.for_agent(agent)
        return proj.dispatcher(None, agent=agent, checks_only=True)

    interval = parse_every(every) if every else (DAY if at else 0)
    job = Job(name, interval, fn, woken=woken, gpu=True,
              eases=bool(agent), on=on, at=at, dispatcher=dispatcher, isolated=bool(agent and agent.isolated),
              rest=rest if agent and agent.gpu_hours else None)
    return job


def mail_jobs(project, agents) -> list[Job]:
    """One run for each agent without a schedule that has a message from you."""
    return [prompt_job(project, "@" + a.name, MAIL_RETRY, MAIL_TASK, agent=a) for a in agents.values()
            if not a.task and inbox.can_receive(a) and inbox.unread(project.home, a.name)]


def load_prompt_jobs(project, path: str | None = None, warn: Callable[[str], None] | None = None) -> list[Job]:
    """schedule.yaml jobs (if the file exists) + every scheduled agent. With `warn`, a mistake in that file costs only its own jobs."""
    try:
        written = _written_jobs(project, path or os.path.join(project.home, "schedule.yaml"))
    except (OSError, ValueError) as e:
        if not warn:
            raise
        warn(str(e))
        written = []
    if at := notify.digest_at(project.home):
        from . import digest
        written.insert(0, digest.job(project, at))      # first, so it waits for one running job at most
    try:
        if hb := heartbeat_job(project):
            written.append(hb)
    except (OSError, ValueError) as e:
        if not warn:
            raise
        warn(str(e))
    agents, _ = project.agents()
    from .learn import recap_prompt
    jobs = [prompt_job(project, "@" + a.name, a.every, recap_prompt(project.for_agent(a) if a.isolated else project, a, defer=True) if a.memory else a.task,
                       agent=a, on=a.on, at=a.at)
            for a in agents.values() if a.task] + mail_jobs(project, agents)
    jobs.extend(prompt_job(project, "@" + a.name, None, "", agent=a) for a in agents.values()
                if a.room and not a.task and (Room(project.home, a.room, a.name).called() or _Open(project.home, "@" + a.name).cut_off()))
    names = {job.name for job in jobs}
    for job in written:                                # a written @name can also collide with a scheduled agent
        first, n = job.name, 2
        while job.name in names:
            job.name, n = f"{first} ({n})", n + 1
        names.add(job.name)
    return jobs + written


def _written_jobs(project, path: str) -> list[Job]:
    import yaml
    data = {}
    if os.path.isfile(path):
        try:
            data = yaml.safe_load(read_text(path)) or {}
        except yaml.YAMLError as e:
            raise ValueError(f"{path}: invalid YAML at {getattr(e, 'problem_mark', 'unknown location')}") from e
        if not isinstance(data, dict) or not isinstance(data.get("jobs") or [], list):
            raise ValueError(f"{path}: expected a mapping with a list of jobs")
    jobs = []
    for j in data.get("jobs") or []:
        if not isinstance(j, dict) or not isinstance(j.get("name"), str) or not j["name"] or not j.get("prompt"):
            raise ValueError(f"{path}: each job needs a name and prompt")
        on, at = triggers(j), clock_time(j)
        if not (j.get("every") or on or at):
            raise ValueError(f"{path}: {j['name']} needs every, at or on")
        if j.get("push", "digest") not in ("now", "digest"):
            raise ValueError(f"{path}: push is now or digest: {j!r}")
        jobs.append(prompt_job(project, j["name"], j.get("every"), j["prompt"], j.get("model"),
                               urgent=j.get("push") == "now", on=on, at=at))
    graph = {job.name.removeprefix("@"): [v for k, v in job.on if k == "after"] for job in jobs}
    if cycle := after_cycle(graph):
        raise ValueError(f"{path}: after cycle: " + " -> ".join(cycle))
    if data.get("learn", True) is not False:
        from .learn import learn_job
        jobs.append(learn_job(project))
    if data.get("scout") is not False and data.get("scout"):
        from . import scout
        jobs.append(scout.job(project, data["scout"] if isinstance(data["scout"], str) else "1d"))
    return jobs


HEARTBEAT_EVERY = "1h"


def _heartbeat(path: str) -> tuple[str, str]:
    """(every, checklist) from HEARTBEAT.md; checklist is "" if it has only comments/blank lines."""
    import re
    text = read_text(path)
    every = HEARTBEAT_EVERY
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n", text, re.S)
    if m:
        import yaml
        every = str((yaml.safe_load(m.group(1)) or {}).get("every") or every)
        text = text[m.end():]
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    useful = [ln for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return every, body.strip() if useful else ""


def heartbeat_job(project):
    """OpenClaw-style heartbeat: <home>/HEARTBEAT.md is a checklist the default
    model goes through every hour (or `every:` in its front matter). It stays
    silent unless something needs you. Edits to the file apply at the next beat."""
    path = os.path.join(project.home, "HEARTBEAT.md")
    if not os.path.isfile(path):
        return None
    every, checklist = _heartbeat(path)
    if not checklist:
        return None

    def prompt():
        _, now = _heartbeat(path)
        return ("Heartbeat check. Go through this checklist, using your tools to look where needed. "
                "Do not start new work; report only what needs the user's attention.\n\n" + now)
    return prompt_job(project, "heartbeat", every, prompt, urgent=True)
