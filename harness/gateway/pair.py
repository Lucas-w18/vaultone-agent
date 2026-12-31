"""One phone invitation per home, shared by setup, the CLI and the running gateway."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ..gpu import file_lock
from . import qr, security

LOCAL_ONLY = ("This gateway only listens on this PC. Sign in to Tailscale on both devices, "
              "then run vaultone serve without --no-tailscale or --bind and try vaultone pair again.")


def _folder(home):
    # The gateway dispatcher also guards any tool argument containing "gateway_token".
    folder = Path(home) / "gateway_token.pair"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def address(binds, port):
    for bind in binds:
        ip = ipaddress.ip_address(security.check_bind(bind))
        if not ip.is_loopback and not getattr(ip, "scope_id", None):
            return f"http://[{ip}]:{port}/" if ip.version == 6 else f"http://{ip}:{port}/"
    return None


@contextmanager
def listening(home, binds, port):
    """Advertise actual binds, including loopback-only. A crash releases the lock."""
    folder = _folder(home)
    path = folder / f"listen-{os.getpid()}"
    with ExitStack() as lifetime:
        # Publish a complete record before a simultaneous CLI can probe its lock.
        with file_lock(str(folder / "lock")):
            path.write_text(" " + " ".join([str(port), *binds]), encoding="ascii")
            lifetime.enter_context(file_lock(str(path)))
        yield


def _running(home):
    """Return a phone URL, an empty string for local only, or None if stopped."""
    folder = _folder(home)
    active = None
    with file_lock(str(folder / "lock")):
        for path in folder.glob("listen-*"):
            try:
                with file_lock(str(path), timeout=0):
                    pass
            except TimeoutError:
                with path.open("rb") as f:
                    f.seek(1)  # Windows locks byte zero.
                    port, *binds = f.read().decode().split()
                active = address(binds, int(port)) or ""
                if active:
                    return active
            else:
                if path.name.removeprefix("listen-").isdigit():
                    path.unlink()
    return active


def _digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def invite(home, url):
    code = secrets.token_urlsafe(16)
    link = url + "#pair=" + code
    rows = qr.matrix(link)
    folder = _folder(home)
    with file_lock(str(folder / "lock")):
        fd = os.open(folder / "code", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"{time.time() + 300} {_digest(code)}")
    return link, rows


def redeem(home, code):
    folder = _folder(home)
    path = folder / "code"
    with file_lock(str(folder / "lock")):
        try:
            expires, digest = path.read_bytes().split()
            if time.time() >= float(expires):
                path.unlink()
                return False
        except (FileNotFoundError, ValueError):
            return False
        if not hmac.compare_digest(digest, _digest(code).encode()):
            return False
        path.unlink()
        return True


def show(home, say=print, find=None):
    url = _running(home)
    if url is None:
        ip, _ = (find or security.tailscale_info)()
        url = address([ip], 8765) if ip else None
        if url:
            say("Start vaultone serve in another window before scanning. Keep it open.")
    if not url:
        say(LOCAL_ONLY)
        return None
    link, rows = invite(home, url)
    say("Scan with your phone within five minutes. Keep this link private. It works once.")
    say(qr.terminal(rows))
    say(link)
    return url
