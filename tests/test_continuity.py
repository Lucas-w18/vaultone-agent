import json
from contextlib import contextmanager

import pytest
from PIL import Image

from scripts import continuity as trial


def sidecar(*keys):
    return {"tool": "make_ad", "scenes": [f"woman at the door  [{trial.ads.CAMERAS[k]}]" for k in keys]}


@pytest.mark.parametrize("interiors", [None, [1, 2]])
def test_location_references(tmp_path, monkeypatch, interiors):
    rows = trial.plan(sidecar("talk", "macro", "pov", "static"), "raincoat", 50)
    refs = []
    for name, color in zip(("product", "cast", "location"), ("blue", "red", "green")):
        path = tmp_path / f"{name}.png"
        Image.new("RGB", (10, 10), color).save(path)
        refs.append(path)
    locked = False
    calls = []

    @contextmanager
    def turn():
        nonlocal locked
        locked = True
        yield
        locked = False

    class Client:
        def up(self):
            return True

        def upload(self, data, name):
            assert locked
            return data

        def run(self, graph):
            assert locked
            calls.append(graph)
            return [(graph["extra"] or [graph["item"]])[-1]]

        def fetch(self, result):
            return result

    def scene(cfg, item, prompt, extra, magic):
        assert not magic
        return dict(item=item, extra=extra, prompt=prompt, noise={"inputs": {}})

    monkeypatch.setattr(trial.gpu, "model_turn", turn)
    monkeypatch.setattr(trial.media, "Comfy", lambda cfg: Client())
    monkeypatch.setattr(trial.workflows, "ideogram_scene", scene)
    out = tmp_path / "review"
    trial.compare({"ideogram": True}, rows, *refs, out, interiors=interiors)
    product, cast, location = [trial.media.as_png(p.read_bytes()) for p in refs]
    assert not locked
    saved = json.loads((out / "plan.json").read_text())
    for i, row in enumerate(rows):
        a = calls.pop(0)
        assert a["extra"] == ([cast] if i in (0, 3) else [])
        if interiors is not None:
            selected = i + 1 in interiors
            assert saved[i].pop("add_room") == selected
            if not selected:
                assert (out / f"location{i+1}.png").read_bytes() == (out / f"cutout{i+1}.png").read_bytes()
                continue
        b = calls.pop(0)
        assert a["item"] == b["item"] == product
        assert b["extra"] == ([location] if interiors is None else a["extra"] + [location])
        assert a["prompt"] == b["prompt"] == row["prompt"]
        assert a["noise"] == b["noise"] == {"inputs": {"noise_seed": 50 + i}}
    assert not calls and saved == rows
    with Image.open(out / "comparison.png") as sheet:
        assert sheet.size == (1024, 896)
    with pytest.raises(FileExistsError):
        trial.compare({"ideogram": True}, rows, *refs, out)


def test_continuity_rejects_bad_camera_seed_and_disabled_model(monkeypatch):
    for invalid in ([], [0], [1, 2]):
        with pytest.raises(ValueError, match="one-based"):
            trial.compare({}, [{}], None, None, None, None, interiors=invalid)
    with pytest.raises(ValueError, match="camera"):
        trial.plan({"tool": "make_ad", "scenes": ["unknown"]}, "", 0)
    with pytest.raises(ValueError, match="seed"):
        trial.plan(sidecar("talk", "macro"), "", 2**64 - 1)
    monkeypatch.delenv("VAULTONE_IDEOGRAM", raising=False)
    with pytest.raises(ValueError, match="Ideogram"):
        trial.compare({"ideogram": False}, [], None, None, None, None)
