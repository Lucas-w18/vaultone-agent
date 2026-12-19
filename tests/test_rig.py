"""Exercise the real tool and binary skin on a tiny SaveGLB-shaped fixture."""
import json
import struct

import pytest
from PIL import Image

from harness import media
from harness.rig import spine
from harness.tools import Dispatcher, ToolCall


def _glb(height=3):
    data = b"ABCD" + b"".join(struct.pack("<3f", 1, y, -2) for y in (0, 1, 1.5, 2, 2.5, height))
    doc = {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "buffers": [{"byteLength": len(data)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 4, "byteLength": len(data) - 4}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "type": "VEC3", "count": 6,
                          "min": [0, 0, -3], "max": [2, height, -1]}]}
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, len(header) + len(data) + 28, len(header), b"JSON")
            + header + struct.pack("<I4s", len(data), b"BIN\0") + data)


def test_generate_3d_binds_largest_only_on_request(tmp_path, monkeypatch):
    Image.new("RGB", (8, 8)).save(tmp_path / "prop.png")
    folder = tmp_path / "media"
    folder.mkdir()
    source = folder / "model.glb"
    source.write_bytes(_glb())
    (folder / "small.glb").write_bytes(b"shape only")
    monkeypatch.setattr(media, "generate", lambda *a, **kw: ["media/small.glb", "media/model.glb"])
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={})
    args = {"image": "prop.png"}
    dest = folder / "model-spine.glb"
    assert not d.execute(ToolCall("generate_3d", args)).is_error
    assert d.execute(ToolCall("generate_3d", dict(args, rig="unknown"))).is_error
    assert not dest.exists()
    call = ToolCall("generate_3d", dict(args, rig="spine"))
    result = d.execute(call)
    assert not result.is_error and dest.name in result.content
    assert source.read_bytes() == _glb()
    assert json.loads(dest.with_suffix(".json").read_text())["source"] == "media/model.glb"
    assert d.execute(call).is_error

    raw = dest.read_bytes()
    assert struct.unpack_from("<I", raw, 8)[0] == len(raw)
    end = 20 + struct.unpack_from("<I", raw, 12)[0]
    doc, data = json.loads(raw[20:end]), raw[end + 8:]
    assert data.startswith(_glb()[-76:])
    assert doc["buffers"][0]["byteLength"] == len(data)
    assert doc["scenes"][0]["nodes"] == [0, 1]
    skin = doc["skins"][doc["nodes"][0]["skin"]]
    assert skin["joints"] == [1, 2, 3]
    attrs = doc["meshes"][0]["primitives"][0]["attributes"]

    def values(index, fmt):
        view = doc["bufferViews"][doc["accessors"][index]["bufferView"]]
        start = view["byteOffset"]
        return list(struct.iter_unpack(fmt, data[start:start + view["byteLength"]]))

    joints = values(attrs["JOINTS_0"], "4B")
    weights = values(attrs["WEIGHTS_0"], "4B")
    assert doc["accessors"][attrs["WEIGHTS_0"]]["normalized"]
    assert len(weights) == len(joints) == 6
    assert all(sum(w) == 255 for w in weights)
    assert weights[0][0] == weights[-1][2] == 255 and joints[-1][2] == 2
    assert weights[1][:2] == (127, 128) and weights[3][1:3] == (127, 128)
    world = [0, 0, 0]
    for joint, matrix in zip(skin["joints"], values(skin["inverseBindMatrices"], "<16f"), strict=True):
        world = [a + b for a, b in zip(world, doc["nodes"][joint]["translation"])]
        assert list(matrix[12:15]) == [-v for v in world]


@pytest.mark.parametrize("data", [_glb()[:-4], _glb(height=0)])
def test_bad_glb_leaves_no_output(tmp_path, data):
    src, dest = tmp_path / "input.glb", tmp_path / "output.glb"
    src.write_bytes(data)
    with pytest.raises(ValueError):
        spine(src, dest)
    assert not dest.exists()
