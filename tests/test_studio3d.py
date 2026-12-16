"""ComfyUI UI workflows become API prompts: wires, widget values, seed controls, dynamic choices, browser viewers saved as files."""
from harness.studio3d import to_api

INFO = {
    "Load": {"input": {"required": {"image": [["a.png", "b.png"], {}]}}, "input_order": {"required": ["image"]}},
    "Sample": {"input": {"required": {"src": ["IMAGE", {}], "seed": ["INT", {"control_after_generate": True}],
                                      "steps": ["INT", {"default": 4}], "colour": ["COLOR", {"default": "#000"}],
                                      "mode": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                                          {"key": "a", "inputs": {"required": {"k": ["INT", {"default": 1}]}}},
                                          {"key": "b", "inputs": {"required": {"q": ["BOOLEAN", {"default": 0}]}}}]}],
                                      "last": ["FLOAT", {"default": 1.0}]}},
               "input_order": {"required": ["src", "seed", "steps", "colour", "mode", "last"]}},
}
UI = {"links": [[7, 1, 0, 2, 0, "IMAGE"], [8, 2, 0, 4, 0, "FILE_3D_GLB"]],
      "nodes": [{"id": 1, "type": "Load", "widgets_values": ["b.png", "image"]},
                {"id": 2, "type": "Sample", "inputs": [{"name": "src", "link": 7}],
                 "widgets_values": [42, "fixed", 12, "#fff", "b", True, 0.5]},
                {"id": 3, "type": "MarkdownNote", "widgets_values": ["hi"]},
                {"id": 4, "type": "Preview3DAdvanced", "inputs": [{"name": "model_3d", "link": 8}],
                 "widgets_values": ["", 1024, 1024]}]}


def test_ui_workflow_becomes_an_api_prompt():
    g = to_api(UI, INFO)
    assert set(g) == {"1", "2", "4"}
    assert g["4"] == {"class_type": "SaveGLB", "inputs": {"mesh": ["2", 0], "filename_prefix": "3d/vaultone-4"}}
    assert g["1"]["inputs"] == {"image": "b.png"}
    assert g["2"]["inputs"] == {"src": ["1", 0], "seed": 42, "steps": 12, "colour": "#fff", "mode": "b",
                                "mode.q": True, "last": 0.5}
