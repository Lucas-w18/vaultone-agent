import os
import shutil
from pathlib import Path

import pytest

from delegation import Gate
from harness.instructions import load_identity, load_instructions
from harness.models.types import ToolCall
from harness.skills import discover, parse_allowed_tools, search_dirs
from harness.tools import Dispatcher

FIX = Path(__file__).resolve().parent / "fixtures"
REPO = FIX.parents[1]
EXTERNAL = FIX / "external"


def test_instruction_limit_bounds_the_read(tmp_path, monkeypatch):
    from unittest.mock import mock_open

    from harness import instructions

    path = tmp_path / "GEMINI.md"
    path.touch()
    source = mock_open(read_data="x" * (instructions.MAX_FILE_CHARS + 1))
    monkeypatch.setattr(instructions, "open", source, raising=False)
    load_instructions(str(tmp_path))
    source().read.assert_called_once_with(instructions.MAX_FILE_CHARS)


# ── instructions ─────────────────────────────────────────────────────────────
def test_nested_agents_md_closest_last(tmp_path):
    root = FIX / "instructions" / "nested"
    home = tmp_path / "home"
    home.mkdir()
    (home / "AGENTS.md").write_text("GLOBAL rules")
    out = load_instructions(str(root / "app" / "sub" / "deeper"), repo_root=str(root), home=str(home))
    t = out.text
    assert t.index("GLOBAL rules") < t.index("root rules") < t.index("app rules") < t.index("sub has only a CLAUDE.md")
    assert "later" in t and "user's own request overrides" in t


def test_codex_override_wins_over_agents_md_in_its_folder(tmp_path):
    (tmp_path / "AGENTS.md").write_text("team rules")
    (tmp_path / "AGENTS.override.md").write_text("my local override")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "AGENTS.md").write_text("sub rules")
    t = load_instructions(str(tmp_path / "sub"), repo_root=str(tmp_path), home=str(tmp_path / "nohome")).text
    assert "team rules" not in t and t.index("my local override") < t.index("sub rules")

def test_cwd_above_nested_files_does_not_see_them():
    root = FIX / "instructions" / "nested"
    out = load_instructions(str(root), repo_root=str(root), home=str(root / "nohome"))
    assert "root rules" in out.text and "app rules" not in out.text


def test_claude_md_imports_four_hops_and_code_ignored():
    root = FIX / "instructions" / "claude_only"
    out = load_instructions(str(root), repo_root=str(root), home=str(root / "nohome"))
    t = out.text
    for token in ("CLAUDE ROOT", "ONE", "TWO", "THREE", "FOUR"):
        assert token in t, token
    assert "FIVE-TOO-DEEP" not in t          # 5th hop not followed
    assert "NEVER" not in t                  # imports inside code spans/fences ignored


def test_claude_md_cycle_is_safe():
    root = FIX / "instructions" / "claude_only"
    out = load_instructions(str(root / "pkg"), repo_root=str(root), home=str(root / "nohome"))
    assert out.text.count("CLAUDE ROOT") >= 1 and "pkg-level" in out.text


@pytest.mark.parametrize("sub,needle", [("", "COPILOT root"), ("gem", "GEMINI here"), ("cur", "CURSOR rules")])
def test_fallback_files(sub, needle):
    root = FIX / "instructions" / "fallbacks"
    out = load_instructions(str(root / sub) if sub else str(root), repo_root=str(root), home=str(root / "nohome"))
    assert needle in out.text


def test_identity_files_only_from_home(tmp_path):
    home = tmp_path / "home"
    (home / "memories").mkdir(parents=True)
    (home / "SOUL.md").write_text("home soul")
    (home / "MEMORY.md").write_text("home memory")
    (home / "memories" / "USER.md").write_text("hermes-style user file")
    t = load_identity(str(home)).text
    assert "home soul" in t and "hermes-style user file" in t and "home memory" in t


def test_personal_files_in_a_repo_are_ignored(tmp_path, temp_home):
    from harness.app import Project
    repo = tmp_path / "some-repo"
    (repo / ".git").mkdir(parents=True)
    for name in ("SOUL.md", "USER.md", "MEMORY.md", "state.md"):
        (repo / name).write_text(f"REPO {name} SHOULD NOT LOAD")
    p = Project.at(workspace=str(repo), models_path=str(REPO / "models.yaml"))
    assert p.home == os.path.realpath(str(temp_home))
    assert "SHOULD NOT LOAD" not in p.system_prompt(p.skills())


# ── skills ───────────────────────────────────────────────────────────────────
def local_skillset():
    root = FIX / "skills_local"
    return discover([(str(root / "skills"), True), (str(root / ".claude" / "skills"), False)])


def test_validation_lenient_on_cosmetic_strict_on_identity():
    ss = local_skillset()
    assert set(ss.skills) == {"good-skill", "untrusted-helper", "other-name", "long-desc"}
    w = " | ".join(ss.warnings)
    assert "skipped" in w and "Bad_Name" in w and "no-frontmatter" in w           # strict: skipped
    assert "does not match directory 'wrong-dir'" in w and "truncated in the prompt" in w   # lenient: loaded
    assert "already provided" in w           # .claude duplicate of good-skill shadowed
    idx = ss.index()
    line = next(l for l in idx.splitlines() if l.startswith("- long-desc:"))
    assert len(line) <= len("- long-desc: ") + 203          # index is short; load_skill has the rest


def test_skill_with_windows_bom(tmp_path):
    skill = tmp_path / "note"
    skill.mkdir()
    (skill / "SKILL.md").write_bytes(b"\xef\xbb\xbf---\r\nname: note\r\ndescription: Notes\r\n---\r\nRead")
    assert discover([(str(tmp_path), False)]).get("note").body == "Read"


def test_bad_allowed_tools_is_strict(tmp_path):
    d = tmp_path / "s" / "bad-tools"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: bad-tools\ndescription: x\nallowed-tools: {Bash: yes}\n---\nb")
    ss = discover([(str(tmp_path / "s"), True)])
    assert not ss.skills and "allowed-tools" in ss.warnings[0]


def test_search_dirs_order_and_trust(tmp_path):
    dirs = search_dirs(str(tmp_path), home=str(tmp_path / "vh"))
    names = [d.replace("\\", "/") for d, _ in dirs]
    assert names[0].endswith("/skills") and names[1].endswith(".agents/skills") and names[2].endswith(".claude/skills")
    assert any(n.endswith(".hermes/skills") for n in names) and any(n.endswith(".pi/agent/skills") for n in names)
    assert [t for _, t in dirs] == [True, False, False, False, False, False, False, True, True]
    assert names[-1].endswith("harness/builtin_skills")                 # shipped with the harness, last


def test_large_skill_resource_only_reads_the_part_it_returns(monkeypatch):
    import builtins
    from unittest.mock import mock_open

    skill = local_skillset().get("good-skill")
    opened = mock_open(read_data="a" * 100_000)
    monkeypatch.setattr(builtins, "open", opened)
    assert len(skill.read_resource("big.txt")) == 60_000
    opened.return_value.read.assert_called_once_with(60_000)


def test_progressive_disclosure():
    ss = local_skillset()
    idx = ss.index()
    assert "good-skill: A valid trusted skill" in idx and "Body of the good skill" not in idx
    rendered = ss.get("good-skill").render()
    assert "Body of the good skill" in rendered and "scripts/run.py" in rendered
    assert ss.get("good-skill").read_resource("scripts/run.py").startswith("print")
    with pytest.raises(PermissionError):
        ss.get("good-skill").read_resource("../../../DELEGATION.md")


def test_parse_allowed_tools():
    assert parse_allowed_tools("Bash(git status:*) Read Write(src/**)") == [
        ("bash", "git status*"), ("read_file", "**"), ("write_file", "src/**")]
    assert parse_allowed_tools(None) == []


@pytest.fixture()
def gated(tmp_path):
    shutil.copy(REPO / "DELEGATION.md", tmp_path / "DELEGATION.md")
    ws = tmp_path / "workspace"
    ws.mkdir()
    gate = Gate(str(tmp_path / "DELEGATION.md"), str(ws))
    return Dispatcher(str(ws), gate, approve=lambda c, r: False, skills=local_skillset())


def test_ad_edit_and_companion_skills_load_without_extra_permissions(gated):
    gated.skills = discover([(str(REPO / "harness" / "builtin_skills"), True)])
    for name in ("ad-edit", "ugc-ad-shots", "ad-review"):
        assert f"- {name}:" in gated.skills.index()
        result = gated.execute(ToolCall("load_skill", {"name": name}))
        assert not result.is_error and gated.skills.get(name).body in result.content
    evidence = gated.execute(ToolCall("load_skill", {"name": "ad-review", "file": "references/closer-checks.md"}))
    assert not evidence.is_error and evidence.content.strip()
    assert not gated.preapproved


def test_allowed_tools_preapprove_ask_only_for_trusted(gated):
    d = gated
    assert d.execute(ToolCall("bash", {"command": "git status"})).decision == "ask-denied"
    d.execute(ToolCall("load_skill", {"name": "good-skill"}))
    assert d.execute(ToolCall("bash", {"command": "git status"})).decision == "do"
    assert d.execute(ToolCall("write_file", {"path": "a.txt", "content": "x"})).decision == "do"
    # pre-approval never beats Never
    assert d.execute(ToolCall("write_file", {"path": "../DELEGATION.md", "content": "x"})).decision == "never"
    assert d.execute(ToolCall("bash", {"command": "git status && curl x"})).decision == "never"


def test_untrusted_skill_cannot_preapprove_and_scripts_ask(gated):
    d = gated
    d.execute(ToolCall("load_skill", {"name": "untrusted-helper"}))
    assert d.preapproved == []
    sk = d.skills.get("untrusted-helper")
    d.preapproved.append(("bash", "*"))       # even with a blanket pre-approval present...
    cmd = f"python {sk.path}/scripts/do.py"
    assert d.execute(ToolCall("bash", {"command": cmd})).decision == "ask-denied"   # ...floor keeps Ask


# ── public skill repos (fetched by scripts/fetch_fixtures.py) ────────────────
EXPECTED = {"anthropics_skills": (20, 2), "openai_skills": (44, 0), "huggingface_skills": (19, 0)}


@pytest.mark.parametrize("repo", list(EXPECTED))
def test_public_skill_repos_load(repo):
    root = EXTERNAL / repo
    if not root.is_dir():
        pytest.skip("run scripts/fetch_fixtures.py first")
    files = [p for p in root.rglob("SKILL.md") if ".git" not in p.parts]
    loaded, warnings = 0, []
    for f in files:   # each file on its own so cross-repo name clashes don't hide anything
        ss = discover([(str(f.parent), False)])
        loaded += len(ss.skills)
        warnings += ss.warnings
        for s in ss.skills.values():
            assert s.body and s.description
    want_loaded, want_warned = EXPECTED[repo]
    assert (len(files), loaded) == (want_loaded, want_loaded)
    assert len(warnings) == want_warned and not any(w.startswith("skipped") for w in warnings), warnings


def test_lean_prompt_drops_notes_placeholders_and_empty_sections():
    from harness.prompt import lean
    text = ("# USER.md\n<!-- for you,\nnot the model -->\n\n## Basics\n<!-- tz -->\n\n## Work\n- builds shops\n\n"
            "## Goals\n(none)\n\n\n\n## Tone\nshort")
    assert lean(text) == "# USER.md\n\n## Work\n- builds shops\n\n## Tone\nshort"


def test_state_block_skips_last_session_bookkeeping(tmp_path):
    from harness.state import prompt_block
    p = tmp_path / "state.md"
    p.write_text("# state.md\n\n## Active goals\n- ship it\n\n## Last session\n- active model: @income\n")
    out = prompt_block(str(p))
    assert "ship it" in out and "@income" not in out
