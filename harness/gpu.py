"""One model run at a time on this machine, across processes.

The GPU holds one big model. A phone chat, a scheduled agent and an ad
render each load the model they need and unload the others, so two of them at
once would evict each other's model mid-answer. Every model run takes this
lock (an OS file lock in the home: released if the process dies) and waits
its turn.

    with model_turn(on_wait=lambda: print("waiting for the model")):
        client.activate(); client.complete(...)
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import uuid
from contextlib import contextmanager

WAITING_FRESH = 3.0                             # seconds since a waiter last said it is waiting
# How long each kind of work lets newer work go first. The owner is always next, then what they asked for in the app, then the
# agents; one that has waited half a day stands level with a new video. Self-tests fill the time that nobody else wants.
BEHIND = {"soon": 0.0, "agent": 12 * 3600.0, "spare": 24 * 3600.0}
AHEAD = {"owner": (), "soon": ("owner",), "agent": ("owner", "soon"), "spare": ("owner", "soon")}      # whom work of each kind stops for
LINGER = 45.0                                   # seconds after the owner's last answer before a stopped job takes the card back: they are reading it, or typing the next
QUIET = 180.0                                   # seconds without the owner's work before a self-test may start: a film pauses between two steps
SAMPLE = 20.0                                   # seconds between two looks at how busy the card is
LOG_BYTES = 4_000_000


def _try_lock(f) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(f) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def lock_path(home: str | None = None) -> str:
    from .instructions import vaultone_home
    home = os.environ.get("VAULTONE_CARD") or home or vaultone_home()      # a second home on this PC stands in the first one's line: in one of its own it never saw the owner wait (12-30)
    os.makedirs(home, exist_ok=True)
    return os.path.join(home, "model.lock")


# ── the line ─────────────────────────────────────────────────────────────────
def _fresh(path: str, seconds: float) -> bool:
    # A clock rollback left a dead waiter's timestamp an hour in the future.
    with contextlib.suppress(OSError):
        return abs(time.time() - os.path.getmtime(path)) < seconds
    return False


class _Place:
    """A place in the line for the model: a small file whose name sorts by when its turn comes. A waiter keeps it fresh;
    one that died goes stale and is passed over."""
    def __init__(self, path: str, kind: str, since: float):
        self.folder = path + ".line"
        os.makedirs(self.folder, exist_ok=True)
        when = 0.0 if kind == "owner" else since + BEHIND[kind]
        self.name = f"{when:017.3f}-{since:017.3f}-{uuid.uuid4().hex[:8]}-{kind}"
        self.stay()

    def stay(self) -> None:
        with contextlib.suppress(OSError), open(os.path.join(self.folder, self.name), "w"):
            pass

    def first(self) -> bool:
        self.stay()
        for other in sorted(os.listdir(self.folder)):
            if other >= self.name:
                return True
            with contextlib.suppress(OSError):   # it left just now
                if _fresh(os.path.join(self.folder, other), WAITING_FRESH):
                    return False
                os.remove(os.path.join(self.folder, other))
        return True

    def leave(self) -> None:
        with contextlib.suppress(OSError):
            os.remove(os.path.join(self.folder, self.name))


def ahead(turn: dict | None = None) -> bool:
    """Does somebody wait whom this process's turn (or `turn`) stops for? A chat of the owner stops everything; a video they asked for stops the agents."""
    mine = turn or _held
    if mine is None:
        return False
    stops = AHEAD[mine["kind"]]
    folder = lock_path(mine["home"]) + ".line"
    with contextlib.suppress(OSError):
        for name in os.listdir(folder) if stops else ():
            if name.rsplit("-", 1)[-1] in stops and _fresh(os.path.join(folder, name), WAITING_FRESH):
                return True
    return False


# ── what the time went to ────────────────────────────────────────────────────
def _busy() -> int | None:
    import subprocess
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(r.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _watch(over: threading.Event, seen: list[int]) -> None:
    while not over.wait(SAMPLE):
        if (v := _busy()) is None:
            return
        seen.append(v)


def _write_down(home: str | None, row: dict) -> None:
    path = os.path.join(os.path.dirname(lock_path(home)), "gpu-log.jsonl")
    with contextlib.suppress(OSError):
        if os.path.exists(path) and os.path.getsize(path) > LOG_BYTES:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


_log: tuple = (None, [])                         # the log as last read, and what the files looked like then


def _rows(home: str | None) -> list[dict]:
    """Every turn written down. Read again only when it changed: the schedule asks each time it looks at who is next."""
    global _log
    path = os.path.join(os.path.dirname(lock_path(home)), "gpu-log.jsonl")
    files = [p for p in (path + ".old", path) if os.path.isfile(p)]
    looks = [(p, (s := os.stat(p)).st_mtime_ns, s.st_size) for p in files]
    if _log[0] != looks:
        rows = []
        for p in files:
            with open(p, "rb") as f:             # a torn UTF-8 line must not hide every earlier turn
                for x in f:
                    with contextlib.suppress(ValueError, TypeError, KeyError):
                        r = json.loads(x)
                        rows.append(r | {"at": float(r["at"]), "seconds": float(r["seconds"]), "kind": str(r["kind"]), "who": str(r["who"])})
        _log = looks, rows
    return _log[1]


def allowance(home: str | None, names: list[str], hours: float, room: str = "") -> tuple[float, float, dict]:
    """(seconds of the card left today for the scheduled runs of `names` together, when they may start again: 0 is now, seconds used by each).
    Today is the last 24 hours. A chat with the owner doesn't count. Under ten minutes left is none: a run would be stopped in the middle."""
    now, day, least = time.time(), 24 * 3600, min(600.0, hours * 1800)
    # A member can leave or change its name before yesterday's time expires. Older logs have only names.
    used = sorted((r["at"] + r["seconds"], r["seconds"], r["who"]) for r in _rows(home)
                  if r["kind"] != "owner" and (r["room"] == room if room and "room" in r else r["who"] in names) and r["at"] + r["seconds"] > now - day)
    left, again = hours * 3600 - sum(s for _, s, _ in used), 0.0
    free = left
    for end, seconds, _ in used:
        if free >= least:
            break
        free, again = free + seconds, end + day
    return left, again, {n: sum(s for _, s, who in used if who == n) for n in names}


def idle(home: str | None, but: list[str]) -> bool:
    """Is this off time: nobody has the card or waits for it, and it did nothing for three minutes (a film pauses between two steps)?
    What `but` and the self-tests did doesn't count."""
    line = lock_path(home) + ".line"
    return (using(home) is None and not any(_fresh(os.path.join(line, n), WAITING_FRESH) for n in (os.listdir(line) if os.path.isdir(line) else ()))
            and not any(r["at"] + r["seconds"] > time.time() - QUIET for r in _rows(home) if r["kind"] != "spare" and r["who"] not in but))


def turn_seconds() -> float:
    """How long this process has worked in its present turn, without the time it stood aside for others."""
    return time.monotonic() - _held["started"] - _held["away"] if _held else 0.0


def spent(home: str | None = None, hours: float = 24.0) -> dict:
    """Where the last `hours` went: hours per user of the model, how busy the card was meanwhile, how long they stood in line, and
    how much of the time nobody used it."""
    now, by, first = time.time(), {}, None
    for r in _rows(home):
        first = min(first or r["at"], r["at"])
        used = min(r["seconds"], r["at"] + r["seconds"] - (now - hours * 3600))
        if used <= 0:
            continue
        b = by.setdefault(r["who"], {"who": r["who"], "kind": r["kind"], "seconds": 0.0, "waited": 0.0, "turns": 0, "_busy": 0.0, "_seen": 0.0})
        b["seconds"] += used
        b["waited"] += r["waited"]
        b["turns"] += 1
        if r.get("busy") is not None:
            b["_busy"] += r["busy"] * used
            b["_seen"] += used
    span = min(hours * 3600, now - first) if first else 0.0
    out = sorted(by.values(), key=lambda b: -b["seconds"])
    for b in out:
        seen = b.pop("_seen")
        total = b.pop("_busy")
        b["busy"] = round(total / seen) if seen else None
    return {"span": span, "used": sum(b["seconds"] for b in out), "by": out}


# ── pause ────────────────────────────────────────────────────────────────────
_held: dict | None = None                       # this process's turn: its lock file, note and whether it is the owner's


def pause(on: bool, home: str | None = None) -> None:
    """Keep agents and scripts off the GPU, until it is switched off again. The owner's own chats still run."""
    path = lock_path(home) + ".paused"
    if on and not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    elif not on:
        with contextlib.suppress(OSError):       # "go on" means now
            os.remove(lock_path(home) + ".owner")
        for left in range(200, -1, -1):          # Windows refuses while an agent is just reading it; ignored, the pause never ended
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except PermissionError:
                if not left:
                    raise
                time.sleep(0.01)


def paused(home: str | None = None) -> float | None:
    """When the owner paused the GPU, or None."""
    try:
        with open(lock_path(home) + ".paused", encoding="utf-8") as f:
            return float(f.read() or 0) or time.time()
    except (OSError, ValueError):
        return None


def give_way(clean=None) -> bool:
    """Called between two pieces of work, or after stopping one. If the GPU is paused or the owner waits for it, `clean` frees its
    memory, the lock goes to them, and this returns True once they are done and the lock is back."""
    global _held
    mine = _held
    if mine is None or mine["owner"] or not (paused(mine["home"]) or ahead(mine)):
        return False
    if clean:
        clean()
    if mine.get("on_wait"):                     # it stood for 45 seconds without a word, and looked frozen (12-31)
        mine["on_wait"]()
    _note(mine, on=False)
    _held = None
    _unlock(mine["file"])
    left = time.monotonic()
    place = _Place(lock_path(mine["home"]), mine["kind"], mine["came"])
    try:
        wait = lambda: paused(mine["home"]) or ahead(mine) or _lingers(mine["home"])      # noqa: E731
        while True:
            if not wait() and place.first() and _try_lock(mine["file"]):
                if not wait():                  # asked again with the lock: their chat ended between the two, and a film took the card back at once (12-30)
                    break
                _unlock(mine["file"])
            time.sleep(0.5)
    finally:
        place.leave()
        mine["away"] += time.monotonic() - left
    _held = mine
    _note(mine)
    return True


class StepAside(Exception):
    """The owner waits, or a video they asked for: what is running now stops and is done again after."""


def interruptible() -> bool:
    """Does this process hold the card for something that stops for the owner?"""
    return _held is not None and not _held["owner"]


def breakable(call, hang_up):
    """What `call` returns. When the owner waits for the card meanwhile, `hang_up` ends the call where it is and StepAside is raised: also while
    the model still reads and has said nothing, which held a chat up for 27 seconds (12-30)."""
    if not interruptible():
        return call()
    over, came = threading.Event(), {}

    def run() -> None:
        try:
            came["back"] = call()
        except BaseException as e:              # noqa: BLE001  raised again below, by the one who asked
            came["error"] = e
        finally:
            over.set()
    threading.Thread(target=run, daemon=True).start()
    while not over.wait(0.2):
        if ahead():
            hang_up()
            raise StepAside
    if "error" in came:
        raise came["error"]
    return came["back"]


def chat_waits() -> bool:
    """Is it a chat that the card goes to next? It uses a language model too, often the same: one that stays loaded answers ten seconds sooner."""
    folder = lock_path(_held["home"] if _held else None) + ".line"
    if paused(_held["home"] if _held else None) or not os.path.isdir(folder):
        return False
    return any(n.endswith("-owner") and _fresh(os.path.join(folder, n), WAITING_FRESH) for n in os.listdir(folder))


def _lingers(home: str | None) -> bool:
    return _fresh(lock_path(home) + ".owner", LINGER)


def _note(turn: dict, on: bool = True) -> None:
    path = lock_path(turn["home"]) + ".user"
    with contextlib.suppress(OSError):
        if on:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(turn["note"], f)
        else:
            os.remove(path)


def using(home: str | None = None) -> dict | None:
    """Who has the model now: {"who", "doing", "since", "owner"}, or None when nobody does."""
    path = lock_path(home)
    with open(path, "a+") as f:
        if _try_lock(f):                        # free; a note left by a killed process means nothing
            _unlock(f)
            return None
    try:
        with open(path + ".user", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"who": "Another program", "doing": "", "since": None, "owner": False}      # the lock file's age told the owner "526 h" (12-30)


def in_use(home: str | None = None) -> str:
    """One line for someone who has to wait."""
    now = using(home)
    if now is None and paused(home):
        return "waiting: the GPU is paused"
    return "waiting for the model" + (f": {now['who']} is using it" + (f" ({now['doing']})" if now["doing"] else "")
                                      if now else "")


_long: LongTurn | None = None               # the long run that has the model now, if one of this process does


def between_steps(client) -> None:
    """For an agent working inside another's run (delegate): its steps let people in like the run's own. Without it a phone message
    waited for the whole handed-over job."""
    if _long is not None:
        _long.next_step(client)


class LongTurn:
    """The model lock for a run that may take hours: held while it works, offered to others between steps, so a
    scheduled agent or a phone message waits for one step and not for the whole run.

        with LongTurn(home) as turn:
            ...each step: turn.next_step(client)
            ...while a person decides: with turn.released(): ask()
    """
    GAP = 1.0                                   # longer than a waiter's poll, so a waiter gets the lock

    def __init__(self, home: str | None = None, timeout: float = 12 * 3600.0, on_wait=None, who: str = "",
                 doing: str = "", owner: bool = False, soon: bool = False, on_poll=None, room: str = ""):
        self._since, self._owner = time.time(), owner
        self._take = lambda: model_turn(home, timeout=timeout, on_wait=on_wait, who=who, doing=doing, owner=owner, soon=soon, since=self._since, on_poll=on_poll, room=room)
        self._waiting = lock_path(home) + ".waiting"
        self._held = None

    def __enter__(self) -> LongTurn:
        global _long
        self._held = self._take()
        self._held.__enter__()
        if not self._owner:                         # nobody is let in between two steps of an answer to the owner
            _long = self
        return self

    def __exit__(self, *exc) -> None:
        global _long
        held, self._held = self._held, None
        if _long is self:
            _long = None
        if held:
            held.__exit__(None, None, None)

    @contextmanager
    def released(self):
        """Give the model up for a while. An exception inside leaves it given up: the run is over."""
        self.__exit__()
        yield
        self._since = time.time() - BEHIND["agent"]     # back in after those who wait now, before agents that came later
        self.__enter__()

    def next_step(self, client) -> None:
        """Between two steps: let one waiter in, then make sure our model is the loaded one again."""
        if _fresh(self._waiting, WAITING_FRESH):
            with self.released():
                time.sleep(self.GAP)
            client.activate()


@contextmanager
def model_turn(home: str | None = None, *, timeout: float = 3600.0, poll: float = 0.5, on_wait=None, who: str = "",
               doing: str = "", owner: bool = False, soon: bool = False, spare: bool = False, since: float | None = None, on_poll=None, room: str = ""):
    """`who` and `doing` tell the phone and anyone waiting what the GPU is busy with; a script goes by its name.
    `owner`: a person is waiting for this, so a pause does not hold it back and a long run lets it in
    between two steps. `soon`: the owner asked for it earlier, so only the second. `spare`: useful, but nobody waits for it
    (self-tests): it fills the time the others leave. Within a kind, who came first goes first."""
    path = lock_path(home)
    note = path + ".waiting"                    # tells a LongTurn that a person wants the model

    def waiting() -> None:                      # two agents that let each other in would read everything again each step
        if on_poll:
            on_poll()  # a stopped goal must leave the queue even during a long render
        if owner or soon:
            with contextlib.suppress(OSError), open(note, "w"):
                pass
    if not owner and paused(home):
        if on_wait:
            on_wait()
        while paused(home):
            if on_poll:
                on_poll()
            time.sleep(poll)
    kind, came = "owner" if owner else "soon" if soon else "spare" if spare else "agent", time.time()
    place = _Place(path, kind, since or came)

    def may() -> bool:
        return place.first() and not (spare and _fresh(path + ".wanted", QUIET))
    over, seen, began, turn = threading.Event(), [], 0.0, {"away": 0.0}
    try:
        with file_lock(path, timeout=timeout, poll=poll, on_wait=on_wait, on_poll=waiting, may=may if timeout else None,
                       busy="the model stayed busy for too long") as f:
            place.leave()
            began, started = time.time(), time.monotonic()
            threading.Thread(target=_watch, args=(over, seen), daemon=True).start()
            try:
                with _turn(f, home, note, who, doing, owner, soon, kind, since or came, on_wait) as turn:
                    yield
            finally:
                if owner or soon:               # while the lock is still ours, or a self-test slips in
                    with contextlib.suppress(OSError), open(path + ".wanted", "w"):
                        pass
                if owner:
                    with contextlib.suppress(OSError), open(path + ".owner", "w"):
                        pass
    finally:
        over.set()
        place.leave()
        if began:
            script = os.path.splitext(os.path.basename(sys.argv[0] or "python"))[0]
            _write_down(home, {"at": round(began), "who": who or f"The {script} script", "doing": doing, "kind": kind, "seconds": round(time.monotonic() - started - turn["away"], 1),
                               "waited": round(began - came, 1), "busy": round(sum(seen) / len(seen)) if seen else None, **({"room": room} if room else {})})


@contextmanager
def _turn(f, home, note: str, who: str, doing: str, owner: bool, soon: bool, kind: str, came: float, on_wait):
    global _held
    if owner or soon:
        with contextlib.suppress(OSError):  # our wait is over; anyone else still waiting writes it again
            os.remove(note)
    script = os.path.splitext(os.path.basename(sys.argv[0] or "python"))[0]
    _held = {"file": f, "home": home, "owner": owner, "kind": kind, "came": came, "on_wait": on_wait, "away": 0.0,
             "started": time.monotonic(), "note": {"who": who or f"The {script} script", "doing": doing, "since": time.time(), "owner": owner}}
    _note(mine := _held)
    try:
        give_way()                          # paused while we stood in line
        yield mine
    finally:
        _note(_held or {"home": home}, on=False)
        _held = None


@contextmanager
def file_lock(path: str, *, timeout: float = 10.0, poll: float = 0.02, on_wait=None, on_poll=None,
              busy: str = "", may=None):
    """Hold an OS lock on `path`, waiting for whichever thread or process has it. `may`: is it our turn to try?"""
    with open(path, "a+") as f:
        def take() -> bool:
            if not _try_lock(f):
                return False
            if may is None or may():
                return True
            _unlock(f)                          # asked before the lock was ours, the answer was old: a self-test got into the gap of a film that had just let go (12-30)
            return False
        mine = lambda: (may is None or may()) and take()      # noqa: E731
        if not mine():
            if on_wait:
                on_wait()
            deadline = time.monotonic() + timeout
            while not mine():
                if time.monotonic() > deadline:
                    raise TimeoutError(busy or f"{path} stayed locked for too long")
                if on_poll:
                    on_poll()
                # the first in line looks often: a program that knows no line let go for a few milliseconds between its calls, and always got it back
                again = time.monotonic() + poll
                while may is not None and time.monotonic() < again - .002 and may():
                    time.sleep(.002)
                    if take():
                        break
                else:
                    time.sleep(max(0.0, again - time.monotonic()))
                    continue
                break
        try:
            yield f
        finally:
            _unlock(f)
