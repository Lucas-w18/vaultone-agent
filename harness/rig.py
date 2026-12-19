"""Bind the single, upright mesh from ComfyUI SaveGLB to a three-joint spine.

The source stays intact. Append joint indices, weights and inverse bind matrices
to the existing binary buffer so the original UVs and embedded textures survive.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path


def _weights(height: float) -> bytes:
    # One-dimensional heat diffusion across the two joint boundaries.
    # Use the same weights at UV seams, even when vertices have been split.
    def above(boundary):
        return round(127.5 * (1 + math.erf((height - boundary) / 0.10)))

    mid, top = above(1 / 3), above(2 / 3)
    return bytes((255 - mid, mid - top, top, 0))


def _bind(doc: dict, data: bytearray) -> None:
    if (doc["nodes"] != [{"mesh": 0}] or doc["scenes"] != [{"nodes": [0]}]
            or len(doc["meshes"]) != 1 or len(doc["meshes"][0]["primitives"]) != 1
            or "skins" in doc or len(doc["buffers"]) != 1 or "uri" in doc["buffers"][0]):
        raise ValueError("expected a single untransformed SaveGLB mesh")
    attrs = doc["meshes"][0]["primitives"][0]["attributes"]
    pos = doc["accessors"][attrs["POSITION"]]
    view = doc["bufferViews"][pos["bufferView"]]
    count = pos["count"]
    start = view.get("byteOffset", 0) + pos.get("byteOffset", 0)
    if (pos["type"] != "VEC3" or pos["componentType"] != 5126 or "sparse" in pos
            or view.get("byteStride", 12) != 12 or view["buffer"] != 0 or count < 1
            or start < 0 or start + 12 * count > len(data)
            or pos.get("byteOffset", 0) + 12 * count > view["byteLength"]):
        raise ValueError("invalid or unsupported SaveGLB vertex layout")
    x, y, z = [(a + b) / 2 for a, b in zip(pos["min"], pos["max"])]
    base = pos["min"][1]
    height = pos["max"][1] - base
    if height <= 0 or not all(map(math.isfinite, (x, y, z, height))):
        raise ValueError("need a mesh with finite bounds and positive height")

    def append(payload, kind, component, n, **fields):
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(payload)})
        data.extend(payload)
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "type": kind,
                                 "componentType": component, "count": n, **fields})
        return len(doc["accessors"]) - 1

    joints, weights = bytearray(), bytearray()
    for offset in range(start + 4, start + 12 * count, 12):
        y = struct.unpack_from("<f", data, offset)[0]
        w = _weights((y - base) / height)
        weights.extend(w)
        joints.extend((0, 1 if w[1] else 0, 2 if w[2] else 0, 0))
    attrs["JOINTS_0"] = append(joints, "VEC4", 5121, count)
    attrs["WEIGHTS_0"] = append(weights, "VEC4", 5121, count, normalized=True)
    matrices = bytearray()
    for i, name in enumerate(("Base", "Middle", "Top")):
        pivot = base + height * i / 3
        matrices.extend(struct.pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -x, -pivot, -z, 1))
        node = {"name": name, "translation": [x, base, z] if i == 0 else [0, height / 3, 0]}
        if i < 2:
            node["children"] = [i + 2]
        doc["nodes"].append(node)
    doc["nodes"][0]["skin"] = 0
    doc["scenes"][0]["nodes"].append(1)
    doc["skins"] = [{"joints": [1, 2, 3], "skeleton": 1,
                     "inverseBindMatrices": append(matrices, "MAT4", 5126, 3)}]
    doc["buffers"][0]["byteLength"] = len(data)


def spine(source: Path, dest: Path) -> None:
    """Only accepts the harness's generated GLB, never an arbitrary input asset."""
    size = source.stat().st_size
    with source.open("rb") as f:
        magic, version, total, length, kind = struct.unpack("<4sIII4s", f.read(20))
        if (magic, version, total, kind) != (b"glTF", 2, size, b"JSON") or length > size - 28:
            raise ValueError("invalid GLB header")
        doc = json.loads(f.read(length))
        n, kind = struct.unpack("<I4s", f.read(8))
        if kind != b"BIN\0" or n % 4 or f.tell() + n != size:
            raise ValueError("invalid GLB binary chunk")
        data = bytearray(f.read())
    _bind(doc, data)
    header = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
    header += b" " * (-len(header) % 4)
    with dest.open("xb") as f:
        f.write(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(data), len(header), b"JSON"))
        f.write(header)
        f.write(struct.pack("<I4s", len(data), b"BIN\0"))
        f.write(data)
