"""Owner approval for a single helper job, independent of the app's output streams."""
import json
import os
import select
import socket
import sys
import threading
import time
import uuid
from contextlib import contextmanager

WAIT = 300
ENDED = "job ended before the owner answered"
TIMEOUT = "owner did not answer within 300 seconds"


def _somebody_there():
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    # Windows calls NUL a terminal too: a job started by a program waited for an answer nobody could give (12-31).
    import ctypes
    import msvcrt
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno())), ctypes.byref(ctypes.c_ulong())))


def ask(question):
    if not _somebody_there():
        return "n no terminal to ask the owner"
    print(f"\n{question['tool']} {json.dumps(question['target'], ensure_ascii=False)}\n{question['reason']}", flush=True)
    print("y once / a for this rule this job / n [reason] > ", end="", flush=True)
    line = ""
    while time.monotonic() < question["deadline"]:
        if question["stopped"].is_set():
            return "n " + ENDED
        if os.name != "nt":
            if select.select([sys.stdin], [], [], 0.1)[0]:
                return sys.stdin.readline().strip()
            continue
        # A blocking input() could take the answer to the next job after this hook timed out.
        import msvcrt
        if not msvcrt.kbhit():
            time.sleep(0.05)
            continue
        char = msvcrt.getwch()
        if char in "\r\n":
            print()
            return line.strip()
        if char == "\b" and line:
            line = line[:-1]
            print("\b \b", end="", flush=True)
        elif char.isprintable():
            line += char
            print(char, end="", flush=True)
    return "n " + TIMEOUT


def _answer(question, approved, stopped, ask_owner):
    rule = (tuple(question["rule"] or ()), question["reason"])
    if stopped.is_set():
        return ENDED
    if time.monotonic() >= question["deadline"]:
        return TIMEOUT
    if rule in approved:
        return ""
    answer = ask_owner(dict(question, stopped=stopped)).strip()
    if stopped.is_set():
        return ENDED
    if time.monotonic() >= question["deadline"]:
        return TIMEOUT
    choice, _, words = answer.partition(" ")
    if choice.lower() == "n" and words:
        return "the owner said no: " + words.strip()
    if answer.lower() == "a" and question["rule"]:
        # Include the reason shown to the owner so a different question cannot claim the same line.
        approved.add(rule)
    return "" if answer.lower() in ("y", "a") else "owner declined"


@contextmanager
def listening(ask_owner):
    approved, stopped = set(), threading.Event()

    def serve():
        # One reader owns the terminal. Other hooks wait in the listen queue with their own deadlines.
        while not stopped.is_set():
            try:
                conn, _ = listener.accept()
                with conn, conn.makefile("rb") as stream:
                    conn.settimeout(2)
                    question = json.loads(stream.readline())
                    reason = _answer(question, approved, stopped, ask_owner)
                    conn.sendall(json.dumps(reason).encode())
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue

    with socket.socket() as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(0.1)
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        try:
            yield listener.getsockname()[1]
        finally:
            stopped.set()
            worker.join(timeout=0.3)


EDIT = 20_000


def edit_of(given, patch=""):
    """The change itself, for the card the owner answers. What is cut says so: a yes must not cover text nobody could see."""
    edit = {"patch": patch} if patch else {k: given[k] for k in ("old_string", "new_string", "content") if isinstance(given.get(k), str)}
    return {k: v if len(v) <= EDIT else v[:EDIT] + f"\n[{len(v) - EDIT} more characters are not shown]" for k, v in edit.items()}


def request(folder, port, tool, target, reason, rule, edit=None):
    question = dict(edit=edit or {}, tool=tool, target=target, reason=reason, rule=rule, deadline=time.monotonic() + WAIT)
    data = json.dumps(question)
    # Files in the job are writable by the helper. Only trust a reply on the connection to the
    # parent's already bound port, passed in the hook command, never an answer or address on disk.
    (folder / "questions" / f"{uuid.uuid4().hex}.json").write_text(data, encoding="utf-8")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=WAIT) as conn, conn.makefile("rb") as stream:
            conn.sendall(data.encode() + b"\n")
            answer = json.loads(stream.readline())
            return answer if isinstance(answer, str) else ENDED
    except TimeoutError:
        return TIMEOUT
    except (OSError, ValueError):
        return ENDED
