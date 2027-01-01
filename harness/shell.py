"""Run one shell command so that nothing it starts can freeze the agent, and nothing it says gets lost.

  - Output goes to a file, not a pipe. A server left running in the background keeps the pipe open, and waiting for
    the end of a pipe never ends: a 12 second limit took 207 seconds, until someone stopped the server by hand.
  - The call is over when the shell is. What it put in the background keeps running, also after the session.
  - At the limit the command is stopped. On Linux its background jobs live on; on Windows they stop with it.
  - Long output keeps a third from the start and two thirds from the end, where the error is, and says where the
    whole of it is. Progress bars become their last state.

The ideas come from what Hugging Face found in 150,000 agent runs (huggingface/oppi, Apache-2.0); the code is ours.
"""
from __future__ import annotations

import contextlib
import os
import re
import secrets
import signal
import subprocess
import tempfile
import time

KEEP = 16_000                 # characters of output the model sees
READ = 4_000_000              # bytes of a huge output that are looked at
OLD = 24 * 3600               # saved outputs are deleted after this many seconds
HINT = ("[timed out after {t}s and stopped. If it needs longer, set timeout (seconds, up to 600), or run it in the "
        "background, `nohup CMD > NAME.log 2>&1 &`, and check the log.]")


def folder() -> str:
    d = os.path.join(tempfile.gettempdir(), "vaultone-output" + ("" if os.name == "nt" else f"-{os.getuid()}"))      # on a shared computer the folder was the first user's
    os.makedirs(d, exist_ok=True)
    with contextlib.suppress(OSError):
        for e in os.scandir(d):
            if time.time() - e.stat().st_mtime > OLD:
                with contextlib.suppress(OSError):           # a background job may still be writing to it
                    os.unlink(e.path)
    return d


def plain(text: str) -> str:
    """What a terminal would show in the end: of a line that was redrawn, its last state."""
    text = text.replace("\r\n", "\n")
    if "\r" not in text:
        return text
    return "\n".join(next((p for p in reversed(line.split("\r")) if p), "") for line in text.split("\n"))


def middle_out(text: str, keep: int = KEEP, where: str = "") -> str:
    """`text` with its middle left out, cut at line ends."""
    if len(text) <= keep:
        return text
    head = keep // 3
    a = text.rfind("\n", head // 2, head) + 1 or head
    b = len(text) - (keep - head)
    b = text.find("\n", b, b + (keep - head) // 2) + 1 or b
    first, total = text.count("\n", 0, a) + 1, text.count("\n") + 1
    last = max(first, text.count("\n", 0, b))
    full = f" All of it: {where} (grep -n PATTERN, or sed -n 'START,ENDp')." if where else ""
    return f"{text[:a]}[... {b - a} characters left out, lines {first}-{last} of {total}.{full}]\n{text[b:]}"


def _load(path: str) -> str:
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if size <= READ:
            raw = f.read(size)
        else:
            raw = f.read(READ // 3)
            f.seek(size - READ * 2 // 3)
            raw += b"\n[... part of a very long output skipped ...]\n" + f.read(READ * 2 // 3)
    return raw.decode("utf-8", errors="replace")


def _background(pid: int) -> bool:
    """A job the shell started with `&` ignores Ctrl-C, and its children inherit that."""
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as f:
            mask = next(line for line in f if line.startswith("SigIgn:")).split()[1]
        return bool(int(mask, 16) & 1 << (signal.SIGINT - 1))
    except (OSError, StopIteration, ValueError, IndexError):
        return False


def _group(pgid: int) -> list[int]:
    out = []
    for name in os.listdir("/proc") if os.path.isdir("/proc/self") else ():
        if name.isdigit():
            with contextlib.suppress(OSError):
                if os.getpgid(int(name)) == pgid:
                    out.append(int(name))
    return out


def _stop(p: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        with contextlib.suppress(OSError):
            p.kill()
        return
    with contextlib.suppress(OSError):
        os.killpg(p.pid, signal.SIGINT)
    with contextlib.suppress(subprocess.TimeoutExpired):
        p.wait(2)
    members = _group(p.pid)
    if not members:                                          # no /proc (macOS): the whole group goes
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
    for pid in members:
        if pid == p.pid or not _background(pid):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)


def _wait(p: subprocess.Popen, timeout: float, path: str, last: str) -> int:
    """p.wait(timeout), or as soon as a line starting with `last` is in the output."""
    if not last:
        return p.wait(timeout)
    end, line = time.monotonic() + timeout, re.compile(rb"\n" + re.escape(last.encode()) + rb" [^\n]*\n")
    pause = 0.02
    while (code := p.poll()) is None:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 2000))
            if line.search(f.read()):
                _stop(p)
                return 0
        if time.monotonic() > end:
            raise subprocess.TimeoutExpired(p.args, timeout)
        time.sleep(pause)
        pause = min(0.25, pause * 1.3)
    return code


def execute(argv: list[str], timeout: float, cwd: str | None = None, stdin: str | None = None,
            last: str = "", errors: str = "") -> tuple[int | None, str, str]:
    """(exit code or None at the limit, everything it printed, the file that is in). `last`: how the last line starts;
    a connection can stay open long after it, held by what the command left running. `errors`: a file for stderr."""
    path = os.path.join(folder(), f"{time.strftime('%H%M%S')}-{secrets.token_hex(3)}.log")
    given = subprocess.DEVNULL
    if stdin is not None:
        given = tempfile.TemporaryFile()                     # noqa: SIM115  (closed below)
        given.write(stdin.encode("utf-8"))
        given.seek(0)
    try:
        with open(path, "wb") as out, open(errors or os.devnull, "wb") as err:
            p = subprocess.Popen(argv, cwd=cwd, stdin=given, stdout=out, stderr=err if errors else subprocess.STDOUT,
                                 start_new_session=os.name != "nt")
        try:
            code = _wait(p, timeout, path, last)
        except subprocess.TimeoutExpired:
            _stop(p)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(10)
            code = None
        except BaseException:                                # Ctrl-C, or the session was stopped
            _stop(p)
            raise
    finally:
        if stdin is not None:
            given.close()
    return code, _load(path), path


def report(code: int | None, text: str, path: str, timeout: int, seconds: float = 0) -> str:
    """What the model reads. `path`: where the whole output is; it is deleted when the model sees everything."""
    text = plain(text).rstrip()
    if len(text) <= KEEP:
        with contextlib.suppress(OSError):                   # still open in a background job: it stays a day
            os.unlink(path)
    head = HINT.format(t=timeout) if code is None else f"[exit {code}]" + (f" [took {seconds:.0f} s]" if seconds >= 30 else "")
    return f"{head}\n{middle_out(text, KEEP, path.replace(chr(92), '/'))}".rstrip()


def run(argv: list[str], timeout: int, cwd: str | None = None) -> str:
    started = time.monotonic()
    code, text, path = execute(argv, timeout, cwd)
    return report(code, text, path, timeout, time.monotonic() - started)


def capture(argv: list[str], timeout: float, cwd: str | None = None, stdin: str | None = None) -> tuple[int | None, str, str]:
    """(exit code or None at the limit, stdout, stderr), for a program whose two outputs mean different things."""
    errors = os.path.join(folder(), f"{secrets.token_hex(6)}.err")
    code, out, path = execute(argv, timeout, cwd, stdin, errors=errors)
    err = _load(errors)
    for p in (path, errors):
        with contextlib.suppress(OSError):
            os.unlink(p)
    return code, out, err


# ── the same, in a shell reached over a connection that only carries text ───
def wrapped(command: str, timeout: int, mark: str) -> str:
    """A bash script that runs `command` as `run` does and ends with one line: mark, exit code, file, bytes.
    Its own `timeout` stops the command over there: closing the connection does not."""
    return f"""vo_d="${{TMPDIR:-/tmp}}/vaultone-output"; mkdir -p "$vo_d"; find "$vo_d" -type f -mmin +1440 -delete 2>/dev/null
vo_s="$vo_d/{mark}.sh"; vo_o="$vo_d/{mark}.log"
cat > "$vo_s" <<'{mark}_END'
{command}
{mark}_END
timeout -k 3 {timeout} "$BASH" "$vo_s" > "$vo_o" 2>&1 < /dev/null; vo_c=$?; rm -f "$vo_s"
vo_n=$(wc -c < "$vo_o"); if [ "$vo_n" -gt {READ} ]; then head -c {READ // 3} "$vo_o"
printf '\\n[... part of a very long output skipped ...]\\n'; tail -c {READ * 2 // 3} "$vo_o"; else cat "$vo_o"; fi
printf '\\n{mark} %s %s %s\\n' "$vo_c" "$vo_n" "$vo_o"; if [ "$vo_n" -le {KEEP} ]; then rm -f "$vo_o" 2>/dev/null; fi
"""


def unwrap(text: str, mark: str) -> tuple[int, str, str] | None:
    """(exit code, output, file over there), or None when the script did not get to its last line."""
    body, found, last = text.rpartition(f"\n{mark} ")
    parts = last.split(None, 2)
    if not found or len(parts) < 3 or not parts[0].isdigit():
        return None
    return int(parts[0]), body, parts[2].strip().splitlines()[0]
