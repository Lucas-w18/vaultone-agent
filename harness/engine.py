"""Runs a model on this computer without the person setting anything up: gets llama.cpp, gets the model, starts it when it is needed.

    <home>/engine/llama/<build>/      llama.cpp, the official build for this computer (github.com/ggml-org/llama.cpp)
    <home>/engine/models/             the model files, with the checksum Hugging Face gives for each
    <home>/engine/models.ini          one entry per model, with settings that make agent work fast
    <home>/engine/engine.json         the program and its port; delete the engine folder and everything is gone

Every download is checked against the checksum its source publishes, and goes on where it stopped.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile

import httpx

from .instructions import read_text
from .state import _atomic_write

HOME = ""                                 # the home in use, when it was named on the command line
RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases"
TUNED = """; Written by VaultOne. llama.cpp's own settings; change what you like, VaultOne only adds models.
version = 1

[*]
jinja = true
flash-attn = on
c = 32768
; the conversation is kept small in memory, so a larger model fits beside it
cache-type-k = q8_0
cache-type-v = q8_0
np = 1
; half the processor: with every core taken, one busy core holds up all the others (measured: no answer in 14 s on 20 cores, 70 tokens a second on 8)
threads = {threads}
; a conversation comes back in seconds after the model was put away
cache-disk = {cache}
cache-disk-max-size = 10000
; text the model repeats (edits, copied code) is guessed from the conversation, several times faster
spec-type = ngram-mod
spec-ngram-mod-n-match = 16
spec-ngram-mod-n-min = 8
spec-ngram-mod-n-max = 48
"""


class Refused(OSError):
    """The site doesn't hand out this file: a licence to accept first (401, 403), or it is gone."""


def folder(home: str) -> str:
    return os.path.join(home, "engine")


def _read(home: str) -> dict:
    try:
        data = json.loads(read_text(os.path.join(folder(home), "engine.json")))
        if not isinstance(data, dict):
            return {}
        port = data.get("port")
        if type(port) is not int or not 1 <= port <= 65535:
            data.pop("port", None)
            data.pop("pid", None)
        return data
    except (OSError, ValueError):
        return {}


def _sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(url: str, to: str, size: int = 0, sha256: str = "", say=print, http: httpx.Client | None = None) -> str:
    """One file, whole or not at all. A download that broke off goes on where it stopped."""
    if os.path.isfile(to) and (not size or os.path.getsize(to) == size) and (not sha256 or _sha256(to) == sha256):
        return to
    os.makedirs(os.path.dirname(to), exist_ok=True)
    part, http = to + ".part", http or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30, read=120))
    shown, began, first, name = 0.0, time.monotonic(), 0, os.path.basename(to)
    restart = False
    for attempt in range(6):
        have = os.path.getsize(part) if not restart and os.path.isfile(part) else 0
        if size and have == size:
            break
        if size and have > size:
            have = 0
        try:
            with http.stream("GET", url, headers={"Range": f"bytes={have}-"} if have else {}) as r:
                if r.status_code in (401, 403, 404):          # asking again won't change it
                    raise Refused(r.status_code, f"{url.split('?')[0]} answered {r.status_code}")
                if r.status_code == 416 and have and attempt < 5:
                    restart = True               # the partial file can outlive a release
                    continue
                if r.status_code not in (200, 206):
                    raise OSError(f"{url.split('?')[0]} answered {r.status_code}")
                have = first = have if r.status_code == 206 else 0
                with open(part, "ab" if have else "wb") as f:
                    restart = False  # Only now has a stale partial actually been replaced.
                    for chunk in r.iter_bytes():
                        f.write(chunk)
                        have += len(chunk)
                        if size > 3e8 and time.monotonic() - began > 3 and time.monotonic() - shown > (1 if sys.stdout.isatty() else 30):
                            shown = time.monotonic()
                            left = (size - have) / max(1, (have - first) / (shown - began))
                            say(f"  {name}: {have / 1e9:.1f} of {size / 1e9:.1f} GB, about {max(1, round(left / 60))} min left")
            if not size or have >= size:
                break
        except (httpx.HTTPError, OSError) as e:
            if attempt == 5 or isinstance(e, Refused):
                raise
            time.sleep(2 * attempt + 1)
            began = time.monotonic()
    if size and os.path.getsize(part) != size:
        raise OSError(f"{name} has the wrong size; try again")
    if sha256 and _sha256(part) != sha256:
        os.remove(part)
        raise OSError(f"{name} arrived damaged and was thrown away; try again")
    os.replace(part, to)
    return to


def builds(assets: list[str], system: str, machine: str, card: str, cuda: float) -> list[str]:
    """The files of llama.cpp for this computer, best first: the first is the program; one after it may be what CUDA needs beside it."""
    arm = machine.lower() in ("arm64", "aarch64")
    cpu = "arm64" if arm else "x64"
    pick = lambda rx: next((a for a in assets if re.fullmatch(rx, a)), None)      # noqa: E731
    if system == "darwin":
        return [a for a in [pick(rf"llama-b\d+-bin-macos-{cpu}\.(tar\.gz|zip)")] if a]
    where, end = ("win", r"\.zip") if system == "win32" else ("ubuntu", r"\.tar\.gz")
    if card == "nvidia" and cuda:
        have = sorted({m[1] for a in assets if (m := re.fullmatch(rf"llama-b\d+-bin-{where}-cuda-([\d.]+)-{cpu}{end}", a)) and float(m[1]) <= cuda}, key=float, reverse=True)
        if have:
            v = re.escape(have[0])
            return [a for a in (pick(rf"llama-b\d+-bin-{where}-cuda-{v}-{cpu}{end}"), pick(rf"cudart-llama-(b\d+-)?bin-{where}-cuda-{v}-{cpu}{end}")) if a]
    if card and (a := pick(rf"llama-b\d+-bin-{where}-vulkan-{cpu}{end}")):
        return [a]
    return [a for a in [pick(rf"llama-b\d+-bin-{where}-(cpu-)?{cpu}{end}")] if a]


def _cuda() -> float:
    try:
        out = subprocess.run(["nvidia-smi"], capture_output=True, text=True, errors="replace", timeout=10).stdout
        return float(m[1]) if (m := re.search(r"CUDA[A-Za-z ]*Version:\s*([\d.]+)", out)) else 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def _unpack(archive: str, to: str) -> None:
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(to)                    # zipfile keeps every name inside the folder
    else:
        with tarfile.open(archive) as t:
            t.extractall(to, filter="data")


def install(home: str, card: str, say=print, http: httpx.Client | None = None) -> str:
    """llama-server for this computer; the one that is there when there is one. card: "nvidia", "other" or ""."""
    import platform
    if os.path.isfile(exe := _read(home).get("exe", "")):
        return exe
    http = http or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30, read=120))
    r = http.get(RELEASES, params={"per_page": 10})
    r.raise_for_status()
    for release in r.json():
        assets = {a["name"]: a for a in release["assets"]}
        if names := builds(list(assets), sys.platform, platform.machine(), card, _cuda() if card == "nvidia" else 0):
            break
    else:
        raise OSError("llama.cpp has no ready build for this computer; see github.com/ggml-org/llama.cpp")
    at = os.path.join(folder(home), "llama", release["tag_name"])
    say(f"Getting llama.cpp {release['tag_name']} ({sum(assets[n]['size'] for n in names) / 1e6:.0f} MB), the program that runs the model")
    for n in names:
        a = assets[n]
        got = fetch(a["browser_download_url"], os.path.join(at, n), a["size"], (a.get("digest") or "").removeprefix("sha256:"), say, http)
        _unpack(got, at)
        os.remove(got)
    want = "llama-server.exe" if os.name == "nt" else "llama-server"
    exe = next((os.path.join(d, want) for d, _, files in os.walk(at) if want in files), "")
    if not exe:
        raise OSError(f"no {want} in {', '.join(names)}")
    if len(names) > 1:                          # what CUDA needs has to lie beside the program
        for d, _, files in os.walk(at):
            for f in files:
                if d != os.path.dirname(exe) and re.search(r"cu(blas|dart|fft)|\.dll$|\.so", f):
                    shutil.move(os.path.join(d, f), os.path.join(os.path.dirname(exe), f)) if not os.path.exists(os.path.join(os.path.dirname(exe), f)) else None
    if os.name != "nt":
        os.chmod(exe, 0o755)
    if wrong := _wont_start(exe):
        if "libgomp" in wrong and shutil.which("apt-get"):       # a bare Linux: one small system library
            cmd = ["apt-get", "install", "-y", "-q", "libgomp1"]
            say("llama.cpp needs one small system library (libgomp1)")
            subprocess.run(cmd if os.geteuid() == 0 else ["sudo", *cmd])
            wrong = _wont_start(exe)
        if wrong:
            raise OSError(f"llama.cpp doesn't start here: {wrong}")
    _save(home, exe=exe)
    return exe


def _env(exe: str) -> dict:
    return dict(os.environ) if os.name == "nt" else {**os.environ, "LD_LIBRARY_PATH": os.path.dirname(exe) + os.pathsep + os.environ.get("LD_LIBRARY_PATH", "")}


def _wont_start(exe: str) -> str:
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, errors="replace", timeout=60, env=_env(exe), stdin=subprocess.DEVNULL)
        return "" if r.returncode == 0 else ((r.stderr or r.stdout).strip() or f"exit code {r.returncode}")[-300:]
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)[:300]


def _save(home: str, **more) -> dict:
    conf = {**_read(home), **more}
    os.makedirs(folder(home), exist_ok=True)
    _atomic_write(os.path.join(folder(home), "engine.json"), json.dumps(conf, indent=1))
    return conf


def add(home: str, pick, say=print, http: httpx.Client | None = None) -> str:
    """Download a model (pick.Pick) and list it for the server. Returns its name there."""
    at = os.path.join(folder(home), "models", pick.name)
    paths = []
    for f in pick.files:
        say(f"Getting {f['name']} ({f['size'] / 1e9:.1f} GB)")
        paths.append(fetch(f"https://huggingface.co/{pick.repo}/resolve/main/{f['name']}", os.path.join(at, os.path.basename(f["name"])), f["size"], f["sha256"], say, http))
    enlist(home, pick.name, paths[0], next((p for p in paths if "mmproj" in os.path.basename(p).lower()), ""), f"{pick.repo}, {pick.quant}")
    return pick.name


def listed(home: str) -> str:
    """The server's list of models, as text."""
    try:
        with open(os.path.join(folder(home), "models.ini"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def names(home: str) -> list[str]:
    return [n for n in re.findall(r"^\[([^\]]+)\]", listed(home), re.M) if n != "*"]


def sees(home: str, name: str) -> bool:
    """Whether this model has its eyes with it, the file it looks at pictures with."""
    part = listed(home).partition(f"\n[{name}]\n")[2].partition("\n[")[0]
    return "\nmmproj" in "\n" + part


def enlist(home: str, name: str, model: str, eyes: str = "", note: str = "") -> None:
    ini = os.path.join(folder(home), "models.ini")
    if not listed(home):
        cache = os.path.join(folder(home), "conversations")
        os.makedirs(cache, exist_ok=True)
        with open(ini, "w", encoding="utf-8", newline="\n") as f:
            f.write(TUNED.format(cache=cache.replace("\\", "/"), threads=max(2, min(8, (os.cpu_count() or 4) // 2))))
    if name not in names(home):
        with open(ini, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"\n; {note}\n[{name}]\nmodel = {model}\n".replace("\\", "/") + (f"mmproj = {eyes}\n".replace("\\", "/") if eyes else ""))
        stop(home)                              # the server reads its list when it starts; the next question starts it again


def _free(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(.5)                        # Windows asks a closed port three times, two seconds long
        return s.connect_ex(("127.0.0.1", port)) != 0


def address(home: str) -> str:
    """Where the server is or will be. Its port is chosen once, next to whatever else runs here."""
    port = _read(home).get("port") or _save(home, port=next(p for p in range(8090, 8190) if _free(p)))["port"]
    return f"http://127.0.0.1:{port}/v1"


def _up(conf: dict) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{conf['port']}/health", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def running(home: str) -> bool:
    conf = _read(home)
    return bool(conf.get("port")) and _up(conf)


def stop(home: str) -> None:
    """Stop our own server, when it runs."""
    conf = _read(home)
    if not conf.get("pid") or not conf.get("port") or not _up(conf):
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(conf["pid"]), "/T", "/F"], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.killpg(conf["pid"], 15)
    until = time.monotonic() + 10
    while time.monotonic() < until and not _free(conf["port"]):
        time.sleep(.2)


def ensure(base_url: str, home: str = "", wait: float = 60) -> bool:
    """Start the server when base_url is ours and nothing answers there. True when it answers."""
    from .instructions import vaultone_home
    home = home or HOME or vaultone_home()
    conf = _read(home)
    if not conf.get("exe") or base_url.rstrip("/") != f"http://127.0.0.1:{conf.get('port')}/v1":
        return False
    if _up(conf):
        return True
    log = open(os.path.join(folder(home), "server.log"), "w", encoding="utf-8")      # noqa: SIM115  (the server keeps it)
    p = subprocess.Popen([conf["exe"], "--models-preset", os.path.join(folder(home), "models.ini"), "--models-max", "1", "--host", "127.0.0.1", "--port", str(conf["port"])],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=os.path.dirname(conf["exe"]), env=_env(conf["exe"]),
                         **({"creationflags": 0x08000008} if os.name == "nt" else {"start_new_session": True}))       # no window; it lives on after this program
    log.close()
    _save(home, pid=p.pid)
    until = time.monotonic() + wait
    while time.monotonic() < until and (p.poll() is None or not _free(conf["port"])):       # not free: another program of ours was quicker
        if _up(conf):
            return True
        time.sleep(.3)
    return False
