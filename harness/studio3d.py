"""Photo -> textured 3D model (GLB), fully local: TRELLIS.2 (Microsoft, MIT) with Pixal3D conditioning, MoGe
geometry and BiRefNet cut-out, run through ComfyUI's own built-in nodes and its official template
(3d_pixal3d_trellis2_image_to_model). No custom nodes, nothing compiled.

Models (Comfy-Org repackages on Hugging Face, about 9 GB): diffusion_models/trellis_2_int8_convrot,
vae/trellis_2_{shape,texture}_vae_bf16, clip_vision/dino_v3_L_naf_fp32, geometry_estimation/moge_2_vitl_normal_fp16,
background_removal/birefnet.
"""
from __future__ import annotations

import glob
import json
import os
import random
from pathlib import Path

TEMPLATE = "3d_pixal3d_trellis2_image_to_model.json"
SKIP = {"Note", "MarkdownNote", "Reroute", "PrimitiveNode"}
VIEWERS = {"Preview3DAdvanced", "Save3DAdvanced"}     # browser 3D viewers: saved with SaveGLB instead
CONTROL = {"fixed", "randomize", "increment", "decrement"}


def template_path(comfy_dir: str) -> str:
    hits = glob.glob(os.path.join(comfy_dir, "python_embeded", "Lib", "site-packages",
                                  "comfyui_workflow_templates_json", "templates", TEMPLATE))
    hits += glob.glob(os.path.join(comfy_dir, "**", "comfyui_workflow_templates_json", "templates", TEMPLATE),
                      recursive=True)
    if not hits:
        raise RuntimeError(f"ComfyUI's template {TEMPLATE} is missing: update ComfyUI (pip install -U "
                           "comfyui-workflow-templates)")
    return hits[0]


def _is_widget(d) -> bool:
    """A value set on the node (combo, number, text, toggle, colour...), not a wire from another node."""
    if not d:
        return False
    kind, opts = d[0], (d[1] if len(d) > 1 and isinstance(d[1], dict) else {})
    return (isinstance(kind, list) or kind in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO")
            or "options" in opts or "default" in opts)


def _widget_inputs(spec: dict, vals: list, inputs: dict) -> None:
    """Map a node's widget values onto its inputs in the node's input order; linked inputs win."""
    order = spec.get("input_order", {})
    defs = {**spec["input"].get("required", {}), **spec["input"].get("optional", {})}
    for name in order.get("required", []) + order.get("optional", []):
        d = defs.get(name)
        if d and d[0] == "COMFY_DYNAMICCOMBO_V3":         # a choice that brings its own settings with it
            if vals:
                _dynamic_combo(name, d, vals, inputs)
            continue
        if not _is_widget(d) or not vals:
            continue
        v = vals.pop(0)
        if name not in inputs:
            inputs[name] = v
        if vals and isinstance(vals[0], str) and vals[0] in CONTROL and (
                (len(d) > 1 and isinstance(d[1], dict) and d[1].get("control_after_generate"))
                or name in ("seed", "noise_seed")):
            vals.pop(0)


def _dynamic_combo(name: str, d: list, vals: list, inputs: dict) -> None:
    key = vals.pop(0)
    inputs.setdefault(name, key)
    opt = next((o for o in d[1].get("options", []) if o.get("key") == key), {})
    subs = {**opt.get("inputs", {}).get("required", {}), **opt.get("inputs", {}).get("optional", {})}
    for sub, sd in subs.items():
        if _is_widget(sd) and vals:
            inputs.setdefault(f"{name}.{sub}", vals.pop(0))


def to_api(ui: dict, info: dict) -> dict:
    """A ComfyUI UI workflow (nodes + links) as an API prompt, mapping widget values by each node's input order."""
    links = {lk[0]: (str(lk[1]), lk[2]) for lk in ui["links"]}
    out = {}
    for n in ui["nodes"]:
        if n["type"] in SKIP or n.get("mode", 0) in (2, 4):
            continue
        if n["type"] in VIEWERS:
            src = next((i["link"] for i in n.get("inputs", []) if i["name"] == "model_3d" and i.get("link")), None)
            if src is not None:
                out[str(n["id"])] = {"class_type": "SaveGLB", "inputs": {"mesh": list(links[src]),
                                                                          "filename_prefix": f"3d/vaultone-{n['id']}"}}
            continue
        spec = info.get(n["type"])
        if spec is None:
            raise RuntimeError(f"ComfyUI has no node {n['type']}: update ComfyUI")
        inputs = {i["name"]: list(links[i["link"]]) for i in n.get("inputs", []) if i.get("link") is not None}
        _widget_inputs(spec, list(n.get("widgets_values") or []), inputs)
        out[str(n["id"])] = {"class_type": n["type"], "inputs": inputs}
    return out


def graph(comfy, image_name: str, seed: int | None = None) -> dict:
    from .media import DEFAULT_DIR
    ui = json.loads(Path(template_path(comfy.cfg.get("comfy_dir", DEFAULT_DIR))).read_text(encoding="utf-8"))
    info = comfy.http.get(comfy.url + "/object_info", timeout=120).json()
    g = to_api(ui, info)
    seed = random.randrange(2**31) if seed is None else seed
    for node in g.values():
        if node["class_type"] == "LoadImage":
            node["inputs"]["image"] = image_name
        if node["class_type"] == "KSampler":
            node["inputs"]["seed"] = seed + int(node["inputs"].get("seed", 0))
    return g


