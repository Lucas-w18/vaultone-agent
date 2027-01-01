"""Claude and Codex on the phone page: pick a project, tick what they see, answer a question, look at the changes. With stand-in apps."""
import json

import pytest

from harness.gateway import GatewayError
from tests.test_cloud import apps, repo  # noqa: F401
from tests.test_gateway import project  # noqa: F401
from tests.test_gateway import server as _server  # noqa: F401
from tests.test_helper import git
from tests.test_home_ui import crew, phone, shot  # noqa: F401


@pytest.fixture
def server(apps, _server):  # noqa: F811  the stand-ins are there before the gateway looks for apps
    return _server


def open_with(phone, crew, repo, name="Claude"):  # noqa: F811
    (repo / "private").mkdir()
    (repo / "private" / "plan.txt").write_text("mine")
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text=name).click()
    phone.locator("#room button", has_text="Pick a project").click()
    phone.locator("#viewer .row-btn").first.wait_for()
    phone.evaluate("(p) => pickFolder(p)", str(repo))
    phone.locator("#viewer button", has_text="Work in a project").click()
    phone.locator("#room button", has_text="a project").wait_for()


def test_a_chat_with_claude(phone, crew, repo):  # noqa: F811
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text="Codex").wait_for()
    shot(phone, "cloud-1-list")
    open_with(phone, crew, repo)
    phone.locator("#room button", has_text="Sees the whole project").click()
    phone.locator(".tick", has_text="private").locator("input").uncheck()
    shot(phone, "cloud-2-see")
    phone.locator("#viewer-close").click()
    phone.locator("#room button", has_text="1 hidden").wait_for()
    shot(phone, "cloud-3-new")
    phone.locator("#text").fill("change it")
    phone.locator("#send").click()
    phone.locator(".msg.assistant").last.wait_for()
    phone.locator("#send:enabled").wait_for(state="attached")
    live, = [x for x in crew.gw._live.values() if x.cloud]
    assert live.session.model == "claude" and live.session.cloud["hide"] == [str(repo / "private")]
    assert live.session.cloud["permission"] == "edits"
    shot(phone, "cloud-4-chat")
    phone.locator("#talk-who").click()
    assert phone.locator("#profile .field", has_text="Answered by").locator("visible=true").count() == 1
    shot(phone, "cloud-5-page")
    phone.locator("#bypass", has_text="off").click()
    phone.locator("#bypass", has_text="on").wait_for()
    phone.locator("#mode-chat").click()
    phone.locator("#mode-chat.on").wait_for()
    assert live.session.cloud["permission"] == "full" and live.session.cloud["talk"] is True
    phone.reload()
    phone.locator("#room button", has_text="1 hidden").wait_for()
    assert phone.locator("#mode-chat.on").count() == 1


def test_the_changes_of_a_chat(phone, crew, repo, monkeypatch):  # noqa: F811
    from harness.gateway import cloud_chat
    open_with(phone, crew, repo, "Codex")
    live = crew.gw.create("codex", "agent", folder=str(repo))
    (repo / "a").write_text("after <b>\n")
    phone.evaluate("(id) => openSession(id)", live.session.id)
    phone.locator("#room button", has_text="Changes").click()
    phone.locator("#viewer .plus", has_text="after <b>").wait_for()
    shot(phone, "cloud-6-changes")
    assert "before" in phone.locator("#viewer .minus").inner_text()
    phone.locator("#viewer .plus", has_text="after <b>").click()
    phone.locator("#viewer .note textarea").fill("keep the old word")
    shot(phone, "cloud-7-comment")
    phone.locator("#viewer button", has_text="Send 1 comment to Codex").click()
    assert phone.locator("#text").input_value() == "a:1\n> after <b>\nkeep the old word"
    phone.locator("#room button", has_text="Changes").click()
    phone.locator("#viewer summary", has_text="plan.txt").locator("input").uncheck()
    phone.locator("#viewer .field input").fill("A better word")
    phone.locator("#viewer button", has_text="Commit on").click()
    phone.locator("#viewer summary", has_text="plan.txt").wait_for()
    phone.locator("#viewer summary", has_text="a  +").wait_for(state="detached")
    assert git(repo, "log", "-1", "--format=%s", "--name-only").decode().split("\n")[0] == "A better word"
    assert json.dumps(cloud_chat.folders(crew.gw, str(repo)))


def test_private_places_are_on_no_list(apps, project, repo):  # noqa: F811
    from pathlib import Path

    from harness.gateway import cloud_chat
    from harness.gateway.core import Gateway, GatewayError
    gw, home = Gateway(project), Path(project.home)
    (home / "cloud.json").write_text(json.dumps({"private": [str(repo / "secret")]}))
    (repo / "secret").mkdir()
    (repo / ".env").touch()
    row = cloud_chat.folders(gw, str(repo))
    assert "secret" not in str(row) and ".env" not in str(row) and [f["name"] for f in row["files"]] == ["a", "DELEGATION.md"]
    for private in (home, repo / "secret", home / "minds"):
        with pytest.raises(GatewayError):
            cloud_chat.folders(gw, str(private))
    assert home.name not in [f["name"] for f in cloud_chat.folders(gw, str(home.parent))["folders"]]


def test_one_task_to_both(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    phone.locator("#room button", has_text="Ask Codex too").click()
    phone.locator("#text").fill("change it")
    phone.locator("#send").click()
    phone.locator(".toast", has_text="Codex works on it too").wait_for(state="attached")
    a, b = sorted((x.session for x in crew.gw._live.values() if x.cloud), key=lambda s: s.model)
    assert (a.model, b.model) == ("claude", "codex") and a.cloud["pair"] == b.id and b.cloud["pair"] == a.id
    assert a.cloud["copy"] and b.cloud["copy"] and a.cloud["cwd"] != b.cloud["cwd"]
    phone.locator("#room button", has_text="Changes").click()
    phone.locator("#viewer .pair button", has_text="Codex").click()
    phone.locator("#viewer .pair button.on", has_text="Codex").wait_for()
    shot(phone, "cloud-8-both")


def test_an_answer_shows_its_markdown_and_nothing_of_it_runs(phone, crew):  # noqa: F811
    phone.goto(crew.origin)
    phone.locator("#home-list .person").first.click()
    said = ("## Done\n\nFixed **add** in `calc.py`, see https://a.b/c.\n- one *two*\n  - deeper 2*3*4\n1. first\n\n```python\nx = '**no**' < 3\n```\n\n"
            "| a | b |\n|---|---|\n| 1 | <img src=x onerror=alert(1)> |\n\n[bad](javascript:alert(1)) snake_case_name\n```\nopen")
    got = phone.evaluate("""(t) => { const m = add(rich(t)); return { text: m.textContent, strong: m.querySelector("strong").textContent, code: m.querySelector("code").textContent,
        pre: [...m.querySelectorAll("pre")].map((x) => x.textContent), a: [...m.querySelectorAll("a")].map((x) => x.href), img: m.querySelectorAll("img").length, td: m.querySelectorAll("td").length }; }""", said)
    assert got["strong"] == "add" and got["code"] == "calc.py" and got["pre"] == ["x = '**no**' < 3", "open"]
    assert got["a"] == ["https://a.b/c"] and got["img"] == 0 and got["td"] == 2 and "2*3*4" in got["text"] and "snake_case_name" in got["text"]
    shot(phone, "cloud-9-markdown")


def test_every_page_opens_over_the_settings_and_goes_back(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    phone.locator("#talk-who").click()
    for button, title in (("Change ›", "Where should it work?"), ("The whole project", "Can see")):
        phone.locator("#agent-page .row-btn", has_text=button).first.click()
        phone.locator("#viewer-title", has_text=title).wait_for()
        phone.locator("#viewer-close").click()            # a click fails when another page lies over it
    phone.locator("#agent-page select").select_option("opus")
    phone.locator("#agent-page .check input").check()
    phone.locator("#profile-close").click()
    phone.locator("#room button", has_text="a project, a copy").wait_for()
    phone.locator("#text").fill("change it")
    phone.locator("#send").click()
    phone.locator(".msg.assistant", has_text="change it").wait_for()
    live, = [x for x in crew.gw._live.values() if x.cloud]
    assert live.session.cloud["brain"] == "opus" and live.session.cloud["copy"]
    phone.locator("#room .stop").wait_for(state="hidden")
    phone.locator("#talk-who").click()
    phone.locator("#agent-page button", has_text="Changes").click()
    phone.locator("#viewer button", has_text="Throw this copy away").click()
    phone.locator(".toast", has_text="The copy is gone").wait_for()
    phone.locator("#profile-close").click()
    phone.locator("#new").click()
    phone.locator("#room button", has_text="a project").wait_for()
    phone.locator("#talk-back").click()
    phone.locator("#home-list .person", has_text="VaultOne").click()
    assert phone.locator("#room").is_hidden() and phone.locator("#voice").is_visible()
    phone.locator("#talk-who").click()
    assert phone.locator("#model").is_visible() and phone.locator("#agent-page").is_hidden()
    phone.locator("#profile-close").click()
    phone.set_viewport_size({"width": 1280, "height": 800})
    phone.locator("#home-list .person", has_text="Claude").click()
    phone.locator("#room button", has_text="a project").wait_for()
    shot(phone, "cloud-wide")


def test_markdown_keeps_inline_fences_and_spaces(phone, crew):  # noqa: F811
    phone.goto(crew.origin)
    assert phone.evaluate("(s) => rich(s).textContent", "```word```\nThe ` ` key") == "word\nThe   key"


def test_odd_markdown_finishes_promptly(phone, crew):  # noqa: F811
    phone.goto(crew.origin)
    elapsed = phone.evaluate("""() => {
        const t = performance.now(), spaces = " ".repeat(3000);
        rich("a|b\\n" + spaces + "-|-" + spaces + "x\\n" + "[".repeat(120000) + "`".repeat(100000));
        return performance.now() - t;
    }""")
    assert elapsed < 1000


def test_late_settings_and_changes_stay_in_their_chat(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    live = crew.gw.create("claude", None, folder=str(repo))
    phone.evaluate("(id) => openSession(id)", live.session.id)
    got = phone.evaluate("""async () => {
        const change = setRoom("brain", "opus"), view = showChanges(), bypass = $("bypass").onclick();
        freshTalk("codex");
        await Promise.all([change, view, bypass]);
        return [room.brain, $("viewer").hidden, $("bypass").getAttribute("aria-pressed")];
    }""")
    assert got == ["", True, "false"]


def test_pair_uses_the_original_chat_after_switch(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    got = phone.evaluate("""async () => {
        sid = "first";
        const calls = [], original = api;
        api = async (method, path, data) => {
            calls.push([path, data]);
            if (path === "/api/sessions/first/send") {
                freshTalk("codex");
                both = "claude"; room.folder = "other";
            }
            return {id: "second"};
        };
        $("text").value = "for the first chat";
        await send(new Event("submit"));
        api = original;
        return [calls, both];
    }""")
    assert got == [[["/api/sessions/first/send", {"text": "for the first chat"}]], "claude"]


def test_rapid_first_sends_share_one_chat_and_keep_chat_mode(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    got = phone.evaluate("""async () => {
        setMode("chat");
        const original = api, sent = [], created = [];
        api = async (method, path, body) => {
            if (path === "/api/sessions") created.push(body);
            if (path.endsWith("/send")) { sent.push([path, body.text, room.talk]); return {}; }
            return original(method, path, body);
        };
        const say = (text) => { $("text").value = text; return send(new Event("submit")); };
        await Promise.all([say("one"), say("two")]);
        api = original;
        return [created.length, sent, sid];
    }""")
    path = f"/api/sessions/{got[2]}/send"
    assert got[:2] == [1, [[path, "one", True], [path, "two", True]]]


def test_diff_keeps_filename_with_b_directory(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    (repo / "a b").mkdir()
    (repo / "a b/test").write_text("new")
    live = crew.gw.create("claude", None, folder=str(repo))
    phone.evaluate("(id) => openSession(id)", live.session.id)
    phone.evaluate("() => showChanges()")
    assert phone.locator("summary input").first.input_value() == "a b/test"


def test_quick_unticks_hide_both_files(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    live = crew.gw.create("claude", None, folder=str(repo))
    phone.evaluate("(id) => openSession(id)", live.session.id)
    phone.evaluate("([a, b]) => Promise.all([tick(a, false), tick(b, false)])", [str(repo / "a"), str(repo / "private")])
    assert set(live.session.cloud["hide"]) == {str(repo / "a"), str(repo / "private")}


def test_late_pickers_do_not_open_in_the_next_chat(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    assert phone.evaluate("""async () => {
        const folder = pickFolder(room.folder), seen = pickSeen();
        freshTalk("codex");
        await Promise.all([folder, seen]);
        return $("viewer").hidden;
    }""")


def test_only_first_prompt_starts_a_pair(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    got = phone.evaluate("""async () => {
        both = "codex";
        const original = api, created = [];
        api = async (method, path, body) => {
            if (path === "/api/sessions") {
                created.push(body.model);
                if (body.pair) return {id: "twin"};
            }
            if (path.endsWith("/send") || path.endsWith("/pair")) return {};
            return original(method, path, body);
        };
        const say = (text) => { $("text").value = text; return send(new Event("submit")); };
        await Promise.all([say("one"), say("two")]);
        api = original;
        return created;
    }""")
    assert got == ["claude", "codex"]


def test_bypass_before_sending_keeps_the_pair(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    phone.locator("#room button", has_text="Ask Codex too").click()
    assert phone.evaluate("""async () => {
        await $("bypass").onclick();
        return [both, cloudForm().permission];
    }""") == ["codex", "full"]


def test_send_waits_for_file_visibility(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    live = crew.gw.create("claude", None, folder=str(repo))
    phone.evaluate("(id) => openSession(id)", live.session.id)
    got = phone.evaluate("""async (path) => {
        const original = api, sent = [];
        api = async (method, url, data) => {
            if (url.endsWith("/send")) { sent.push(room.hide); return {}; }
            return original(method, url, data);
        };
        $("text").value = "look";
        await Promise.all([tick(path, false), send(new Event("submit"))]);
        api = original;
        return sent;
    }""", str(repo / "private"))
    assert got == [[str(repo / "private")]]


def test_from_github_and_every_day(phone, crew, repo, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from harness.gateway import ship
    monkeypatch.setattr(ship, "tasks", lambda cwd: {"tasks": [dict(kind="issue", number=3, title="Broken", body="It breaks.", url="https://x/3", by="ann", branch="")]})
    crew.gw.scheduler = SimpleNamespace(from_now=lambda name: None, jobs=[], running=None, state={})
    open_with(phone, crew, repo)
    phone.locator("#room button", has_text="From GitHub").click()
    phone.locator("#viewer .row-btn", has_text="#3 Broken").wait_for()
    shot(phone, "cloud-a-github")
    phone.locator("#viewer .row-btn", has_text="#3 Broken").click()
    assert phone.locator("#text").input_value() == "Work on this issue: #3 Broken\nhttps://x/3\n\nIt breaks."
    phone.locator("#send").click()
    phone.locator("#room .stop").wait_for(state="hidden")
    phone.locator(".msg.assistant").last.wait_for()
    phone.locator("#talk-who").click()
    phone.locator("#agent-page input[type=time]").fill("09:30")
    phone.locator("#agent-page textarea").fill("Run the tests")
    phone.locator("#agent-page button", has_text="Start").click()
    phone.locator("#agent-page button", has_text="Stop doing that").wait_for()
    shot(phone, "cloud-b-daily")
    from harness.gateway import cloud_chat
    assert list(cloud_chat.repeats(crew.gw).values()) == [{"at": "09:30", "text": "Run the tests"}]
    phone.locator("#agent-page button", has_text="Stop doing that").click()
    phone.locator("#agent-page button", has_text="Start").wait_for()
    assert cloud_chat.repeats(crew.gw) == {}


def test_the_card_shows_the_edit(phone, crew, repo):  # noqa: F811
    import threading
    open_with(phone, crew, repo)
    phone.locator("#text").fill("hello")
    phone.locator("#send").click()
    phone.locator(".msg.assistant").last.wait_for()
    phone.locator("#room .stop").wait_for(state="hidden")
    live = next(x for x in crew.gw._live.values() if x.cloud)
    live.cloud.turn = type("T", (), {"stopped": threading.Event(), "stop": lambda self: None})()

    def ask(edit):
        t = threading.Thread(target=lambda: live.cloud.ask(dict(tool="Edit", target="calc.py", reason="Ask", edit=edit)), daemon=True)
        t.start()
        return t
    first = ask(dict(old_string="def add(a, b):\n    return a - b\n", new_string="def add(a, b):\n    return a + b\n"))
    card = phone.locator(".ask:not(.done)")
    card.wait_for()
    assert card.locator(".minus").all_inner_texts() == ["-     return a - b"] and card.locator(".plus").all_inner_texts() == ["+     return a + b"]
    assert card.locator("details").count() == 0
    shot(phone, "cloud-c-card")
    card.locator(".approve").click()
    first.join(5)
    card.wait_for(state="hidden")
    second = ask(dict(patch="*** Begin Patch\n*** Update File: a\n@@\n-old\n+new\n"))
    card.locator(".plus").wait_for()
    assert card.locator(".minus").all_inner_texts() == ["-old"]
    card.locator(".deny").click()
    second.join(5)
    assert not first.is_alive() and not second.is_alive()


def test_add_an_agent_that_is_installed(phone, crew, monkeypatch):  # noqa: F811
    from harness import acp_client
    monkeypatch.setattr(acp_client, "found", lambda apps, models: {} if "gemini" in apps else {"gemini": dict(name="Gemini", command=["gemini", "--acp"], needs=[])})
    phone.on("dialog", lambda d: d.accept())
    phone.goto(crew.origin)
    phone.locator("#home-list .person").first.wait_for()
    phone.locator("#agent-new").click()
    phone.locator(".installed .row-btn", has_text="Gemini").wait_for()
    shot(phone, "cloud-d-add")
    phone.locator(".installed .row-btn", has_text="Gemini").click()
    phone.locator("#home-list .person", has_text="Gemini").click()
    phone.locator("#talk-who").click()
    phone.locator("#agent-page button", has_text="Take out of my chats").click()
    phone.locator("#home-list .person", has_text="Gemini").wait_for(state="detached")
    assert "gemini" not in crew.gw.apps


def test_without_a_model_the_apps_come_first(phone, crew):  # noqa: F811
    crew.gw.bare = True
    phone.set_viewport_size(dict(width=1280, height=800))
    phone.goto(crew.origin)
    phone.locator("#home-list .person").first.wait_for()
    names = [x.split("\n")[1] for x in phone.locator("#home-list .person").all_inner_texts()]
    assert set(names[:-1]) == {"Claude", "Codex"} and names[-1] == "VaultOne"
    phone.locator(".hello h2", has_text=names[0]).wait_for()
    with pytest.raises(GatewayError, match="vaultone setup"):
        crew.gw.send(crew.gw.create(None, "agent"), "hello")


def test_going_back_puts_the_open_picker_away(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    phone.evaluate("pickFolder()")
    phone.locator("#viewer-title", has_text="Where should it work?").wait_for()
    phone.go_back()
    phone.locator("#home-list").wait_for()
    assert phone.locator("#viewer").is_hidden()           # it lay over the list, and a project picked there was for no chat


def test_a_restart_of_the_terminal_that_fails_says_so(phone, crew):  # noqa: F811
    shell = {"start": 0, "fresh": True, "text": "", "next": 0, "running": False}
    phone.route("**/api/terminal**", lambda r: r.abort() if r.request.url.endswith("/stop") else r.fulfill(json=shell))
    phone.goto(crew.origin + "/terminal")
    phone.locator(".xterm-rows", has_text="has ended").wait_for()
    phone.locator("[data-key=restart]").click()
    phone.locator(".xterm-rows", has_text="Failed to fetch").wait_for()
    phone.wrong[:] = [w for w in phone.wrong if "ERR_FAILED" not in w]        # the browser's own line about the lost request


def test_copy_covers_the_long_line_under_it(phone, crew):  # noqa: F811
    phone.goto(crew.origin)
    phone.locator("#home-list .person").first.click()
    phone.evaluate("add(rich('```\\n' + '| '.repeat(80) + '\\n```'))")
    look = "e => [getComputedStyle(e).backgroundColor, getComputedStyle(e.previousSibling).backgroundColor]"
    button, block = phone.locator(".msg .code button").evaluate(look)
    assert button == block                                # see-through, the word Copy stood in the middle of the drawing (12-31)
    shot(phone, "copy")


def test_a_picker_tapped_while_another_chat_is_on_its_way_is_not_left_over_it(phone, crew, repo):  # noqa: F811
    open_with(phone, crew, repo)
    assert phone.evaluate("""async () => {
        visit++;                                     // openSession does this first, then it waits for the chat
        const late = pickFolder(room.folder), ticks = pickSeen();
        enterTalk(""); cloudRoom(null);
        await Promise.all([late, ticks]);
        return $("viewer").hidden;
    }""")
    open_it = "async () => { enterTalk('claude'); cloudRoom(null); await pickFolder(); return $('viewer').hidden; }"
    assert not phone.evaluate(open_it)
    assert phone.evaluate("() => { enterTalk(''); cloudRoom(null); return $('viewer').hidden; }")
