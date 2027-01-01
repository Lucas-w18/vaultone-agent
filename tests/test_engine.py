"""The model program sets itself up, and what other tools have is plugged in."""
import hashlib
import json
import os
import tarfile
from pathlib import Path

import httpx
import pytest

from harness import bring, engine, media_setup, paths, pick

ASSETS = ["llama-b9-bin-win-cuda-12.4-x64.zip", "llama-b9-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip",
          "llama-b9-bin-win-vulkan-x64.zip", "llama-b9-bin-win-cpu-x64.zip", "llama-b9-bin-win-cpu-arm64.zip", "llama-b9-bin-ubuntu-vulkan-x64.tar.gz", "llama-b9-bin-ubuntu-x64.tar.gz",
          "llama-b9-bin-macos-arm64.tar.gz"]


@pytest.mark.parametrize("system, machine, card, cuda, want", [
    ("win32", "AMD64", "nvidia", 13.5, ["llama-b9-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"]),
    ("win32", "AMD64", "nvidia", 13.0, ["llama-b9-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]),
    ("win32", "AMD64", "nvidia", 11.0, ["llama-b9-bin-win-vulkan-x64.zip"]), ("win32", "AMD64", "other", 0, ["llama-b9-bin-win-vulkan-x64.zip"]),
    ("win32", "AMD64", "", 0, ["llama-b9-bin-win-cpu-x64.zip"]), ("win32", "ARM64", "", 0, ["llama-b9-bin-win-cpu-arm64.zip"]),
    ("linux", "x86_64", "nvidia", 13.5, ["llama-b9-bin-ubuntu-vulkan-x64.tar.gz"]), ("linux", "x86_64", "", 0, ["llama-b9-bin-ubuntu-x64.tar.gz"]),
    ("darwin", "arm64", "other", 0, ["llama-b9-bin-macos-arm64.tar.gz"]), ("darwin", "x86_64", "", 0, [])])
def test_each_computer_gets_its_build(system, machine, card, cuda, want):
    assert engine.builds(ASSETS, system, machine, card, cuda) == want


def _web(data, broken=0):
    """A server that breaks off the first answers half way and can go on from the middle."""
    seen = []

    def answer(r):
        start = int(r.headers.get("range", "bytes=0-")[6:-1])
        seen.append(start)
        if len(seen) <= broken:
            def half():
                yield data[start:start + 10]
                raise httpx.ReadError("gone")
            return httpx.Response(206 if start else 200, content=half())
        return httpx.Response(206 if start else 200, content=data[start:])
    return httpx.Client(transport=httpx.MockTransport(answer)), seen


def test_a_download_goes_on_where_it_broke_off(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    data = bytes(range(200))
    web, seen = _web(data, broken=2)
    to = engine.fetch("https://x/m.gguf", str(tmp_path / "m.gguf"), 200, hashlib.sha256(data).hexdigest(), http=web)
    assert Path(to).read_bytes() == data and seen[0] == 0 and seen[-1] > 0 and not list(tmp_path.glob("*.part"))


def test_stale_resume_without_size_retries_from_the_start(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    (tmp_path / "archive.part").write_bytes(b"old release")
    web = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(416) if "Range" in r.headers else httpx.Response(200, content=b"new")))
    got = engine.fetch("https://x/archive", str(tmp_path / "archive"), http=web)
    assert Path(got).read_bytes() == b"new"


def test_a_damaged_download_is_not_kept(tmp_path):
    with pytest.raises(OSError, match="damaged"):
        engine.fetch("https://x/m.gguf", str(tmp_path / "m.gguf"), 5, "0" * 64, http=_web(b"12345")[0])
    assert not list(tmp_path.iterdir())


def test_an_archive_cannot_write_outside(tmp_path):
    a = tmp_path / "a.tar.gz"
    (tmp_path / "f").write_text("x")
    with tarfile.open(a, "w:gz") as t:
        t.add(tmp_path / "f", "../evil")
    with pytest.raises(tarfile.TarError):
        engine._unpack(str(a), str(tmp_path / "out"))
    assert not (tmp_path / "evil").exists()


def test_models_are_listed_once_and_a_foreign_server_is_left_alone(tmp_path, monkeypatch):
    home = str(tmp_path)
    for _ in 1, 2:
        engine.enlist(home, "star", "C:\\m\\star.gguf", "C:\\m\\mmproj.gguf")
    engine.enlist(home, "plain", "/m/plain.gguf")
    assert engine.names(home) == ["star", "plain"] and engine.sees(home, "star") and not engine.sees(home, "plain")
    assert 2 <= int(engine.listed(home).split("threads = ")[1].split()[0]) <= 8
    assert "model = C:/m/star.gguf" in engine.listed(home) and engine.address(home) == engine.address(home)
    engine._save(home, exe="never-run")
    monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    assert not engine.ensure("http://127.0.0.1:1/v1", home)


def test_a_new_model_makes_a_running_server_start_again(tmp_path, monkeypatch):
    home, ran = str(tmp_path), []
    engine._save(home, exe="x", port=1, pid=4242)
    monkeypatch.setattr(engine, "_up", lambda conf: True)
    monkeypatch.setattr(engine, "_free", lambda port: bool(ran))
    monkeypatch.setattr(engine.subprocess, "run", lambda cmd, **k: ran.append(cmd[2]))
    monkeypatch.setattr(engine.os, "killpg", lambda pid, sig: ran.append(str(pid)), raising=False)
    engine.enlist(home, "one", "/m/one.gguf")
    engine.enlist(home, "one", "/m/one.gguf")
    assert ran == ["4242"]


def _user(tmp_path):
    u = tmp_path / "user"
    for p, text in {".claude.json": json.dumps({"mcpServers": {"shop": {"command": "npx", "args": ["s"], "env": {"SHOP_TOKEN": "s3cret", "MODE": "${MODE}"}}}, "oauthAccount": {"x": "login"}}),
                    ".cursor/mcp.json": json.dumps({"mcpServers": {"shop": {"command": "other"}, "web": {"url": "https://m.example/mcp", "headers": {"Authorization": "Bearer t0ken"}}, "off": {"command": "x", "disabled": True}}}),
                    ".codex/config.toml": '[mcp_servers.docs]\ncommand = "docs"\n', ".codex/AGENTS.md": "Write tests first.", ".claude/agents/reviewer.md": "---\nname: reviewer\n---\nReview.",
                    ".claude/skills/pdf/SKILL.md": "x", ".lmstudio/models/a/b/Flint-7B-Q4_K_M.gguf": "g", ".lmstudio/models/a/b/mmproj-Flint.gguf": "g"}.items():
        (u / p).parent.mkdir(parents=True, exist_ok=True)
        (u / p).write_text(text)
    return str(u)


def test_what_other_tools_have_is_plugged_in(tmp_path, monkeypatch):
    user, home = _user(tmp_path), str(tmp_path / "home")
    monkeypatch.setenv("APPDATA", str(tmp_path / "user" / "none"))
    for k in ("MCP_SHOP_SHOP_TOKEN", "MCP_WEB_AUTHORIZATION"):
        monkeypatch.setenv(k, "")                                   # put back after the test
    Path(home).mkdir()
    before = {p: p.read_bytes() for p in Path(user).rglob("*") if p.is_file()}
    f = bring.look(home, user)
    assert f.skills == 1 and {n: w for n, (w, _) in f.connectors.items()} == {"shop": "Claude Code", "web": "Cursor", "docs": "Codex"}
    bring.take(home, f, say=lambda s: None)
    conf = Path(home, "mcp.json").read_text()
    got = json.loads(conf)["mcpServers"]
    assert got["shop"]["env"] == {"SHOP_TOKEN": "${MCP_SHOP_SHOP_TOKEN}", "MODE": "${MODE}"} and got["web"]["headers"] == {"Authorization": "Bearer ${MCP_WEB_AUTHORIZATION}"}
    assert "s3cret" not in conf and "t0ken" not in conf and "MCP_SHOP_SHOP_TOKEN=s3cret" in Path(home, ".env").read_text()
    assert "Write tests first." in Path(home, "AGENTS.md").read_text() and Path(home, "agents", "reviewer.md").is_file() and engine.names(home) == ["flint-7b-q4-k-m"] and engine.sees(home, "flint-7b-q4-k-m")
    assert not bring.look(home, user).new() and before == {p: p.read_bytes() for p in Path(user).rglob("*") if p.is_file()}


def test_making_things_is_matched_to_the_card_and_set_up_on_a_yes(tmp_path, monkeypatch):
    class Sizes:
        def get(self, url, params=None):
            repo = url.removeprefix(media_setup.HF + "api/models/")
            files = [u.split("/resolve/main/")[1] for _, u in media_setup.SOURCES.values() if u.startswith(repo + "/resolve/")]
            return httpx.Response(200, json={"siblings": [{"rfilename": f, "size": 6_000_000_000} for f in files]})
    big, none = pick.PC("NVIDIA", 16, 64, 500, 8), pick.PC("", 0, 64, 500, 8)
    free, agreed = pick.makers(big, Sizes()), pick.makers(big, Sizes(), agreed=True)
    assert not {m.piece for m in free} & set(pick.AGREE) and any(m.piece in pick.AGREE for m in agreed) and pick.makers(none, Sizes()) == []
    got = []
    monkeypatch.setattr(pick, "look", lambda: big)
    monkeypatch.setattr(pick, "makers", lambda pc, agreed=False: free)
    monkeypatch.setattr(media_setup, "install_comfy", lambda home, gpu, say: got.append("comfy") or "C:/x")
    monkeypatch.setattr(paths, "find_ffmpeg", lambda cfg: None)
    monkeypatch.setattr(media_setup, "download", lambda cfg, names, say: got.append(names) or 0)
    assert media_setup.easy(None, str(tmp_path), say=lambda s: None, ask=lambda q: "n") == 0 and not got
    said = []
    assert media_setup.easy(None, str(tmp_path), say=said.append, ask=lambda q: "music") == 0 and "ffmpeg" in said[-1]
    assert got == ["comfy", ["music"]] and json.loads((tmp_path / "media.json").read_text()) == {"comfy_dir": "C:/x"}


def test_fetch_rechecks_cached_checksum(tmp_path):
    dest = tmp_path / "artifact"
    dest.write_bytes(b"wrong")
    web, seen = _web(b"right")
    for _ in range(2):
        engine.fetch("https://x/artifact", str(dest), 5, hashlib.sha256(b"right").hexdigest(), http=web)
    assert dest.read_bytes() == b"right" and seen == [0]


def test_short_download_without_checksum_stays_resumable(tmp_path):
    dest = tmp_path / "artifact"
    with pytest.raises(OSError):
        engine.fetch("https://x/artifact", str(dest), 5, http=_web(b"ri")[0])
    assert not dest.exists()
    web, seen = _web(b"right")
    engine.fetch("https://x/artifact", str(dest), 5, http=web)
    assert seen == [2] and dest.read_bytes() == b"right"


def test_engine_recovers_from_non_object_settings(tmp_path, monkeypatch):
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "engine.json").write_text("null")
    monkeypatch.setattr(engine, "_free", lambda p: True)
    assert engine.address(str(tmp_path)) == "http://127.0.0.1:8090/v1"


def test_bring_skips_malformed_connector_lists(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / ".claude.json").write_text('{"mcpServers": ["broken"]}')
    assert not bring.look(str(home), str(tmp_path)).connectors


def test_bring_keeps_unusable_connector_settings(tmp_path):
    home = tmp_path
    path = home / "mcp.json"
    path.write_text('{"mcpServers": ["mine"]}')
    bring.take(str(home), bring.Found(connectors={"a": ("test", {"command": "stub"})}))
    assert json.loads(path.read_text()) == {"mcpServers": ["mine"]}


def test_missing_model_shard_is_not_offered():
    assert not pick.quants([{"name": "a-Q4_K_M-00001-of-00002.gguf", "size": 500}])


def test_full_drive_cannot_fit_a_model():
    assert not pick.fits(pick.PC(vram=32, disk=0), 6)


def test_disk_check_uses_the_model_destination(tmp_path, monkeypatch):
    from types import SimpleNamespace
    home = tmp_path / "Müller's home"
    home.mkdir()
    monkeypatch.setenv("VAULTONE_HOME", str(home))
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    monkeypatch.setattr(engine, "HOME", "")
    monkeypatch.setattr(pick, "_card", lambda: ("", 0))
    monkeypatch.setattr(pick, "_run", lambda *_: "")
    monkeypatch.setattr(pick.shutil, "disk_usage", lambda path: SimpleNamespace(free=0 if Path(path) == home else 1e12))
    assert pick.look().disk == 0


def test_engine_does_not_use_an_invalid_port(tmp_path, monkeypatch):
    engine._save(str(tmp_path), port="bad")
    monkeypatch.setattr(engine, "_free", lambda _: True)
    assert engine.address(str(tmp_path)) == "http://127.0.0.1:8090/v1"


@pytest.mark.skipif(os.name == "nt", reason="Windows unpacks a finished build")
def test_comfyui_goes_on_after_its_packages_stopped(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace
    src = tmp_path / "ComfyUI-1.0"
    src.mkdir()
    (src / "main.py").write_text("")
    uv = tmp_path / "uv"
    uv.write_text("")

    def fetch(url, to, **_):
        os.makedirs(os.path.dirname(to), exist_ok=True)
        with tarfile.open(to, "w:gz") as t:
            t.add(src, "ComfyUI-1.0")
        return to
    monkeypatch.setattr(media_setup.httpx, "get", lambda *a, **k: SimpleNamespace(raise_for_status=lambda: SimpleNamespace(json=lambda: {"tag_name": "v1.0"})))
    monkeypatch.setattr(engine, "fetch", fetch)
    monkeypatch.setattr("shutil.which", lambda _: str(uv))
    ends = iter([0, 1, 0, 0])
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=next(ends)))
    with pytest.raises(OSError, match="packages failed"):
        media_setup.install_comfy(str(tmp_path / "home"), "")
    at = media_setup.install_comfy(str(tmp_path / "home"), "")
    assert os.path.isfile(os.path.join(at, "ComfyUI", "main.py"))


def test_bring_reads_instructions_from_an_old_editor(tmp_path):
    (tmp_path / "AGENTS.md").write_bytes("Café zuerst".encode("cp1252"))
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "AGENTS.md").write_text("mine")
    assert [w for w, _ in bring.look(str(tmp_path), str(tmp_path)).texts] == ["Codex"]


def test_rejected_range_stays_rejected_across_transient_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    (tmp_path / "archive.part").write_bytes(b"old release")
    starts = []

    def answer(request):
        if "Range" in request.headers:
            return httpx.Response(416)
        starts.append(1)
        return httpx.Response(503) if len(starts) < 4 else httpx.Response(200, content=b"new")
    with httpx.Client(transport=httpx.MockTransport(answer)) as web:
        got = engine.fetch("https://x/archive", str(tmp_path / "archive"), http=web)
    assert Path(got).read_bytes() == b"new"
