"""The run log other tools read: complete after every step, and every result belongs to a call in its own step."""
import json

from harness.atif import Recorder


def test_a_run_that_is_cut_off_leaves_a_complete_log(tmp_path):
    p = tmp_path / "logs" / "trajectory.json"
    r = Recorder(str(p), "s1", "muse", "You are an agent.", "Fix it", "medium")
    assert [s["source"] for s in json.loads(p.read_text())["steps"]] == ["system", "user"]
    call = {"id": "c1", "name": "bash", "arguments": {"command": "ls"}}
    r.event("thinking", {"step": 1})
    r.event("assistant", {"text": "", "thinking": "look first", "calls": [call, {**call, "id": "c2", "arguments": "{broken"}],
                          "usage": {"input_tokens": 100, "output_tokens": 7}})
    r.event("tool", {"call": call, "content": "a.py", "is_error": False, "decision": "do"})
    d = json.loads(p.read_text(encoding="utf-8"))                       # killed here
    step = d["steps"][2]
    assert [s["step_id"] for s in d["steps"]] == [1, 2, 3] and step["reasoning_content"] == "look first"
    assert step["tool_calls"][0] == {"tool_call_id": "c1", "function_name": "bash", "arguments": {"command": "ls"}}
    assert isinstance(step["tool_calls"][1]["arguments"], dict)
    assert step["observation"]["results"] == [{"source_call_id": "c1", "content": "a.py"}]
    assert d["final_metrics"] == {"total_steps": 3, "total_prompt_tokens": 100, "total_completion_tokens": 7}
    r.event("error", {"error": "timed out"})
    assert "timed out" in json.loads(p.read_text())["notes"]
