import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from delegation import parse
from harness.init import TEMPLATES_DIR, init_home
from harness.skills import discover
from tests.conftest import REAL_CHECK_ALLOW, REAL_CHECK_PATTERNS

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_public", REPO / "scripts" / "check_public.py")
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


# ── templates + init ─────────────────────────────────────────────────────────
def test_templates_are_complete_and_valid():
    names = {str(p.relative_to(TEMPLATES_DIR)).replace("\\", "/") for p in Path(TEMPLATES_DIR).rglob("*") if p.is_file()}
    assert names == {"AGENTS.md", "SOUL.md", "USER.md", "DELEGATION.md", "state.md", "skills/example-skill/SKILL.md",
                     "HEARTBEAT.md", "mcp.json", "agents/captain.md"}
    rules = parse((Path(TEMPLATES_DIR) / "DELEGATION.md").read_text(encoding="utf-8"))
    assert {r.decision for r in rules} == {"never"}          # a new install: only the keys file; each person sets the rest
    ss = discover([(str(Path(TEMPLATES_DIR) / "skills"), True)])
    assert "example-skill" in ss.skills and not ss.warnings


def test_init_copies_and_never_overwrites(temp_home):
    out = dict(init_home(str(temp_home)))
    assert out["SOUL.md"] == "created" and out["skills/example-skill/SKILL.md"] == "created"
    for d in ("skills", "sessions", "workspace", "vision"):
        assert (temp_home / d).is_dir()
    from harness.app import Project
    assert not Project.at(str(temp_home)).agents()[0]          # a new home starts with VaultOne alone
    (temp_home / "SOUL.md").write_text("MY OWN SOUL", encoding="utf-8")
    again = dict(init_home(str(temp_home)))
    assert set(again.values()) == {"kept"}
    assert (temp_home / "SOUL.md").read_text(encoding="utf-8") == "MY OWN SOUL"


def test_init_home_is_what_the_engine_loads(temp_home):
    from harness.app import Project
    init_home(str(temp_home))
    (temp_home / "SOUL.md").write_text("SOUL-MARKER", encoding="utf-8")
    p = Project.at(models_path=str(REPO / "models.yaml"))
    assert p.home == os.path.realpath(str(temp_home)) and p.rules_path == str(temp_home / "DELEGATION.md")
    prompt = p.system_prompt(p.skills())
    assert "SOUL-MARKER" in prompt and "example-skill" in prompt
    assert p.gate().check("state_update", {"section": "tasks", "content": "x"}) == "ask"


# ── public-content check ─────────────────────────────────────────────────────
def test_detects_personal_content():
    at, dom = "@", "gmail.com"
    text = "\n".join([
        "C:" + "\\Users\\" + "alice" + "\\AppData\\x",
        "C:" + "\\\\Users\\\\" + "alice" + "\\\\x",             # JSON-escaped
        "/home/" + "bob" + "/code", "/c/Users/" + "carol" + "/x",
        "mail me: dave" + at + dom,
        "key = sk-ant-" + "a" * 30,
        "token ghp_" + "b" * 36,
        "-----BEGIN RSA " + "PRIVATE KEY-----",
    ])
    kinds = [k for _, k, _ in check.scan_text(text, check.GENERIC)]
    assert kinds.count("windows home path") == 2 and "posix home path" in kinds and "git-bash home path" in kinds
    for k in ("email address", "OpenAI/Anthropic key", "GitHub token", "private key block"):
        assert k in kinds, k


def test_allows_placeholders_and_example_addresses():
    text = ("C:\\Users\\<you>\\x  /home/user/x  /Users/{name}  noreply" + "@anthropic.com  "
            "someone" + "@example.com  a" + "@exfil.invalid  sk-test  C:\\Users\\Public\\x")
    assert check.scan_text(text, check.GENERIC) == []


def test_private_patterns_file(tmp_path):
    p = tmp_path / "patterns.txt"
    p.write_text("# comment\nSecretName\nre:proj-\\d{4}\n", encoding="utf-8")
    pats = check.load_private(str(p))
    hits = check.scan_text("hello secretname and PROJ-1234", pats)
    assert [h[2] for h in hits] == ["secretname", "PROJ-1234"]


@pytest.mark.skipif(subprocess.run(["git", "-C", str(REPO), "rev-parse"], capture_output=True).returncode != 0,
                    reason="not a git checkout (e.g. a downloaded ZIP): nothing to publish from here")
def test_public_repo_has_no_personal_content(monkeypatch):
    """Scans everything git would publish, with your private patterns
    (read-only, from your real ~/.vaultone/check_patterns.txt if present)."""
    monkeypatch.setenv("VAULTONE_CHECK_ALLOW", REAL_CHECK_ALLOW)
    monkeypatch.setattr(check, "ALLOWED", None)
    findings = check.scan(str(REPO), REAL_CHECK_PATTERNS)
    assert findings == [], "\n" + "\n".join(f"{f['file']}:{f['line']}: {f['kind']}" for f in findings)


def test_tailscale_keys_and_real_tailnet_names_are_caught_but_placeholders_pass():
    kinds = [k for _, k, _ in check.scan_text(
        "tskey" + "-auth-kAbCdEf123-XyZ987654321 and https://box.tail1234ab" + ".ts.net/x", check.GENERIC)]
    assert kinds == ["Tailscale key", "tailnet name"]
    assert check.scan_text("open http://machine.tailnet.ts.net or <host>.<tailnet>.ts.net", check.GENERIC) == []


def test_machine_identifiers_files_and_image_metadata(tmp_path, monkeypatch):
    import struct
    import zlib
    monkeypatch.setattr(check, "machine_values", lambda: [("this machine on Tailscale", "100.99.1.2"),
                                                          ("another device on your tailnet", "galaxy-s30")])
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.md").write_text("ip 100.99.1.2\nphone galaxy-s30\nnot 100.99.1.23 or galaxy-s300\n")
    (tmp_path / ".env").write_text("X=1\n")
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "soul.md").write_text("a template\n")

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    (tmp_path / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"tEXt", b"Author\0me") + chunk(b"IEND", b""))
    got = sorted((f["file"], f["kind"]) for f in check.scan(str(tmp_path), patterns_path=""))
    assert got == [(".env", "file that should never be public"), ("a.md", "another device on your tailnet"),
                   ("a.md", "this machine on Tailscale"), ("p.png", "photo metadata")]


def test_binary_files_are_scanned_as_text(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "machine_values", list)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01\x02binary\x00" + ("hf_" + "a" * 34).encode() + b"\x00")
    (tmp_path / "log.txt").write_bytes(("token hf_" + "b" * 34).encode("utf-16"))
    (tmp_path / "clean.bin").write_bytes(b"\x00\x01\x02nothing here\x00")
    (tmp_path / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)  # no metadata, no text scan
    got = sorted((f["file"], f["kind"]) for f in check.scan(str(tmp_path), patterns_path=""))
    assert got == [("blob.bin", "Hugging Face token"), ("log.txt", "Hugging Face token")]


def test_history_scan_finds_a_secret_that_was_deleted_later(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "machine_values", list)
    g = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "x.txt").write_text("hf_" + "a" * 34 + "\n")
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-qm", "oops"], check=True)
    (tmp_path / "x.txt").write_text("clean\n")
    subprocess.run(g + ["commit", "-qam", "fix"], check=True)
    assert check.scan(str(tmp_path), patterns_path="") == []
    hist = check.scan_history(str(tmp_path), "HEAD", patterns_path="")
    assert [f["kind"] for f in hist] == ["Hugging Face token"]


def test_the_wheel_ships_every_template(tmp_path):
    """`vaultone init` on a pip install copies from the wheel, so a template missing there never reaches users."""
    import shutil
    import sys
    import zipfile
    root = Path(__file__).resolve().parents[1]
    src = tmp_path / "src"                           # a clean copy: a stale build/ folder can't stand in
    junk = shutil.ignore_patterns("__pycache__", "*.pyc")
    for d in ("harness", "delegation", "templates"):
        shutil.copytree(root / d, src / d, ignore=junk)
    for f in ("setup.py", "pyproject.toml", "MANIFEST.in", "README.md", "LICENSE", "models.yaml"):
        shutil.copy(root / f, src / f)
    out = subprocess.run([sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "-w", str(tmp_path), str(src)],
                         capture_output=True, text=True)
    if out.returncode:
        pytest.skip(f"cannot build a wheel here: {out.stderr.strip()[-200:]}")
    wheel = next(tmp_path.glob("vaultone-*.whl"))
    shipped = {n.split("harness/_defaults/", 1)[1] for n in zipfile.ZipFile(wheel).namelist()
               if n.startswith("harness/_defaults/")}
    templates = {p.relative_to(root).as_posix() for p in (root / "templates").rglob("*") if p.is_file()}
    assert templates <= shipped and "models.yaml" in shipped
