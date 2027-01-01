"""The harness stays light: what it adds to every request and to its own start has a budget. A local model pays for
each token on every step, so raise a number here only for something that is worth it on every step."""
import subprocess
import sys

from harness.app import Project
from harness.loop import spec_tokens
from harness.room import TOOLS as ROOM
from harness.sessions import estimate_tokens
from harness.tools import EXTRA_SPECS, SHELVES, SPECS

HEAVY = ("torch", "onnxruntime", "numpy", "playwright", "transformers", "soundfile")


def test_tool_descriptions_fit_their_budget():
    core = [s for s in SPECS + EXTRA_SPECS if s["name"] not in (*SHELVES["studio"][0], *ROOM)]         # the studio is fetched when needed
    assert spec_tokens(core) < 3200                    # 3600 when two of the studio's tools were counted in
    assert spec_tokens([s for s in EXTRA_SPECS if s["name"] in ROOM]) < 250      # only sealed agents in a room carry them
    assert spec_tokens([s for s in SPECS + EXTRA_SPECS if s["name"] not in ROOM]) < 6400     # the whole catalogue; no session loads all of it (6200 before take_role and the studio queue)


def test_the_system_prompt_of_a_fresh_home_fits_its_budget(tmp_path):
    p = Project.at(str(tmp_path / "home"))
    prompt = p.system_prompt(p.skills())
    assert estimate_tokens([{"role": "system", "content": prompt}]) < 1200


def test_only_agents_that_can_open_a_skill_are_shown_the_list(tmp_path):
    from types import SimpleNamespace
    p = Project.at(str(tmp_path / "home"))
    agent = lambda tools: SimpleNamespace(tools=tools, isolated=False, name="x", text="", memory=[], body="")      # noqa: E731
    shown = {t: "# Skills" in _prompt(p, agent(tools)) for t, tools in (("all", None), ("skills", ["load_skill"]), ("reader", ["read_file"]))}
    assert shown == {"all": True, "skills": True, "reader": False}


def _prompt(p, agent):
    from unittest import mock
    with mock.patch("harness.app.role_block", return_value=""):
        return p.system_prompt(p.skills(), "agent", agent)


def test_the_chat_starts_without_heavy_libraries():
    code = f"import sys, harness.cli, harness.repl; print([m for m in {HEAVY} if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_a_session_carries_the_everyday_tools_and_fetches_the_rest(tmp_path):
    from delegation import Gate
    from harness.models.types import ToolCall
    from harness.tools import Dispatcher
    rules = tmp_path / "DELEGATION.md"
    rules.write_text("")                                             # looking on the shelf needs no rule and no tap
    make = lambda **kw: Dispatcher(str(tmp_path / "ws"), Gate(rules_path=str(rules), workspace=str(tmp_path / "ws")),  # noqa: E731
                                   media={}, ads={}, browser=True, **kw)
    d = make()
    names = lambda d: {s["name"] for s in d.specs()}                                                                   # noqa: E731
    assert "find_tools" in names(d) and not {"make_ad", "generate_image", "browse"} & names(d)
    everything = spec_tokens(SPECS + EXTRA_SPECS)
    assert spec_tokens(d.specs()) < 0.6 * everything
    got = d.execute(ToolCall("find_tools", {"from": "studio", "need": "make a picture of a cat"})).content
    assert "generate_image" in got.splitlines()[0] and "generate_image" in names(d)
    assert "generate_music" not in got.splitlines()[0] and "generate_music" in got.splitlines()[1]
    assert d.execute(ToolCall("generate_image", {"prompt": "a cat"})).decision == "ask-denied"     # using one still does
    d.execute(ToolCall("find_tools", {"from": "browser", "need": "zzz"}))
    assert {"browse", "browser_act"} <= names(d)                      # nothing matched: the whole shelf, not a dead end
    assert "make_ad" in names(make(allowed_tools=("make_ad",))) and "find_tools" not in names(make(allowed_tools=("make_ad",)))


def test_a_skills_scripts_come_to_an_agent_that_cannot_run_them_where_they_are(tmp_path):
    import shutil

    from delegation import Gate
    from harness.models.types import ToolCall
    from harness.skills import BUILTIN, discover
    from harness.tools import Dispatcher
    rules, ws = tmp_path / "DELEGATION.md", tmp_path / "ws"
    ws.mkdir()
    rules.write_text("## Do\n- load_skill: *\n")

    def load(sandbox, trusted=True, where=BUILTIN):
        d = Dispatcher(str(ws), Gate(rules_path=str(rules), workspace=str(ws)), skills=discover([(where, trusted)]),
                       sandbox=sandbox)
        return d.execute(ToolCall("load_skill", {"name": "code-video"})).content
    script = ws / ".skills" / "code-video" / "scripts" / "render.py"
    own = tmp_path / "skills" / "code-video"                     # not the harness's folder, which no command may name
    shutil.copytree(f"{BUILTIN}/code-video", own, ignore=shutil.ignore_patterns("__pycache__"))
    assert ".skills/" not in load(None, where=str(own.parent)) and ".skills/" not in load({"user": "a"}, trusted=False) and not script.exists()
    for how in ({"sandbox": {"user": "a"}, "where": str(own.parent)}, {"sandbox": None}):
        assert ".skills/code-video/scripts" in load(**how) and script.exists()
        shutil.rmtree(ws / ".skills")
