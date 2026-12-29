"""Gateway security: where it may listen, who may talk to it.

- Bind: loopback (127.0.0.1 / ::1) and Tailscale addresses (100.64.0.0/10,
  fd7a:115c:a1e0::/48) only. 0.0.0.0, :: and every LAN address are refused
  in code, whatever the command line says.
- Auth: a random token in <home>/gateway_token, created on first run. The
  phone sends it once to /login; the cookie it gets back is an HMAC of the
  token (HttpOnly, SameSite=Strict), so rotating the token logs every device out.
- Every request: the Host header must name the gateway (DNS-rebinding guard).
- Every POST: Origin must be the gateway's own origin, and (except /login)
  the X-CSRF-Token header must match the HMAC-derived CSRF token.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time

COOKIE = "vaultone_gw"
COOKIE_MAX_AGE = 400 * 24 * 3600     # browsers cap cookies at 400 days; renewed on every visit, so
                                     # in practice you stay logged in until you log out or rotate the token
TAILSCALE_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
LOOPBACK = (ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1"))


class BindRefused(ValueError):
    pass


# ── where it may listen ─────────────────────────────────────────────────────
def check_bind(addr: str) -> str:
    """Return the normalized address, or raise BindRefused."""
    try:
        ip = ipaddress.ip_address(addr.strip().strip("[]"))
    except ValueError:
        raise BindRefused(f"{addr!r} is not an IP address (bind to 127.0.0.1 or a Tailscale IP)") from None
    if ip.is_unspecified:
        raise BindRefused(f"refusing to bind {addr}: that listens on every interface")
    if ip in LOOPBACK or any(ip in n for n in TAILSCALE_NETS):
        return str(ip)
    raise BindRefused(f"refusing to bind {addr}: only 127.0.0.1 and Tailscale addresses (100.64.0.0/10) are allowed")


def tailscale_info() -> tuple[str | None, str | None]:
    """(IPv4, MagicDNS name) of this machine on the tailnet, or (None, None)."""
    exe = shutil.which("tailscale")
    if not exe and os.name == "nt":              # the Windows installer does not always add it to PATH
        guess = os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Tailscale", "tailscale.exe")
        exe = guess if os.path.isfile(guess) else None
    if exe:
        try:
            import json
            out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=8,
                                 stdin=subprocess.DEVNULL).stdout
            me = json.loads(out).get("Self") or {}
            ips = [a for a in me.get("TailscaleIPs") or [] if ":" not in a]
            name = (me.get("DNSName") or "").rstrip(".") or None
            if ips:
                return check_bind(ips[0]), name
        except (OSError, ValueError, subprocess.SubprocessError, BindRefused):
            pass
    try:                                          # no CLI: look for a 100.64/10 address on this host
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            try:
                return check_bind(info[4][0]), None
            except BindRefused:
                continue
    except OSError:
        pass
    return None, None


def allowed_hosts(binds: list[str], port: int, extra_names: list[str] = ()) -> set[str]:
    hosts = set()
    for b in binds:
        hosts.add(f"[{b}]:{port}" if ":" in b else f"{b}:{port}")
        if ipaddress.ip_address(b).is_loopback:
            hosts.add(f"localhost:{port}")
    for n in extra_names:
        if n:
            hosts |= {f"{n.lower()}:{port}", n.lower()}      # without a port: the same name over https (`tailscale serve`), where a phone may use its microphone
    return {h.lower() for h in hosts}


# ── who may talk to it ──────────────────────────────────────────────────────
def load_or_create_token(path: str) -> tuple[str, bool]:
    """(token, created). The file holds only the token; created 0600 where the OS honors it."""
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            tok = f.read().strip()
        if len(tok) >= 32:
            return tok, False
    return rotate_token(path), True


def rotate_token(path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tok = secrets.token_urlsafe(32)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    os.replace(tmp, path)
    return tok


class Auth:
    def __init__(self, token: str, hosts: set[str]):
        self._token = token.encode()
        self.set_hosts(hosts)
        self.cookie_value = self._derive(b"session-cookie-v1")
        self.csrf_token = self._derive(b"csrf-v1")
        self._play = self._derive(b"play-v1").encode()
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def set_hosts(self, hosts: set[str]) -> None:
        self.hosts = {h.lower() for h in hosts}
        self.origins = {f"{s}://{h}" for h in self.hosts for s in ("http", "https")}

    def _derive(self, label: bytes) -> str:
        return hmac.new(self._token, label, hashlib.sha256).hexdigest()

    def token_ok(self, given: str) -> bool:
        return hmac.compare_digest(given.strip().encode(), self._token)

    def host_ok(self, host: str | None) -> bool:
        return bool(host) and host.strip().lower() in self.hosts

    def origin_ok(self, origin: str | None) -> bool:
        return bool(origin) and origin.strip().lower().rstrip("/") in self.origins

    def cookie_ok(self, cookie_header: str | None) -> bool:
        for part in (cookie_header or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and hmac.compare_digest(v.encode(), self.cookie_value.encode()):
                return True
        return False

    def play_key(self, job: str) -> str:
        """A per-game capability for /play/<job>/<key>/: the game runs in a sandbox (opaque origin, no cookie), so
        the URL itself is the permission to fetch its files, and nothing else."""
        return hmac.new(self._play, job.encode(), "sha256").hexdigest()[:32]

    def play_ok(self, job: str, key: str) -> bool:
        return hmac.compare_digest(key.encode(), self.play_key(job).encode())

    def csrf_ok(self, header: str | None) -> bool:
        return bool(header) and hmac.compare_digest(header.encode(), self.csrf_token.encode())

    def set_cookie(self) -> str:
        return f"{COOKIE}={self.cookie_value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={COOKIE_MAX_AGE}"

    @staticmethod
    def clear_cookie() -> str:
        return f"{COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"

    # login throttle: 5 failures per minute per client address
    def login_allowed(self, client: str, now: float | None = None) -> bool:
        now = now or time.monotonic()
        with self._lock:
            recent = [t for t in self._fails.get(client, []) if now - t < 60]
            self._fails[client] = recent
            return len(recent) < 5

    def login_failed(self, client: str) -> None:
        with self._lock:
            self._fails.setdefault(client, []).append(time.monotonic())
