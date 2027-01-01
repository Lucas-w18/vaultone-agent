"""Live: an unattended run is visible step by step while it happens."""
import json
from pathlib import Path

from harness import live
from tests.test_dashboard import INCOME, _agent
from tests.test_gateway import project, server  # noqa: F401  (fixtures)


def test_recorder_keeps_steps_compact_and_skips_tokens(tmp_path):
    rec = live.Recorder(str(tmp_path), "@income")
    rec("delta", {"text": "tok"})
    rec("assistant", {"text": "Looking for pet products", "thinking": "x" * 5000,
                      "calls": [{"id": "1", "name": "browse", "arguments": {"url": "https://amazon.com"}}]})
    rec("tool", {"call": {"name": "browse"}, "decision": "do", "content": "y" * 5000, "is_error": False})
    rec.end("done", "made an ad")
    ev = live.read(str(tmp_path), "@income")
    assert [e["kind"] for e in ev] == ["start", "assistant", "tool", "end"]
    assert ev[1]["calls"][0]["name"] == "browse" and len(ev[1]["thinking"]) < 700 and len(ev[2]["content"]) < 800
    assert live.now(ev[:2], None) == "Reading a web page"
    assert live.Recorder(str(tmp_path), "@income") and len(live.read(str(tmp_path), "@income")) == 1   # a new run starts clean


def test_a_named_job_does_not_replace_the_agents_live_view(tmp_path):
    home = str(tmp_path)
    live.Recorder(home, "@writer").end("done", "agent")
    live.Recorder(home, "writer").end("done", "other")
    assert live.read(home, "@writer")[-1]["text"] == "agent"


def test_live_view_keeps_complete_steps_before_a_torn_character(tmp_path):
    home = str(tmp_path)
    live.Recorder(home, "@writer")("thinking", {})
    with open(live.path(home, "@writer"), "ab") as f:
        f.write(b'{"kind":"assistant","text":"\xe2')
    assert live.read(home, "@writer")[-1]["kind"] == "thinking"


def test_unfinished_progress_does_not_break_studio(tmp_path):
    work = tmp_path / "media" / "ad-work" / "job"
    work.mkdir(parents=True)
    (work / "progress.json").write_text("{}")
    assert live.latest_stage(str(tmp_path)) is None


def test_stage_of_the_newest_ad_and_what_the_card_says(tmp_path):
    w = tmp_path / "media" / "ad-work" / "20261211-ad"
    w.mkdir(parents=True)
    live.stage(str(w), "Animating shot 2 of 5")
    st = live.latest_stage(str(tmp_path))
    assert st["stage"] == "Animating shot 2 of 5" and st["ad"] == "20261211-ad"
    ev = [{"kind": "assistant", "calls": [{"name": "make_ad", "args": "{}"}]}]
    assert live.now(ev, st) == "Making a video: Animating shot 2 of 5"


def test_live_endpoint(server, tmp_path):
    gw = server.gw
    model = next(iter(gw.registry.models))
    _agent(Path(gw.project.home), "income", INCOME.format(ws=str(tmp_path).replace("\\", "/")).replace("model: m", f"model: {model}"))
    live.Recorder(gw.project.home, "@income")("assistant", {"text": "hi", "calls": []})
    d = json.loads(server.authed("GET", "/api/agents/income/live").body)
    assert d["running"] is False and d["events"][-1]["text"] == "hi"
    assert server.authed("GET", "/api/agents/nobody/live").status == 404
