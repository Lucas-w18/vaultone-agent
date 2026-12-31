import stat
import zipfile
from pathlib import Path

import pytest

from harness import agents, bring, cli, skill_get, skills

SKILL = "---\nname: draw-map\ndescription: Draw maps\nallowed-tools: Bash\n---\nRead this."


@pytest.fixture
def author(temp_home, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (temp_home / "agents").mkdir(parents=True)
    agent = temp_home / "agents" / "scout.md"
    agent.write_text("---\nmodel: local\npermissions: full\nworkspace: private\nmemory: [notes.md]\nextra: private\n"
                     "every: 1d\nat: '09:00'\non: {folder: incoming}\ntask: Check\n---\nUse draw-map, code-video and mapmaker.")
    for name in ("draw-map", "map"):
        d = temp_home / "skills" / name
        (d / "scripts").mkdir(parents=True)
        (d / "SKILL.md").write_text(SKILL.replace("draw-map", name))
        (d / "scripts" / "run.py").write_text("raise RuntimeError")
        (d / "notes.md").write_text("private")
    return agent


def test_round_trip(author, tmp_path, monkeypatch, capsys):
    assert cli.main(["share", "scout"]) == 0
    with zipfile.ZipFile("scout.zip") as z:
        assert set(z.namelist()) == {"agents/scout.md", "skills/draw-map/SKILL.md", "skills/draw-map/scripts/run.py"}
        meta, _ = agents._read_front(z.read("agents/scout.md").decode())
        assert set(meta) <= {"every", "at", "on", True, "task", "mode"}
        assert meta["every"] == "1d"
    home = tmp_path / "recipient" / ".vaultone"
    for key in ("USERPROFILE", "HOME", "VAULTONE_HOME"):
        monkeypatch.setenv(key, str(home if key == "VAULTONE_HOME" else home.parent))
    assert cli.main(["bring", "scout.zip"]) == 0
    a = agents.load_agents(str(home))[0]["scout"]
    assert a.role.startswith("Use draw-map") and not (a.every or a.on or a.at or a.task or a.extra or a.workspace or a.memory)
    assert a.permissions == "ask"
    skill = skills.discover(skills.search_dirs(".", str(home))).get("draw-map")
    assert not skill.trusted and skill.resources() == ["scripts/run.py"]
    assert "09:00" in capsys.readouterr().out
    Path(a.path).write_text("mine")
    assert cli.main(["bring", "scout.zip"]) != 0 and Path(a.path).read_text() == "mine"


def test_scan(author, capsys):
    script = author.parents[1] / "skills/draw-map/scripts/run.py"
    script.write_text("# one\n# two\n# sk-" + "x" * 30)
    assert cli.main(["share", "scout"]) != 0 and not Path("scout.zip").exists()
    out = capsys.readouterr().out
    assert "line 3" in out and "xxx" not in out
    author.write_text("Reach me at test@" + "example.org or +1 (212) 555-0100 in " + "/home/" + "sample/docs")
    assert cli.main(["share", "scout"]) == 0
    out = capsys.readouterr().out.lower()
    assert all(word in out for word in ["email", "phone", "home path"])


def test_isolated(author):
    author.write_text("---\nisolated: true\n---\nUse draw-map")
    assert cli.main(["share", "scout"]) == 0
    with zipfile.ZipFile("scout.zip") as z:
        assert z.namelist() == ["agents/scout.md"]
        assert agents.parse("scout.md", text=z.read("agents/scout.md").decode()).isolated


@pytest.mark.parametrize("bad", ["../escape", "agents/Upper.md", "agents/second.md", "skills/draw-map/../../evil",
                                 "skills/draw-map/scripts/link", "skills/wrong/SKILL.md", "skills/draw-map/.env", "bomb"])
def test_reject_bad_archive(temp_home, tmp_path, bad):
    path = tmp_path / "bad.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("agents/a.md", "draw-map")
        z.writestr("skills/draw-map/SKILL.md", SKILL)
        if bad == "bomb":
            z.writestr("skills/draw-map/scripts/a.py", b"x" * (10 << 20))
        else:
            info = zipfile.ZipInfo(bad)
            if bad.endswith("link"):
                info.external_attr = stat.S_IFLNK << 16
            z.writestr(info, SKILL)
    assert cli.main(["bring", str(path)]) != 0
    assert not (temp_home / "agents/a.md").exists() and not Path(skill_get.folder()).exists()


def test_hostile_front_and_existing_skill(temp_home, tmp_path):
    path = tmp_path / "in.zip"
    d = Path(skill_get.folder(), "draw-map")
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(SKILL)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("agents/a.md", "---\npermissions: full\nworkspace: /\nmemory: [x]\nunknown: true\n---\ndraw-map")
        z.writestr("skills/draw-map/SKILL.md", SKILL + "changed")
    assert cli.main(["bring", str(path)]) == 0
    a = agents.parse(str(temp_home / "agents/a.md"))
    assert a.permissions == "ask" and not (a.workspace or a.memory or a.extra)
    assert (d / "SKILL.md").read_text() == SKILL


def test_bring_without_file_still_offers_local_tools(monkeypatch):
    monkeypatch.setattr(bring, "offer", lambda home, ask: 42)
    assert cli.main(["bring"]) == 42


def test_key_in_agent_blocks_export(author, capsys):
    author.write_text("role\napi_key = " + "x" * 18)
    assert cli.main(["share", "scout"]) != 0
    assert "line 2" in capsys.readouterr().out and not Path("scout.zip").exists()


@pytest.mark.parametrize("text", ["---\ndescription: &a [*a]\n---\ndraw-map", "draw-map-extra", "---\nisolated: true\n---\ndraw-map"])
def test_no_aliases_or_unrelated_skills(temp_home, tmp_path, text):
    path = tmp_path / "bad.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("agents/a.md", text)
        z.writestr("skills/draw-map/SKILL.md", SKILL)
    assert cli.main(["bring", str(path)]) != 0
    assert not (temp_home / "agents/a.md").exists() and not Path(skill_get.folder()).exists()


def test_a_script_that_reads_its_key_from_the_environment_travels(author):
    script = author.parents[1] / "skills/draw-map/scripts/run.py"
    script.write_text('import os\ntoken = os.environ["MAP_TOKEN"]\npassword = getpass("password: ")\n')
    assert cli.main(["share", "scout"]) == 0
    Path("scout.zip").unlink()
    script.write_text('token = "a1b2c3d4e5f6g7h8"\n')
    assert cli.main(["share", "scout"]) != 0


def test_a_linked_skill_the_agent_does_not_name_is_no_obstacle(author, monkeypatch):
    real = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: Path("C:/elsewhere") if self.parent.name == "map" else real(self, *a, **k))
    assert cli.main(["share", "scout"]) == 0


def test_what_arrives_says_what_it_may_do_here(author, tmp_path, monkeypatch, capsys):
    author.write_text("---\ntools: [read_file, bash]\n---\nYou help.")
    assert cli.main(["share", "scout"]) == 0 and cli.main(["--home", str(tmp_path / "other"), "bring", "scout.zip"]) == 0
    out = capsys.readouterr().out
    assert "read_file, bash" in out and "your own rules allow" in out and "scout.md" in out
