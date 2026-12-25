"""A shot that looks filmed: Blender Cycles from Python, scanned things from Poly Haven (CC0), a real hand holding the camera, and film developed at the end.

    python filmed.py get kitchen_wood:4k lythwood_room:4k tea_set_01:2k     # any Python; models, textures, hdris by name from polyhaven.com
    <blender python> filmed.py shot.py frames --sheet 8 --scale 40          # 8 moments, small: frames/sheet.jpg
    <blender python> filmed.py shot.py frames [--gpu] [--minutes 9]         # all frames; run it again to go on where it stopped
    <blender python> filmed.py shot.py film.mp4 --develop frames [--audio a.wav]

<blender python> is one with `pip install bpy` (here C:/ai/blender-bpy/.venv/Scripts/python.exe). shot.py imports what it needs from filmed and
says what is there; everything is in metres and seconds. filmed-table.py is a finished one.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import runpy
import subprocess
import sys
import time
import urllib.request
import warnings
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

warnings.filterwarnings("ignore", category=DeprecationWarning)      # use_nodes: on by itself from Blender 5
HERE = Path(__file__).resolve().parent
LIB = Path(os.environ.get("POLYHAVEN_DIR") or (os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else Path.home() / "ai")) + "/polyhaven")
FILM = {"seconds": 6.0, "fps": 30, "size": (1080, 1920), "shutter": 0.5, "samples": 192, "look": {}}
try:
    import bpy
    import numpy as np
    from mathutils import Euler, Matrix, Vector
except ImportError:                                     # `get` needs none of them
    bpy = None


# ---- things to film ---------------------------------------------------------------------------------------------------
def get(name: str, res: str = "2k") -> Path:
    """A model, texture or HDRI by its name on polyhaven.com, downloaded once. Everything there is CC0."""
    folder = LIB / name
    if any(folder.glob("*")):
        return folder

    def load(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cc0-asset-fetch/1.0"}), timeout=120) as r:
            return r.read()
    f = json.loads(load(f"https://api.polyhaven.com/files/{name}"))
    kind = json.loads(load(f"https://api.polyhaven.com/info/{name}"))["type"]       # 0 hdri, 1 texture, 2 model
    if kind == 0:
        todo = {f"{name}.hdr": f["hdri"][res]["hdr"]["url"]}
    elif kind == 1:
        todo = {f"{k}.jpg": f[k][res]["jpg"]["url"] for k in ("Diffuse", "Rough", "nor_gl", "Displacement")}
    else:
        b = f["blend"][res]["blend"]
        todo = {f"{name}.blend": b["url"], **{k: v["url"] for k, v in b["include"].items()}}
    for file, url in todo.items():
        (folder / file).parent.mkdir(parents=True, exist_ok=True)
        (folder / file).write_bytes(load(url))
    return folder


def film(seconds: float, **o) -> None:
    """First call. size, fps, shutter (share of a frame that is exposed), samples, look (see develop)."""
    FILM.update(o, seconds=seconds)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s, r = bpy.context.scene, bpy.context.scene.render
    r.engine, r.fps, s.frame_start, s.frame_end = "CYCLES", FILM["fps"], 0, round(seconds * FILM["fps"]) - 1
    r.resolution_x, r.resolution_y = FILM["size"]
    r.use_motion_blur, r.motion_blur_shutter, r.motion_blur_position = True, FILM["shutter"], "START"
    s.world = bpy.data.worlds.new("w")
    c = s.cycles
    c.rolling_shutter_type, c.rolling_shutter_duration = "TOP", 0.5         # like a phone: the bottom row is read last
    c.use_adaptive_sampling, c.adaptive_threshold, c.max_bounces = True, 0.012, 10
    c.use_denoising, c.denoiser, c.denoising_input_passes = True, "OPENIMAGEDENOISE", "RGB_ALBEDO_NORMAL"
    c.sample_clamp_indirect, c.blur_glossy, c.seed = 8, 0.3, 0
    c.use_animated_seed = True


def room(name: str, turn: float = 0, strength: float = 1, res: str = "4k") -> None:
    """The place around the shot, a photographed HDRI: it lights the scene and is what metal and glass mirror. turn in degrees."""
    w = bpy.context.scene.world
    w.use_nodes = True
    n, link = w.node_tree.nodes, w.node_tree.links.new
    back = n.get("Background") or n.new("ShaderNodeBackground")
    out = n.get("World Output") or n.new("ShaderNodeOutputWorld")
    env, spin, xyz = n.new("ShaderNodeTexEnvironment"), n.new("ShaderNodeMapping"), n.new("ShaderNodeTexCoord")
    env.image = bpy.data.images.load(str(next(get(name, res).glob("*.hdr"))))
    spin.inputs["Rotation"].default_value[2] = math.radians(turn)
    link(xyz.outputs["Generated"], spin.inputs[0])
    link(spin.outputs[0], env.inputs[0])
    link(env.outputs[0], back.inputs[0])
    link(back.outputs[0], out.inputs[0])
    back.inputs[1].default_value = strength


def sun(high: float, turn: float, strength: float = 6, warm: float = 0.5):
    """Sunlight from `high` degrees above the horizon; turn 0 comes from behind the subject (+y), 90 from the right."""
    o = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    o.data.energy, o.data.angle, o.data.color = strength, math.radians(0.53), (1, 1 - 0.28 * warm, 1 - 0.55 * warm)
    o.rotation_euler = (Matrix.Rotation(math.radians(-turn), 3, "Z") @ Matrix.Rotation(math.radians(-(90 - high)), 3, "X")).to_euler()
    bpy.context.scene.collection.objects.link(o)
    return o


def window(light, wide: float = 0.19, high: float = 0.35, leaves: int = 12, seed: int = 14) -> None:
    """Sunlight as it falls into a room: through a window with one bar, past a few leaves that move in the draught. Only its shadow is seen.
    light: what sun() gave back; wide and high: the lit patch around (0, 0, 0), measured across the light."""
    rng, ray = np.random.default_rng(seed), light.rotation_euler.to_matrix() @ Vector((0, 0, 1))
    across = Vector((0, 0, 1)).cross(ray).normalized()
    up = ray.cross(across)
    a, b, c, d, far = -0.4 * wide, 0.6 * wide, -0.13 * high, 0.87 * high, 2.5

    def flat(shapes, x, y, away):
        verts, faces = [], []
        for s in shapes:
            faces.append(tuple(range(len(verts), len(verts) + len(s))))
            verts += [tuple(across * p + up * q) for p, q in s]
        me = bpy.data.meshes.new("shade")
        me.from_pydata(verts, [], faces)
        o = bpy.data.objects.new("shade", me)
        o.location = ray * away + across * x + up * y
        for k in ("camera", "glossy", "diffuse", "transmission"):
            setattr(o, f"visible_{k}", False)
        bpy.context.scene.collection.objects.link(o)
        return o

    def box(x0, y0, x1, y1):
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    flat([box(-far, -far, a, far), box(b, -far, far, far), box(a, -far, b, c), box(a, d, b, far), box(0.35 * wide, c, 0.42 * wide, d)], 0, 0, 1.1)
    for i in range(leaves):
        t, long = rng.uniform(-0.5, 0.5) + (math.pi / 2 if i % 2 else 0.3), rng.uniform(0.10, 0.17)
        shapes = [[(0, -0.0008), (long * math.cos(t), long * math.sin(t)), (0, 0.0008)]]
        for j in range(9):
            q, turn, size, half = (j + 1.5) / 10 * long, t + (0.9 if j % 2 else -0.9), rng.uniform(0.018, 0.034) * (1 - j / 22), rng.uniform(0.004, 0.0065)
            rim = [(size * k, side * half * math.sin(math.pi * k ** 0.8)) for side, ks in ((1, np.linspace(0, 1, 9)), (-1, np.linspace(1, 0, 9)[1:-1])) for k in ks]
            shapes.append([(q * math.cos(t) + x * math.cos(turn) - y * math.sin(turn), q * math.sin(t) + x * math.sin(turn) + y * math.cos(turn)) for x, y in rim])
        o = flat(shapes, rng.uniform(a - 0.03, b - 0.03), rng.uniform(c + 0.03, d - 0.08), rng.uniform(0.55, 0.95))
        o.rotation_mode, p = "AXIS_ANGLE", rng.uniform(0, 6, 3)
        for f in range(0, round(FILM["seconds"] * FILM["fps"]) + 3, 3):
            s = f / FILM["fps"]
            o.rotation_axis_angle = (0.10 * math.sin(s * 1.1 + p[0]) + 0.05 * math.sin(s * 2.7 + p[1]) + 0.015 * math.sin(s * 7 + p[2]), *ray)
            o.keyframe_insert("rotation_axis_angle", frame=f)


def place(name: str, at=(0, 0, 0), turn: float = 0, size: float = 1, res: str = "2k", only=None):
    """A scanned model in its true size, standing at `at`. Returns the empty that carries it. only: words in the names of the parts to take from a set."""
    with bpy.data.libraries.load(str(get(name, res) / f"{name}.blend")) as (src, dst):
        dst.objects = [o for o in src.objects if not only or any(w in o for w in only)]
    hold = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(hold)
    parts = [o for o in dst.objects if o]
    for o in parts:
        bpy.context.scene.collection.objects.link(o)
        if o.parent not in parts:
            o.parent = hold
        if only:                                            # parts picked from a set stand on their own middle, not where the set had them
            o.location = (0, 0, o.location.z)
    hold.location, hold.rotation_euler, hold.scale = at, (0, 0, math.radians(turn)), (size,) * 3
    return hold


def surface(name: str, metres: float, bump: float = 0.002, res: str = "4k", dirt: float = 0.15, shine: float = 0.35, relief: float = 1.0):
    """A scanned material that covers `metres` with one picture. Its shine is broken up by smudges: an even shine is what gives 3D away."""
    folder = get(name, res)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, link = m.node_tree.nodes, m.node_tree.links.new
    p = next(x for x in n if x.type == "BSDF_PRINCIPLED")
    xyz, fit = n.new("ShaderNodeTexCoord"), n.new("ShaderNodeMapping")
    fit.inputs["Scale"].default_value = (1 / metres,) * 3
    link(xyz.outputs["Object"], fit.inputs[0])

    def picture(file, data=True):
        t = n.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(folder / f"{file}.jpg"))
        if data:
            t.image.colorspace_settings.name = "Non-Color"
        link(fit.outputs[0], t.inputs[0])
        return t.outputs[0]
    link(picture("Diffuse", False), p.inputs["Base Color"])
    smudge, mix = n.new("ShaderNodeTexNoise"), n.new("ShaderNodeMath")
    smudge.inputs["Scale"].default_value, smudge.inputs["Detail"].default_value, smudge.inputs["Distortion"].default_value = 28, 6, 1.5
    link(xyz.outputs["Object"], smudge.inputs["Vector"])
    mix.operation = "MULTIPLY_ADD"
    link(smudge.outputs["Fac"], mix.inputs[0])
    mix.inputs[1].default_value = -2 * dirt
    link(picture("Rough"), mix.inputs[2])
    add = n.new("ShaderNodeMath")
    link(mix.outputs[0], add.inputs[0])
    add.inputs[1].default_value = dirt
    link(add.outputs[0], p.inputs["Roughness"])
    nor, high = n.new("ShaderNodeNormalMap"), n.new("ShaderNodeBump")
    link(picture("nor_gl"), nor.inputs["Color"])
    nor.inputs["Strength"].default_value = relief
    link(picture("Displacement"), high.inputs["Height"])
    high.inputs["Distance"].default_value = bump
    link(nor.outputs[0], high.inputs["Normal"])
    link(high.outputs[0], p.inputs["Normal"])
    p.inputs["Specular IOR Level"].default_value = shine    # wood, stone and cloth seen from low down go milky with more
    return m


def dust(where, around: float, count: int = 900, seed: int = 1, keep_off: float = 0.0) -> None:
    """Specks and short fibres on a flat surface, thinner further out. Nothing real is this clean without them."""
    rng = np.random.default_rng(seed)
    speck = bpy.data.materials.new("dust")
    speck.use_nodes = True
    p = next(x for x in speck.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
    p.inputs["Base Color"].default_value, p.inputs["Roughness"].default_value = (0.62, 0.57, 0.5, 1), 1
    verts, faces = [], []
    for i in range(count):
        a, r = rng.uniform(0, 2 * math.pi), around * rng.uniform(0, 1) ** 0.7
        if r < keep_off:
            continue
        c = np.array([where[0] + r * math.cos(a), where[1] + r * math.sin(a), where[2]])
        if i % 9:                                        # a crumb: a crooked little tetrahedron
            s = min(0.0006, 0.00007 * rng.lognormal(0, 0.6))
            k = len(verts)
            verts += [tuple(c + s * rng.normal(size=3) * (1, 1, 0.4) + (0, 0, s * 0.5)) for _ in range(4)]
            faces += [(k, k + 1, k + 2), (k, k + 2, k + 3), (k, k + 3, k + 1), (k + 1, k + 3, k + 2)]
        else:                                            # a fibre: a bent ribbon
            t, bend, w = rng.uniform(0, 6.3), rng.normal(0, 900), 0.00001
            q = c.copy()
            for j in range(9):
                side = np.array([-math.sin(t), math.cos(t), 0]) * w
                verts += [tuple(q - side + (0, 0, 0.00004)), tuple(q + side + (0, 0, 0.00004 + 0.00006 * math.sin(j)))]
                if j:
                    k = len(verts) - 4
                    faces.append((k, k + 1, k + 3, k + 2))
                q += np.array([math.cos(t), math.sin(t), 0]) * 0.00016 * rng.uniform(0.6, 1.6)
                t += bend * 0.00016
    me = bpy.data.meshes.new("dust")
    me.from_pydata(verts, [], faces)
    me.materials.append(speck)
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("dust", me))


# ---- the camera -------------------------------------------------------------------------------------------------------
def camera(path, look, lens: float = 50, fstop: float = 5.6, focus=None, hand: str = "closeup", shake: float = 1.0):
    """path, look, focus: [(second, (x, y, z)), ...] or one point; the camera glides through them, in the hand of a real person.
    focus: the point that is sharp, default the look point; let it arrive late and go a little too far, like a person or an autofocus."""
    s = bpy.context.scene
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    s.collection.objects.link(cam)
    s.camera = cam
    d = cam.data
    d.sensor_fit, d.sensor_height, d.sensor_width, d.lens, d.clip_start = "VERTICAL" if FILM["size"][1] > FILM["size"][0] else "HORIZONTAL", 36, 36, lens, 0.005
    d.dof.use_dof, d.dof.aperture_fstop, d.dof.aperture_blades, d.dof.aperture_rotation, d.dof.aperture_ratio = True, fstop, 9, 0.3, 1.0
    way = lambda v: v if isinstance(v, list) else [(0, v)]
    data = json.loads((HERE / "handheld.json").read_text())
    moves, fps = data[hand], FILM["fps"]
    for f in range(-1, round(FILM["seconds"] * fps) + 2):
        t = max(0, f / fps)
        at, to = Vector(smooth(way(path), t)), Vector(smooth(way(look), t))
        m = {k: shake * float(np.interp(t * data["fps"] + 12, range(len(v)), v)) for k, v in moves.items()}
        far = (to - at).length
        turn = (to - at).to_track_quat("-Z", "Y") @ Euler((m["rx"], m["ry"], m["rz"])).to_quaternion()
        cam.location = at + turn @ Vector((m["x"], m["y"], m["z"])) * min(1, far * 1.5)      # a hand close to its subject moves less
        cam.rotation_mode, cam.rotation_quaternion = "QUATERNION", turn
        d.dof.focus_distance = max(0.01, (Vector(smooth(way(focus or look), t)) - cam.location).dot(turn @ Vector((0, 0, -1))))
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_quaternion", frame=f)
        d.dof.keyframe_insert("focus_distance", frame=f)
    return cam


def track(points: dict, out: str = "points.js") -> None:
    """Where things are on the picture in every frame, for words and lines a page draws over the film: {"name": (x, y, z) or t -> (x, y, z)}.
    The page reads window.POINTS.name[Math.floor(t * fps)] = [x, y] in pixels."""
    from bpy_extras.object_utils import world_to_camera_view
    s, (w, h), found = bpy.context.scene, FILM["size"], {k: [] for k in points}
    for f in range(round(FILM["seconds"] * FILM["fps"])):
        s.frame_set(f)
        for k, p in points.items():
            v = world_to_camera_view(s, s.camera, Vector(p(f / FILM["fps"]) if callable(p) else p))
            found[k].append([round(v.x * w, 1), round((1 - v.y) * h, 1)])
    Path(out).write_text("window.POINTS=" + json.dumps(found, separators=(",", ":")) + ";\n")


def smooth(stops, t: float):
    """A soft path through [(second, value or point), ...]."""
    if t <= stops[0][0]:
        return stops[0][1]
    for (a, p), (b, q) in zip(stops, stops[1:]):
        if t < b:
            k = (t - a) / (b - a)
            k = k * k * (3 - 2 * k)
            return tuple(x + (y - x) * k for x, y in zip(p, q)) if isinstance(p, (tuple, list)) else p + (q - p) * k
    return stops[-1][1]


def follow(o, times, places, quats) -> None:
    """An object that goes where a simulation says, many times a frame, so that its blur is the blur of the real path."""
    o.rotation_mode, o.cycles.use_motion_blur, o.cycles.motion_steps = "QUATERNION", True, 5
    fps, act = FILM["fps"], bpy.data.actions.new(o.name)
    o.animation_data_create().action = act
    slot = act.slots.new("OBJECT", o.name)
    o.animation_data.action_slot = slot
    bag = act.layers.new("l").strips.new(type="KEYFRAME").channelbag(slot, ensure=True)
    q = np.array(quats)
    for i in range(1, len(q)):
        if q[i] @ q[i - 1] < 0:
            q[i] = -q[i]
    for path, vals in (("location", np.array(places)), ("rotation_quaternion", q)):
        for i in range(vals.shape[1]):
            c = bag.fcurves.new(path, index=i)
            c.keyframe_points.add(len(times))
            c.keyframe_points.foreach_set("co", np.column_stack([np.array(times) * fps, vals[:, i]]).ravel())
            c.keyframe_points.foreach_set("interpolation", [1] * len(times))
            c.update()


# ---- render, develop ---------------------------------------------------------------------------------------------------
def render(out: Path, a) -> int:
    s, r = bpy.context.scene, bpy.context.scene.render
    r.resolution_percentage, s.cycles.samples = a.scale, a.samples or FILM["samples"]
    r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = "OPEN_EXR", "RGB", "16"
    r.image_settings.exr_codec, r.use_persistent_data = "DWAA", True
    r.threads_mode, r.threads = "FIXED", a.threads
    if a.gpu:
        p = bpy.context.preferences.addons["cycles"].preferences
        p.compute_device_type = "OPTIX"
        p.get_devices()
        for d in p.devices:
            d.use = d.type == "OPTIX"
        s.cycles.device, s.cycles.denoising_use_gpu = "GPU", True
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    last, began, took = s.frame_end, time.time(), 0.0
    frames = [round((i + 0.5) * last / a.sheet) for i in range(a.sheet)] if a.sheet else a.frames or range(last + 1)
    for f in frames:
        if (out / f"{f:04d}.exr").exists() and not a.sheet and not a.frames:
            continue
        if time.time() - began + took * 1.3 > a.minutes * 60:
            print(f"stopped after {a.minutes:g} minutes at frame {f} of {last + 1}: run it again to go on")
            return 3
        t = time.time()
        s.frame_set(f)
        r.filepath = str(out / "now.exr")
        bpy.ops.render.render(write_still=True)
        os.replace(out / "now.exr", out / f"{f:04d}.exr")
        took = time.time() - t
        print(f"frame {f}: {took:.1f} s", flush=True)
    if a.sheet or a.frames:
        from_exr = [develop(load_exr(out / f"{f:04d}.exr"), f) for f in frames]
        sheet(from_exr, out / "sheet.jpg")
    return 0


def load_exr(path: Path):
    im = bpy.data.images.load(str(path), check_existing=False)
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return px.reshape(h, w, 4)[::-1, :, :3].copy()


def develop(x, frame: int):
    """Light to picture the way a camera does it: glow, falloff, colour fringes, the curve, grain that is strongest in the mid tones, sharpening.
    look: exposure (stops), warm (-1 to 1), contrast, glow, grain, colour, each 1 for normal except exposure and warm 0."""
    k = {"exposure": 0.0, "warm": 0.0, "contrast": 1.0, "glow": 1.0, "grain": 1.0, "colour": 1.0, **FILM["look"]}
    h, w, _ = x.shape
    x = np.clip(x, 0, 400) * 2 ** k["exposure"] * np.array([1 + 0.12 * k["warm"], 1, 1 - 0.16 * k["warm"]], np.float32)
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None]
    bell = lambda r: np.exp(-2 * (math.pi * r) ** 2 * (fx * fx + fy * fy)).astype(np.float32)
    soft = lambda a, r: np.fft.irfft2(np.fft.rfft2(a.astype(np.float32)) * (r if isinstance(r, np.ndarray) else bell(r)), a.shape)
    b = max(w, h) / 1920
    near, middle = bell(5 * b), bell(28 * b)
    for c in range(3):                                      # light spreads in the glass, red the furthest
        spread = 0.03 * near + 0.017 * middle + (0.012, 0.007, 0.006)[c] * bell((130, 100, 90)[c] * b)
        x[..., c] = x[..., c] * (1 - 0.055 * k["glow"]) + k["glow"] * soft(np.minimum(x[..., c], 30), spread)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx, dy = (xx - w / 2) / max(w, h) * 2, (yy - h / 2) / max(w, h) * 2
    x *= (1 / (1 + 0.32 * (dx * dx + dy * dy)) ** 2)[..., None]
    for c, m in ((0, 1.0006), (2, 0.9994)):                 # red and blue are not quite the same size
        x[..., c] = x[np.clip((yy - h / 2) / m + h / 2 + 0.5, 0, h - 1).astype(int), np.clip((xx - w / 2) / m + w / 2 + 0.5, 0, w - 1).astype(int), c]
    rng = np.random.default_rng(frame)                      # photons and the sensor, a little smeared by the camera's own noise filter
    noise = np.stack([soft(rng.standard_normal((h, w), np.float32), 0.55 * b) for _ in range(3)], -1)
    noise = 0.55 * noise + 0.75 * noise.mean(-1, keepdims=True)
    x = np.maximum(0, x + noise * k["grain"] * 0.030 * np.sqrt(np.maximum(x, 0) * 0.18 + 0.0006))
    grey = x @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    x = grey[..., None] + (x - grey[..., None]) * 1.12 * k["colour"]
    m = np.array([[0.88, 0.09, 0.03], [0.06, 0.89, 0.05], [0.04, 0.09, 0.87]], np.float32)      # very bright colours go towards white
    x = np.maximum(x @ m.T, 1e-6)
    t = np.clip((np.log2(x / 0.18) + 8.0) / 12.2, 0, 1)      # stops around middle grey, then a film curve
    g, mid = 2.9 * k["contrast"], 8.0 / 12.2
    curve = lambda v: 1 / (1 + np.exp(-g * 2.05 * (v - mid) - 0.38))
    lo, hi = curve(0.0), curve(1.0)
    y = np.clip((curve(t) - lo) / (hi - lo), 0, 1)
    y += 0.35 * (y - np.stack([soft(y[..., c], 1.1 * b) for c in range(3)], -1))
    return np.clip(y * 255 + rng.uniform(size=y.shape), 0, 255).astype(np.uint8)


def sheet(pictures, out: Path) -> None:
    n = min(6, len(pictures))
    rows = [np.hstack([*pictures[i:i + n], *[np.zeros_like(pictures[0])] * (n - len(pictures[i:i + n]))]) for i in range(0, len(pictures), n)]
    save(np.vstack(rows), out)


def save(px, out: Path) -> None:
    h, w, _ = px.shape
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-i", "-", "-q:v", "2", str(out)], input=px.tobytes(), check=True)


def ffmpeg() -> str:
    sys.path.insert(0, str(HERE))
    from render import ffmpeg as find
    return find()


def movie(frames: Path, out: Path, audio: str | None, threads: int) -> int:
    files, work, pipe = sorted(frames.resolve().glob("[0-9]*.exr")), deque(), None
    if not files:
        sys.exit(f"no frames in {frames}")
    with ThreadPoolExecutor(threads) as pool:
        for i in range(len(files) + threads):               # Blender reads the pictures one by one, several are developed at a time
            if i < len(files):
                work.append(pool.submit(develop, load_exr(files[i]), int(files[i].stem)))
            if i < threads or not work:
                continue
            px = work.popleft().result()
            if not pipe:
                h, w, _ = px.shape
                pipe = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FILM["fps"]), "-i", "-", *(["-i", audio, "-c:a", "aac", "-b:a", "192k", "-shortest"] if audio else []),
                                         "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2,scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-crf", "17", "-preset", "slow", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
            pipe.stdin.write(px.tobytes())
    pipe.stdin.close()
    print(f"{out}: {len(files)} frames")
    return pipe.wait()


def main() -> int:
    if sys.argv[1:2] == ["get"]:
        for x in sys.argv[2:]:
            name, _, res = x.partition(":")
            print(get(name, res or "2k"))
        return 0
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("shot", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--sheet", type=int, default=0)
    a.add_argument("--frames", type=int, nargs="*", help="only these")
    a.add_argument("--scale", type=int, default=100)
    a.add_argument("--samples", type=int)
    a.add_argument("--gpu", action="store_true")
    a.add_argument("--threads", type=int, default=min(6, os.cpu_count() or 2))
    a.add_argument("--minutes", type=float, default=1e9)
    a.add_argument("--develop", type=Path, metavar="FRAMES")
    a.add_argument("--audio")
    a = a.parse_args()
    if bpy is None:
        sys.exit("this needs a Python with Blender in it: pip install bpy")
    sys.modules["filmed"] = sys.modules[__name__]
    sys.path[:0] = [str(HERE), str(a.shot.resolve().parent)]
    runpy.run_path(str(a.shot.resolve()), run_name="shot")
    return movie(a.develop, a.out, a.audio, a.threads) if a.develop else render(a.out, a)


if __name__ == "__main__":
    sys.exit(main())
