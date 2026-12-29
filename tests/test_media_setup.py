import httpx

from harness import media_setup, workflows


def _comfy(tmp_path):
    (tmp_path / "ComfyUI").mkdir()
    (tmp_path / "ComfyUI" / "main.py").write_text("")
    return {"comfy_dir": str(tmp_path), "url": "http://x"}


def test_every_file_a_piece_needs_has_an_official_source():
    for name, _, files, _ in media_setup.PIECES:
        for f in files:
            assert f in media_setup.SOURCES, (name, f)


def test_status_lists_missing_files(tmp_path):
    cfg = _comfy(tmp_path)
    (tmp_path / "ComfyUI" / "models" / "checkpoints").mkdir(parents=True)
    (tmp_path / "ComfyUI" / "models" / "checkpoints" / workflows.ACE_STEP).write_bytes(b"x")
    s = {p["name"]: p for p in media_setup.status(cfg)}
    assert s["music"]["missing"] == [] and s["ltx"]["missing"] == list(workflows.LTX)


def test_download_resumes_and_explains_gated_repos(tmp_path):
    cfg = _comfy(tmp_path)
    part = tmp_path / "ComfyUI" / "models" / "checkpoints" / (workflows.ACE_STEP + ".part")
    part.parent.mkdir(parents=True)
    part.write_bytes(b"abc")
    seen = []

    def handler(req):
        if "/api/models/" in str(req.url):          # sizes and checksums: not told today
            return httpx.Response(503)
        seen.append(req.headers.get("range"))
        if "Lightricks" in str(req.url):
            return httpx.Response(401)
        return httpx.Response(206, content=b"def")
    said = []
    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert media_setup.download(cfg, ["music"], http=http, say=said.append) == 0
    assert (part.parent / workflows.ACE_STEP).read_bytes() == b"abcdef" and seen == ["bytes=3-"]
    assert media_setup.download(cfg, ["ltx"], http=http, say=said.append) == 1
    assert any("accept the license" in s and "HF_TOKEN" in s for s in said)
    assert media_setup.download(cfg, ["nope"], http=http, say=said.append) == 2


def test_an_idle_timer_leaves_comfyui_running_while_another_process_renders(tmp_path, monkeypatch):
    from harness import gpu, media
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path))
    did = []
    monkeypatch.setattr(media, "_stop", lambda: did.append("stopped"))
    monkeypatch.setattr(media, "_stop_later", lambda: did.append("asked again later"))
    with gpu.model_turn(str(tmp_path)):
        media._stop_if_idle()
    media._stop_if_idle()
    assert did == ["asked again later", "stopped"]


def test_a_comfyui_that_a_command_left_behind_is_shut_before_the_model_goes_on(monkeypatch):
    import httpx

    from harness import media
    queue, stopped = {"queue_running": [["x"]], "queue_pending": []}, []

    class Fake:
        def __init__(self, cfg):
            self.url, self.http = "http://127.0.0.1:1", self

        def get(self, url, timeout):
            return httpx.Response(200, json=queue)

        def stop(self):
            stopped.append(1)
    monkeypatch.setattr(media, "Comfy", Fake)
    monkeypatch.setattr(media, "GAP", 0)
    monkeypatch.setattr(media.socket, "create_connection", lambda *a, **k: type("S", (), {"close": lambda self: None})())
    assert not media.close_idle({"url": "http://127.0.0.1:1"}) and not stopped       # a render in the background goes on
    queue["queue_running"] = []
    assert media.close_idle({"url": "http://127.0.0.1:1"}) and stopped

    def refused(*a, **k):
        raise ConnectionRefusedError
    monkeypatch.setattr(media.socket, "create_connection", refused)
    assert not media.close_idle({"url": "http://127.0.0.1:1"})


def test_the_model_waits_for_a_render_an_agent_left_running(monkeypatch):
    from harness import media
    looks, closed = [True, True, True, False, True], []       # busy, then a gap between two pictures, busy again, done
    monkeypatch.setattr(media, "GAP", 0)
    monkeypatch.setattr(media, "_rendering", lambda cfg: looks.pop(0) if looks else False)
    monkeypatch.setattr(media, "Comfy", lambda cfg: type("C", (), {"stop": lambda self: closed.append(not looks)})())
    assert media.after_render({}) and closed == [True]
    monkeypatch.setattr(media, "_rendering", lambda cfg: None)
    assert not media.after_render({})


def test_a_comfyui_of_another_process_is_not_taken_for_our_own_dead_one(monkeypatch):
    from harness import media
    monkeypatch.setattr(media, "_proc", type("P", (), {"poll": lambda self: 1})())       # an agent shut ours between two turns
    monkeypatch.setattr(media, "give_way", lambda clean: False)
    monkeypatch.setattr(media.time, "sleep", lambda s: None)
    c = media.Comfy({"url": "http://127.0.0.1:1"})
    looks = [True, {"status": {"completed": True}, "outputs": {}}]
    c.up, c._wedged, c._submit, c._known = lambda: True, lambda: False, lambda graph: "1", lambda pid: looks.pop(0)
    c.start()
    assert c.run({}) == []
