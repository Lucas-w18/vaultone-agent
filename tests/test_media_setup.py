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
