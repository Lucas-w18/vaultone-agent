"""A hands-free turn cannot grant permission, even in an auto-approving session."""
import contextlib
import time

from harness.gateway import core
from harness.models.types import ToolCall
from tests.test_gateway import ev, make_gw, project  # noqa: F401


def test_voice_always_asks(project, monkeypatch):  # noqa: F811
    gw, _ = make_gw(project, [], timeout=.01)
    live = gw.create("build_model", "agent")
    live.auto = True
    live.seen = time.monotonic()
    monkeypatch.setattr(core, "model_turn", lambda *args, **kwargs: contextlib.nullcontext())

    def turn(session, text, images):
        gw._approve(session, ToolCall("write_file", {"path": "test.txt", "content": "hi"}), "write")

    monkeypatch.setattr(gw, "_run_turn", turn)
    gw.send(live, "/auto off", voice=True, wait=True)
    assert ev(live, "ask")[0]["tool"] == "write_file"
    assert ev(live, "ask_resolved")[0]["how"] == "expired"
    assert live.auto and not live.voice
