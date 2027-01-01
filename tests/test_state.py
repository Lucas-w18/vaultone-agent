import shutil
from pathlib import Path

import pytest

from harness import state
from harness.app import Project
from harness.models.types import Response, ToolCall
from harness.sessions import Session
from tests.test_loop import FakeClient

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULTONE_HOME", str(tmp_path / "home"))
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    return Project.at(str(tmp_path), models_path=str(REPO / "models.yaml"))


def test_render_parse_roundtrip(tmp_path):
    p = tmp_path / "state.md"
    state.update_section(str(p), "goals", "- ship v2")
    state.update_section(str(p), "tasks", "- port verifier\n- golden set")
    s = state.read(str(p))
    assert s["goals"] == "- ship v2" and "golden set" in s["tasks"] and s["blockers"] == state.EMPTY
    with pytest.raises(ValueError):
        state.update_section(str(p), "history", "x")


def test_snapshot_overwrites_header_keeps_sections(tmp_path):
    p = tmp_path / "state.md"
    state.update_section(str(p), "blockers", "- need an API key")
    state.write_snapshot(str(p), model="build_model", session="s1", stop="done")
    state.write_snapshot(str(p), model="test_model", session="s2", stop="blocked", reason="gate said never")
    text = p.read_text(encoding="utf-8")
    assert text.count("## Blockers") == 1 and "need an API key" in text      # overwritten, not appended
    assert "active model: test_model" in text and "session: s2" in text and "build_model" not in text
    assert "blocked — gate said never" in text


def test_session_start_reads_state_into_prompt(project):
    state.update_section(project.state_path, "goals", "- GOAL-XYZ")
    assert "GOAL-XYZ" in project.system_prompt(project.skills())


def test_session_end_writes_state(project):
    s = Session.create(project.sessions_dir, "build_model", "SYS")
    d = project.dispatcher(project.skills(), approve=lambda c, r: False)
    res = s.run_turn(FakeClient([Response(text="hi")]), d, "hello")
    s.close(project.state_path, res)
    text = Path(project.state_path).read_text(encoding="utf-8")
    assert "active model: build_model" in text and f"session: {s.id}" in text and "stop: done" in text


def test_model_state_writes_go_through_ask(project):
    answers = [False, True]
    d = project.dispatcher(project.skills(), approve=lambda c, r: answers.pop(0))
    call = ToolCall("state_update", {"section": "tasks", "content": "- write tests"})
    assert d.execute(call).decision == "ask-denied" and not Path(project.state_path).exists()
    assert d.execute(call).decision == "ask-approved"
    assert "write tests" in Path(project.state_path).read_text(encoding="utf-8")
    # direct file writes to state.md are never allowed
    for path in ("../state.md", str(Path(project.state_path))):
        assert d.execute(ToolCall("write_file", {"path": path, "content": "x"})).decision == "never"
    assert d.execute(ToolCall("bash", {"command": "echo x > ../state.md"})).decision == "never"


def test_task_subheading_survives_close(tmp_path):
    path = str(tmp_path / "state.md")
    tasks = "Call Lee\n## Friday\nSend invoice"
    state.update_section(path, "tasks", tasks)
    Session.create(str(tmp_path / "sessions"), "fake", "").close(path)
    assert state.read(path)["tasks"] == tasks


def test_many_writers_and_readers_of_one_file(tmp_path):
    """Two taps on one switch wrote the same temporary file at once (12-31)."""
    from concurrent.futures import ThreadPoolExecutor

    from harness.instructions import read_text
    from harness.state import _atomic_write
    path = tmp_path / "f.json"
    _atomic_write(str(path), "0" * 5000)

    def one(n):
        if n % 2:
            _atomic_write(str(path), str(n % 10) * 5000)
            return True
        text = read_text(str(path))
        return len(set(text)) == 1 and len(text) == 5000
    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(one, range(300)))
    assert [p.name for p in tmp_path.iterdir()] == ["f.json"]


def test_two_writers_after_a_torn_row(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    path = tmp_path / "rows.jsonl"
    path.write_bytes(b'{"n":0}\n{"text":"\xf0')
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda n: state.append_row(path, {"n": n}), range(1, 501)))
    assert sorted(r["n"] for r in state.read_rows(path)) == list(range(501))


@pytest.mark.skipif(state.os.name != "nt", reason="Windows sharing violation")
@pytest.mark.parametrize("writing", [True, False])
def test_brief_exclusive_lock_on_rows(tmp_path, writing):
    import _winapi
    import threading
    path = tmp_path / "rows.jsonl"
    state.append_row(path, {"n": 1})
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    release = threading.Timer(0.1, _winapi.CloseHandle, args=(handle,))
    release.start()
    try:
        if writing:
            state.append_row(path, {"n": 2})
        assert state.read_rows(path) == ([{"n": 1}, {"n": 2}] if writing else [{"n": 1}])
    finally:
        release.join()
