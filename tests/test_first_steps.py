"""A newcomer's first minutes: setup in plain questions, a model that fits the machine, skills from GitHub."""
import io
import os
import zipfile
from pathlib import Path

import httpx
import pytest
import yaml

from harness import bring, engine, pick, skill_get, skills
from harness import setup as su

GB = 1e9
REPOS = {"p/Star-30B-GGUF": ("a/Star-30B", 900, {"Star-30B-Q6_K.gguf": 26, "Star-30B-Q4_K_M.gguf": 17, "draft/dflash-Star-30B-Q4_K_M.gguf": 1.9, "mmproj-F16.gguf": 1}, "tools"),
         "p/Mix-35B-A3B-GGUF": ("a/Mix-35B-A3B", 800, {"Mix-35B-A3B-Q6_K.gguf": 45, "Mix-35B-A3B-Q4_K_M-00001-of-00002.gguf": 20, "Mix-35B-A3B-Q4_K_M-00002-of-00002.gguf": 1}, "tools"),
         "p/Small-9B-GGUF": ("b/Small-9B", 5000, {"Small-9B-Q6_K.gguf": 7.5, "Small-9B-Q4_K_M.gguf": 5.5}, "tools"),
         "p/Talker-9B-GGUF": ("b/Talker-9B", 9000, {"Talker-9B-Q4_K_M.gguf": 5.5}, "no hands")}
FREED = {"x/Star-30B-heretic-NSFW-GGUF": 99, "x/Star-30B-Heretic-GGUF": 50}


class Lists:
    """Today's lists, as the internet gives them."""

    def __init__(self, down=False):
        self.down, self.asked = down, []

    def get(self, url, params=None):
        self.asked.append((url, params or {}))
        if self.down:
            raise httpx.ConnectError("no network")
        if url == pick.LIST:
            return httpx.Response(200, json={"data": [{"hugging_face_id": n, "benchmarks": {"artificial_analysis": {"coding_index": s}}} for n, s in (("a/Star-30B", 33), ("a/Mix-35B-A3B", 24))]})
        if "search" in (params or {}):
            return httpx.Response(200, json=[{"id": r, "downloads": n} for r, n in FREED.items() if params["search"].split()[0].lower() in r.lower()])
        if "author" in (params or {}):
            rows = [{"id": r, "downloads": n, "pipeline_tag": "text-generation", "tags": [f"base_model:quantized:{b}"]} for r, (b, n, *_) in REPOS.items()]
            return httpx.Response(200, json=rows if params["author"] == "unsloth" else [])
        repo = url.removeprefix(pick.HF + "/")
        _, _, files, chat = REPOS.get(repo) or (0, 0, {"Star-30B-Heretic-Q4_K_M.gguf": 17}, "tools")
        return httpx.Response(200, json={"siblings": [{"rfilename": n, "size": int(g * GB), "lfs": {"sha256": "x"}} for n, g in files.items()],
                                         "gguf": {"chat_template": chat, "total": max(files.values()) * GB}})


def _pc(vram, ram, disk=500, shared=False):
    return pick.PC("a card" if vram else "", vram, ram, disk, 8, shared)


@pytest.mark.parametrize("pc, first, quant", [(_pc(24, 64), "star-30b", "Q4_K_M"), (_pc(48, 64), "star-30b", "Q6_K"), (_pc(16, 64), "mix-35b-a3b", "Q4_K_M"), (_pc(8, 16), "small-9b", "Q4_K_M"),
                                              (_pc(12, 16), "small-9b", "Q6_K"), (_pc(45, 64, shared=True), "star-30b", "Q6_K"), (_pc(24, 64, disk=17), "small-9b", "Q4_K_M")])
def test_the_best_model_comes_in_the_size_that_fits(pc, first, quant):
    got = pick.Live(Lists()).best(pc)
    assert (got[0].name, got[0].quant, got[0].label) == (first, quant, "Best") and not any("talker" in p.name for p in got)


def test_a_faster_one_and_one_without_refusals_are_offered():
    got = {p.label: p for p in pick.Live(Lists()).best(_pc(24, 64))}
    assert got["Faster"].name == "small-9b" and got["Uncensored"].repo == "x/Star-30B-Heretic-GGUF"


def test_helper_models_are_left_out_and_pieces_stay_together():
    live = pick.Live(Lists())
    star = live.pick(_pc(24, 64), "a/Star-30B", "p/Star-30B-GGUF", 1)
    assert [f["name"] for f in star.files] == ["Star-30B-Q4_K_M.gguf", "mmproj-F16.gguf"]
    assert len(live.pick(_pc(24, 64), "a/Mix-35B-A3B", "p/Mix-35B-A3B-GGUF", 1).files) == 2


def test_no_network_or_a_tiny_pc_gives_nothing():
    assert pick.Live(Lists(down=True)).best(_pc(24, 64)) == [] and pick.Live(Lists()).best(_pc(0, 4)) == []


def test_nothing_about_the_computer_is_sent():
    asked = []
    for pc in (_pc(16, 64), _pc(16.7, 63.4)):
        web = Lists()
        pick.Live(web).best(pc)
        asked.append(sorted(map(str, web.asked)))
    assert asked[0] == asked[1]


def test_this_computer_is_read():
    pc = pick.look()
    assert pc.ram > 0 and pc.cpu > 0 and pc.disk > 0 and "memory" in pc.words()
    assert 0 <= pick.taken() < 1000


def _answers(*given):
    left = list(given)
    return lambda prompt: left.pop(0)


def test_three_answers_and_a_key_are_enough(tmp_path, monkeypatch):
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(k, "")
    monkeypatch.setattr(su, "answers", lambda home: "")
    monkeypatch.setattr(bring, "offer", lambda *a, **k: 0)
    said = []
    home = str(tmp_path / "home")
    assert su.setup(home, {}, ask=_answers("2", "", "sk-or-x", "2", "I bake bread", ""), say=lambda s="": said.append(s)) == 0
    m = yaml.safe_load(Path(home, "models.yaml").read_text(encoding="utf-8"))["models"]["main"]
    assert (m["provider"], m["base_url"], m["model"], m["api_key_env"]) == ("openai", "https://openrouter.ai/api/v1", "openrouter/auto", "OPENROUTER_API_KEY")
    assert "OPENROUTER_API_KEY=sk-or-x" in Path(home, ".env").read_text() and "sk-or-x" not in " ".join(said)
    assert "I bake bread" in Path(home, "USER.md").read_text(encoding="utf-8") and any("All set" in s for s in said)
    assert "- edit_file: **" in su.parse(Path(home, "DELEGATION.md").read_text(encoding="utf-8"))[1]["Do"]


def test_a_model_on_this_pc_is_fetched_set_up_and_used(tmp_path, monkeypatch):
    did = []
    monkeypatch.setattr(su, "_ollama", lambda: None)
    monkeypatch.setattr(su, "ollama_models", list)
    monkeypatch.setattr(pick, "look", lambda: _pc(24, 64))
    live = pick.Live(Lists())
    monkeypatch.setattr(pick, "Live", lambda: live)
    monkeypatch.setattr(bring, "offer", lambda *a, **k: 0)
    monkeypatch.setattr(engine, "install", lambda home, card, say: did.append(card))
    monkeypatch.setattr(engine, "add", lambda home, p, say: did.append(p.repo))
    monkeypatch.setattr(su, "answers", lambda home: "nothing answers")
    monkeypatch.setattr(pick, "taken", lambda: 14.3)
    said = []
    home = str(tmp_path / "a")
    su.setup(home, {}, ask=_answers("", "3", "", "", ""), say=lambda s="": said.append(s))
    m = yaml.safe_load(Path(home, "models.yaml").read_text(encoding="utf-8"))["models"]["main"]
    assert did == ["other", "x/Star-30B-Heretic-GGUF"] and (m["provider"], m["model"], m["base_url"]) == ("llamacpp", "star-30b-heretic", engine.address(home))
    assert any("doesn't answer yet: nothing answers" in s for s in said) and any("hold 14 GB of your graphics card" in s for s in said)
    did.clear()
    su.setup(str(tmp_path / "c"), {"yes": True}, say=lambda s="": None)
    assert not did                                                              # nobody to ask: nothing is downloaded


def _zip(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return lambda owner, repo, ref: b.getvalue()


@pytest.fixture
def user(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_get, "folder", lambda: str(tmp_path / ".agents" / "skills"))
    return tmp_path / ".agents" / "skills"


SKILL = "---\nname: {0}\ndescription: Does {0}.\n---\nSteps."


def test_skills_come_from_a_repository_and_stay_untrusted(user):
    repo = _zip({"r-main/README.md": "x", "r-main/skills/pdf/SKILL.md": SKILL.format("pdf"), "r-main/skills/pdf/scripts/a.py": "print(1)", "r-main/skills/csv/SKILL.md": SKILL.format("csv")})
    said = []
    assert skill_get.add("o/r", say=said.append, fetch=repo) == 0 and "pdf" in said[0] and not user.exists()          # several: it lists them first
    assert skill_get.add("https://github.com/o/r/tree/main/skills/pdf", say=said.append, fetch=repo) == 0
    assert (user / "pdf" / "scripts" / "a.py").is_file() and not (user / "csv").exists() and "1 script" in said[-1]
    assert skill_get.add("o/r", everything=True, say=said.append, fetch=repo) == 1 and (user / "csv").is_dir() and any("already there" in s for s in said)
    found = skills.discover([(str(user), False)])
    assert set(found.skills) == {"pdf", "csv"} and not found.skills["pdf"].trusted
    assert skill_get.add("o/r", ["nope"], say=said.append, fetch=repo) == 1 and "It has: csv, pdf" in said[-1]


@pytest.mark.parametrize("files", [{"r-main/x/SKILL.md": SKILL.format("x"), "r-main/x/../../../evil.py": "1"}, {"r-main/x/SKILL.md": "no header"}])
def test_a_bad_skill_leaves_nothing_behind(user, files):
    assert skill_get.add("o/r", say=lambda s: None, fetch=_zip(files)) == 1
    assert not user.exists() or not os.listdir(user)
    assert not list(user.parent.parent.rglob("evil.py"))


def test_the_shared_skills_folder_is_read():
    assert any(d.replace("\\", "/").endswith("/.agents/skills") and not trusted for d, trusted in skills.search_dirs("x", "h")[3:])
