"""The app as a person uses it: a real server, a real browser, a scripted model. SHOTS=<folder> keeps pictures of each step."""
import base64
import json
import os
import threading
import time
from pathlib import Path

import pytest

from harness import inbox
from harness.gateway import GatewayError
from harness.models.types import Response, ToolCall
from tests.test_dashboard import INCOME, _agent
from tests.test_gateway import make_gw, project, server  # noqa: F401

pytest.importorskip("playwright.sync_api")
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


@pytest.fixture()
def crew(server, tmp_path):  # noqa: F811
    home, model = Path(server.gw.project.home), next(iter(server.gw.registry.models))
    for name, about in (("income", "Finds products and writes the shop pages"), ("poster", "Plans the posts of the week"), ("coder", "Builds and fixes programs")):
        ws = tmp_path / name
        ws.mkdir()
        text = INCOME.format(ws=str(ws).replace("\\", "/")).replace("model: m", f"model: {model}").replace("mode: agent", f"mode: agent\ndescription: {about}")
        _agent(home, name, text if name == "income" else text.replace("every: 6h\ntask: Work shift.\n", ""))
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 7200))
    (home / "schedule_log.jsonl").write_text(json.dumps({"ts": now, "job": "@income", "ok": True, "seconds": 220, "result": "done: Wrote 3 shop pages. The candle one is best."}) + "\n", encoding="utf-8")
    inbox._deliver(server.gw.project.home, inbox.YOU, "poster", "Which photo goes first on Friday?", question=True, options=["The bear", "The candle"])
    return server


@pytest.fixture()
def phone(crew):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("local Chromium unavailable")
        browser = pw.chromium.launch()
        look = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, color_scheme=os.environ.get("LOOK", "dark"))
        name, _, value = crew.cookie.partition("=")
        look.add_cookies([{"name": name, "value": value, "url": crew.origin}])
        page = look.new_page()
        page.set_default_timeout(6000)
        page.wrong = []
        page.on("pageerror", lambda e: page.wrong.append(str(e)))
        page.on("console", lambda m: page.wrong.append(m.text) if m.type == "error" else None)
        yield page
        browser.close()
        assert not page.wrong


def shot(page, name):
    if os.environ.get("SHOTS"):
        page.wait_for_timeout(350)
        page.screenshot(path=str(Path(os.environ["SHOTS"]) / f"{name}.png"))


def test_home_shows_everybody_and_a_chat_starts_with_the_first_message(phone, crew):
    phone.goto(crew.origin)
    rows = phone.locator("#home-list .person")
    rows.first.wait_for()
    assert phone.locator("#home-list .person-top b").all_inner_texts() == ["VaultOne", "Poster", "Income", "Coder"]      # who waits for you stands on top
    assert "Which photo goes first" in rows.nth(1).inner_text() and "Wrote 3 shop pages" in rows.nth(2).inner_text()
    assert not phone.locator("#talk").is_visible() and phone.locator(".tabs").is_visible()
    shot(phone, "1-home")
    rows.first.click()
    phone.get_by_text("What can you do?").wait_for()
    shot(phone, "2-new")
    assert not list(Path(crew.gw.project.sessions_dir).glob("*.jsonl")) if os.path.isdir(crew.gw.project.sessions_dir) else True     # looking makes no empty chat
    crew.script += [Response(text="Let me save that.", tool_calls=[ToolCall("write_file", {"path": "week.md", "content": "Monday: bear"})]),
                    Response(text="Saved. Monday starts with the bear.")]
    phone.locator("#text").fill("Plan my week and save it")
    phone.locator("#send").click()
    phone.get_by_text("VaultOne wants to write a file").wait_for()
    assert phone.locator("#talk-state").inner_text() == "Waiting for you" and phone.locator(".ask pre").first.inner_text() == "week.md"
    shot(phone, "3-asks")
    phone.locator(".ask .approve").click()
    phone.get_by_text("Saved. Monday starts with the bear.").wait_for()
    assert phone.locator(".steps summary").inner_text() == "1 step" and not phone.get_by_text("Let me save that.").is_visible()
    phone.locator(".steps summary").click()
    assert phone.get_by_text("Let me save that.").is_visible()
    phone.locator(".steps summary").click()
    shot(phone, "4-answer")
    assert not phone.locator(".tabs").is_visible()
    phone.reload()                                                          # a reload stays in the chat
    phone.locator("#log").get_by_text("Saved. Monday starts with the bear.").wait_for()
    phone.locator("#talk-back").click()
    phone.locator("#home-list .person").first.get_by_text("Saved. Monday starts").wait_for()
    phone.locator("#home-find").fill("plan my week")
    phone.locator(".person.old").click()
    phone.locator("#log").get_by_text("Saved. Monday starts with the bear.").wait_for()


def test_an_agents_chat_shows_what_it_did_and_asked_and_all_settings_are_behind_the_name(phone, crew):
    phone.goto(crew.origin)
    phone.locator(".person", has_text="Poster").click()
    phone.locator("#log").get_by_text("Which photo goes first on Friday?").wait_for()
    shot(phone, "5-question")
    phone.locator(".options").get_by_text("The bear").click()
    phone.locator(".card.post").wait_for(state="detached")
    phone.go_back()
    phone.locator(".person", has_text="Income").click()
    phone.get_by_text("Worked on its own").wait_for()
    assert "every 6 hours" in phone.locator("#talk-state").inner_text()
    phone.locator("#talk-who").click()
    phone.locator("#agent-page").get_by_text("Runs (1)").wait_for()
    shot(phone, "6-agent")
    for text in ("Edit", "Leave a message", "Last run, step by step", "Made by @income (0)", "Prompt", "Memory", "Conversations", "Files (0 newest)"):
        assert phone.locator("#agent-page").get_by_text(text, exact=True).count(), text
    phone.locator("#profile-close").click()
    phone.locator("#talk-back").click()
    phone.locator(".person", has_text="VaultOne").click()
    phone.locator("#talk-who").click()
    shot(phone, "7-settings")
    phone.locator("#bypass").click()
    phone.get_by_text("Bypass permissions: on").wait_for()
    phone.locator("#mode-chat").click()
    phone.locator("#mode-chat.on").wait_for()
    phone.locator("#model").select_option("@coder")                         # hand this chat to somebody else
    phone.locator("#talk-name", has_text="Coder").wait_for()
    phone.locator("#talk-who").click()
    phone.locator("#past").click()
    phone.locator("#chat-list .card").wait_for()


def test_a_message_waits_for_the_other_chat(project):  # noqa: F811
    # one model answers everybody: the second message was refused, and the page of a chat with nothing to do showed dots without end
    go = threading.Event()
    gw, _ = make_gw(project, [lambda _m: go.wait(10) and Response(text="first"), Response(text="second")])
    a, b = gw.create(None, "chat"), gw.create(None, "chat")
    gw.send(a, "one")
    assert gw.describe(a)["busy"] and not gw.describe(b)["busy"]
    assert gw.send(b, "two") == {"started": True}
    with pytest.raises(GatewayError):
        gw.send(b, "three")
    go.set()
    for _ in range(1500):
        if not (a.working or b.working):
            break
        time.sleep(.02)
    assert [x.session.messages[-1]["content"] for x in (a, b)] == ["first", "second"]


def test_a_scheduled_run_is_no_talk_with_you(crew):
    from harness.scheduler import SCHEDULED_NOTE
    from harness.sessions import Session
    d = crew.gw.project.sessions_dir
    s = Session.create(d, "@income", "x")
    s._write({"type": "message", "message": {"role": "user", "content": "Work shift." + SCHEDULED_NOTE}})
    income = next(c for c in crew.gw.contacts()["contacts"] if c["who"] == "@income")
    assert income["sid"] is None and income["line"].startswith("Wrote 3 shop pages")


def test_what_is_not_sent_stays_with_whom_it_is_for(phone, crew):
    phone.goto(crew.origin)
    phone.locator(".person", has_text="Coder").click()
    phone.locator("#text").fill("for the coder only")
    phone.locator("#photo").set_input_files({"name": "a.png", "mimeType": "image/png", "buffer": PNG})
    phone.locator("#photo-count", has_text="1").wait_for()
    phone.go_back()
    phone.locator(".person", has_text="VaultOne").click()
    phone.get_by_text("What can you do?").wait_for()
    assert phone.locator("#text").input_value() == "" and phone.locator("#photo-count").inner_text() == ""
    phone.go_back()
    phone.locator(".person", has_text="Coder").click()
    assert phone.locator("#text").input_value() == "for the coder only" and phone.locator("#photo-count").inner_text() == "1"
    phone.locator("#talk-who").click()                                      # another model answers: that is a chat with VaultOne, not with the coder
    phone.locator("#model").select_option(next(iter(crew.gw.registry.models)))
    phone.locator("#talk-name", has_text="VaultOne").wait_for()


def test_a_slow_answer_does_not_take_over_the_chat_opened_after_it(phone, crew):
    slow, quick = crew.gw.create(None, "chat").session, crew.gw.create("@coder", None).session
    for s, text in ((slow, "the slow one"), (quick, "the quick one")):
        s._write({"type": "message", "message": {"role": "user", "content": text}})
    held = []
    phone.route(f"**/api/sessions/{slow.id}", lambda r: held.append(r))
    phone.goto(crew.origin)
    phone.locator(".person", has_text="VaultOne").click()
    phone.locator(".person", has_text="Coder").click()
    phone.locator("#talk-name", has_text="Coder").wait_for()
    held[0].continue_()
    phone.wait_for_timeout(400)
    assert phone.locator("#talk-name").inner_text() == "Coder"


def test_back_closes_what_is_behind_the_name_and_a_reload_opens_the_same_chat(phone, crew):
    old, new = crew.gw.create(None, "chat").session, crew.gw.create(None, "chat").session
    for s, text, at in ((old, "the older talk", 100), (new, "the newer talk", 50)):
        s.messages.append({"role": "user", "content": text})
        s._write({"type": "message", "message": s.messages[-1]})
        os.utime(s.path, (time.time() - at,) * 2)
    phone.goto(crew.origin)
    phone.locator("#home-find").fill("older")
    phone.locator(".person.old").click()
    phone.locator("#log").get_by_text("the older talk").wait_for()
    phone.reload()
    phone.locator("#log").get_by_text("the older talk").wait_for()
    phone.locator("#talk-who").click()
    phone.locator("#profile").wait_for()
    phone.keyboard.press("Tab")
    assert phone.locator("#profile :focus").count() == 1                    # the keyboard stays in what is open
    phone.go_back()
    phone.locator("#profile").wait_for(state="hidden")
    assert phone.locator("#log").get_by_text("the older talk").is_visible()


def test_a_question_is_not_hidden_behind_a_newer_chat(crew):
    gw = crew.gw
    asks, newer = gw.create(None, "agent"), gw.create(None, "agent")
    os.utime(asks.session.path, (time.time() - 60,) * 2)
    assert gw.contacts()["contacts"][0]["sid"] == newer.session.id
    gw._pending["x"] = type("P", (), {"sid": asks.session.id, "action": {"tool": "write_file"}})
    main = gw.contacts()["contacts"][0]
    del gw._pending["x"]
    assert main["sid"] == asks.session.id and main["state"] == "asks"


def test_a_message_in_line_is_in_the_chat_when_it_is_opened_again(project):  # noqa: F811
    gw, _ = make_gw(project, [Response(text="done")])
    live = gw.create(None, "chat")
    gw._busy.acquire()
    gw.send(live, "in line")
    assert [t["text"] for t in gw.describe(live)["transcript"]] == ["in line"]
    gw._busy.release()
    for _ in range(1500):
        if not live.working:
            break
        time.sleep(.02)
    assert [t["text"] for t in gw.describe(live)["transcript"]] == ["in line", "done"]


def test_chat_set_before_the_first_message_takes_the_tools_away(crew):
    assert crew.gw.create("@coder", "chat").session.mode == "chat"
    assert crew.gw.create("@coder", "agent").session.mode == crew.gw.create("@coder", None).session.mode == "agent"


def test_a_model_that_loads_slowly_holds_nobody_else_up(project):  # noqa: F811
    gw, _ = make_gw(project, [])
    loading, go = threading.Event(), threading.Event()
    gw._client_factory = lambda _n: (loading.set(), go.wait(10))[0]
    threading.Thread(target=gw._client_for, args=("m",), daemon=True).start()
    assert loading.wait(5)
    free = threading.Thread(target=gw.create, args=(None, "chat"), daemon=True)
    free.start()
    free.join(3)
    held = free.is_alive()
    go.set()
    assert not held


def test_teaching_it_a_task(phone, crew):
    from harness.teach import Teacher
    from tests.test_teach import STEPS, Fake
    crew.gw.teacher = Teacher(lambda: Fake(STEPS))
    phone.goto(crew.origin)
    phone.locator(".person", has_text="VaultOne").click()
    phone.get_by_text("Teach it a task").click()
    phone.get_by_text("Watching you.").wait_for()
    shot(phone, "8-teach")
    phone.locator("#teach-done").click()
    phone.locator("#teach").wait_for(state="hidden")
    said = phone.locator("#text").input_value()                             # nothing is sent before it is read
    assert 'Double-click button "Save"' in said and "skill_write" in said and not phone.locator(".msg.user").count()
    shot(phone, "9-taught")
    crew.gw.teacher = None
    phone.reload()
    phone.get_by_text("What can you do?").wait_for()
    assert not phone.get_by_text("Teach it a task").count()                 # a computer that cannot watch does not offer it


def test_an_agent_that_starts_on_events_says_so(phone, crew):
    f = Path(crew.gw.project.home, "agents", "coder.md")
    f.write_text(f.read_text(encoding="utf-8").replace("mode: agent", "mode: agent\non: {folder: incoming/*.pdf}\ntask: File it", 1), encoding="utf-8")
    phone.goto(crew.origin)
    phone.locator(".person", has_text="Coder").click()
    phone.locator("#talk-state", has_text="when a file lands in incoming").wait_for()
    phone.locator("#talk-who").click()
    phone.locator("#agent-page").get_by_text("Edit", exact=True).click()
    phone.locator("#a-folder").scroll_into_view_if_needed()
    assert phone.locator("#a-folder").input_value() == "incoming/*.pdf"
    shot(phone, "10-events")


def test_going_back_to_an_earlier_message(phone, crew):
    ws = Path(crew.gw.project.workspace)
    (ws / "plan.md").write_text("mine", encoding="utf-8")
    phone.goto(crew.origin)
    phone.locator(".person", has_text="VaultOne").click()
    for word in ("first", "second"):
        crew.script += [Response(text="", tool_calls=[ToolCall("write_file", {"path": "plan.md", "content": word})]), Response(text=f"{word} is written")]
        phone.locator("#text").fill(f"Write {word}")
        phone.locator("#send").click()
        phone.locator(".ask:not(.done) .approve").click()
        phone.locator(".msg.assistant", has_text=f"{word} is written").wait_for()
        phone.locator("#send:enabled").wait_for(state="attached")               # the answer is out a moment before the turn is over
    phone.evaluate("busy = true")
    phone.locator(".msg.user", has_text="Write second").click()
    phone.get_by_text("Still working. Stop it first").wait_for()                # a tap that did nothing said nothing
    phone.evaluate("busy = false")
    phone.locator(".msg.user", has_text="Write second").click()
    phone.locator(".back-to").wait_for()
    shot(phone, "11-back")
    phone.get_by_text("Chat only", exact=True).click()
    phone.locator(".msg.user", has_text="Write second").wait_for(state="detached")
    assert phone.locator("#text").input_value() == "Write second" and (ws / "plan.md").read_text() == "second"
    phone.locator(".msg.user", has_text="Write first").click()
    phone.get_by_text("Chat and files", exact=True).click()
    phone.locator(".msg.user").wait_for(state="detached", timeout=30_000)       # git, while other tests keep the disk busy
    assert (ws / "plan.md").read_text() == "mine"


def test_always_on_the_card_and_taking_it_back(phone, crew):
    phone.goto(crew.origin)
    phone.locator(".person", has_text="VaultOne").click()
    for n in (1, 2):
        crew.script += [Response(text="", tool_calls=[ToolCall("write_file", {"path": "week.md", "content": str(n)})]), Response(text=f"saved {n}")]
        phone.locator("#text").fill(f"Save {n}")
        phone.locator("#send").click()
        if n == 1:
            phone.get_by_text("From now on without asking: week.md").click()
            shot(phone, "12-always")
            phone.locator(".ask .approve").click()
        phone.locator(".msg.assistant", has_text=f"saved {n}").wait_for()
    assert phone.locator(".ask").count() == 1                               # the second time nobody was asked
    assert "write_file: week.md" in crew.gw.rules()["allowed"]
    assert crew.gw.rules({"forget": "write_file: week.md"})["allowed"] == []


def test_a_goal_goes_on_by_itself_and_takes_a_correction(phone, crew):
    go = threading.Event()
    phone.goto(crew.origin)
    phone.locator(".person", has_text="VaultOne").click()
    phone.get_by_text("Work until done").click()
    assert phone.locator("#text").input_value() == "/goal "
    crew.script += [Response(text="First part done."), Response(text="NOT YET: the second part"), Response(text="Second part done."),
                    lambda *_: go.wait(10) and Response(text="NOT YET: in blue"), Response(text="", tool_calls=[ToolCall("write_file", {"path": "parts.md", "content": "blue"})]), Response(text="Blue now."), Response(text="DONE: both parts, in blue")]
    phone.locator("#text").fill("/goal two parts")
    phone.locator("#send").click()
    phone.locator("#talk-state", has_text="Working on your goal, round 2").wait_for()
    shot(phone, "13-goal")
    phone.locator("#text").fill("In blue please")
    phone.locator("#send").click()
    phone.locator(".msg.user", has_text="In blue please").wait_for()
    go.set()
    phone.locator(".ask .approve").click()
    phone.locator(".msg.assistant", has_text="Goal done after 3 rounds").wait_for()
    shot(phone, "14-goal-done")
    phone.reload()
    phone.locator(".msg.assistant", has_text="Goal done after 3 rounds").wait_for()
    assert [m.split("\n")[0] for m in phone.locator(".msg.user").all_inner_texts()] == ["/goal two parts", "In blue please"]      # not what the harness told the model


def test_a_line_in_the_list_is_plain_words_without_marks_or_notes_for_the_record():
    from harness.gateway.roster import _preview
    assert _preview("Done — hook is now a **variation** of: - `one`\n- [two](http://x.y/z)") == "Done — hook is now a variation of: one two"
    assert _preview("Nothing to report [memory: journal.md: condensed] [the harness saw: 3 files read]") == "Nothing to report"
    assert _preview("2 * 3 - 1 is 5, see my__file") == "2 * 3 - 1 is 5, see my__file" and _preview("## Plan") == "Plan"
    assert _preview('{"say": "No sales yet.\\nThe \\"rose\\" bear waits", "do": []}') == 'No sales yet. The "rose" bear waits'
    assert _preview('{"say": "cut off in the mid') == "cut off in the mid" and _preview("now: *“how it began”* and *this*") == "now: “how it began” and this"


def test_the_studio_list_leaves_what_is_being_typed_and_survives_a_lost_connection(phone, crew):
    page = phone
    page.route("**/media/a.*", lambda r: r.fulfill(status=200, content_type="image/svg+xml", body="<svg xmlns='http://www.w3.org/2000/svg'/>"))
    page.goto(crew.origin)
    page.locator("#home-list .person").first.wait_for()
    page.evaluate("""async () => {
      const job = { id: "20261231-120000-aaaa", kind: "film", to: "_", title: "Tea", lines: [], created: 1, started: 1, finished: 2 };
      const made = { ...job, status: "done", opts: {}, videos: [{ shot: 0, file: "a.png", hook: "She pours" }] };
      window.real = api; window.studioLoads = 0;
      window.api = (m, path, body) => path !== "/api/studio" ? real(m, path, body) : (studioLoads++, window.lost ? Promise.reject(new Error("lost"))
        : Promise.resolve({ where: "", targets: ["_"], jobs: [made, { ...job, id: "20261231-130000-bbbb", status: "running", videos: [] }] }));
      const later = window.setTimeout;
      window.setTimeout = (f, ms, ...x) => ms === 20000 ? (window.tick = f, 0) : later(f, ms, ...x);
      currentTab = "media"; studioExpanded = true;
      await loadStudio();
      document.querySelector("#studio-jobs .touch input").value = "make her smile";
      tick();
    }""")
    assert page.evaluate("studioLoads") == 1 and page.evaluate("document.querySelector('#studio-jobs .touch input').value") == "make her smile"
    page.evaluate("async () => { document.querySelector('#studio-jobs .touch input').value = ''; window.lost = true; const was = tick; tick(); await new Promise((ok) => requestAnimationFrame(ok)); window.again = was !== tick; }")
    assert page.evaluate("studioLoads") == 2 and page.evaluate("again")


def test_what_an_agent_drew_stands_in_the_chat(phone, crew, tmp_path):
    (tmp_path / "poster" / "whiteboard").mkdir()
    (tmp_path / "poster" / "whiteboard" / "board.json").write_text(json.dumps([
        {"color": "#2e7d32", "size": 6, "points": [{"x": 60, "y": 20}, {"x": 60, "y": 90}]}, {"color": "url(#x)", "size": 4, "points": [{"x": 200, "y": 50}]},
        {"color": "red", "points": []}, "no stroke"]), encoding="utf-8")
    (tmp_path / "poster" / "sun.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50" onload="parent.HACK=1"><script>parent.HACK=1</script><circle cx="50" cy="25" r="20" fill="orange"/></svg>', encoding="utf-8")
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text="Poster").click()
    phone.evaluate("add(rich('I drew in `whiteboard/board.json`, in whiteboard/board.json and `![so](sun.svg)`.'))")
    assert phone.locator("#log .drawing").count() == 0                                   # naming a file is not showing it
    phone.evaluate("add(rich('Look:\\n\\n![a pine](whiteboard/board.json)\\n\\n![the sun](sun.svg) ![gone](old.svg)'))")
    phone.locator("#log svg.board").wait_for()
    phone.locator("#log img.board").wait_for()
    phone.locator("#log .drawing", has_text="old.svg is not there").wait_for()
    assert phone.locator("#log .board polyline").evaluate_all("x => x.map(e => e.getAttribute('stroke'))") == ["#2e7d32", "#111"]
    assert phone.locator("#log img.board").evaluate("e => e.decode().then(() => e.naturalWidth > 0)") and phone.evaluate("window.HACK === undefined")
    assert phone.evaluate("[board('{}'), board('[]'), board('no'), board('[1, null]')].every((x) => x === null)")
    assert phone.locator(".msg.assistant").last.inner_text().split() == ["Look:", "old.svg", "is", "not", "there"]
    phone.wrong[:] = [w for w in phone.wrong if "404" not in w]                          # the browser's own line about the file that is gone
    shot(phone, "whiteboard")
    phone.locator("#log svg.board").click()
    phone.locator("#viewer svg.board").wait_for()


def test_a_drawing_on_nothing_is_sent_on_white(phone, crew):
    phone.goto(crew.origin)
    phone.locator("#home-list .person").first.wait_for()
    assert phone.evaluate("""async () => {
        const c = document.createElement("canvas"); c.width = c.height = 40;
        c.getContext("2d").fillRect(18, 0, 4, 40);
        const sent = await shrink(await new Promise((r) => c.toBlob(r)));
        const bmp = await createImageBitmap(new Blob([Uint8Array.from(atob(sent), (x) => x.charCodeAt(0))]));
        const see = document.createElement("canvas"); see.width = see.height = 40;
        const x = see.getContext("2d"); x.drawImage(bmp, 0, 0);
        return x.getImageData(4, 20, 1, 1).data[0] > 240 && x.getImageData(20, 20, 1, 1).data[0] < 60;
    }""")


def test_a_chat_whose_first_message_was_refused_greets_you_again(phone, crew):
    crew.gw.bare = True
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text="VaultOne").click()
    assert phone.locator("#talk-state").inner_text() == "Has no model yet"          # it said "Ready"
    phone.locator("#text").fill("hello there")
    phone.locator("#send").click()
    phone.get_by_text("has no model of its own yet").wait_for()
    phone.wrong.clear()                                                               # the refusal itself
    crew.gw.bare = False
    phone.reload()
    phone.locator("#log .hello h2", has_text="VaultOne").wait_for()                   # nothing at all stood there
    phone.locator("#text").fill("hello again")
    phone.locator("#send").click()
    phone.locator("#log .msg.user", has_text="hello again").wait_for()
    assert not phone.locator("#log .hello").count()


def test_sealed_agents_in_one_room_each_have_a_chat_and_a_group_with_you(phone, crew):
    from harness.room import Room
    home = crew.gw.project.home
    for name in ("vale", "moss"):
        _agent(Path(home), name, f"---\nisolated: true\nroom: den\nevery: 4h\ntask: Free time.\n---\nYou are {name}.")
    Room(home, "den", "vale").post("Fog is a cloud that **touches** the ground.")
    looked = []
    crew.gw.scheduler = type("S", (), {"running": None, "jobs": [], "look": lambda self: looked.append(1), "next_run": lambda self, j: None})()
    phone.goto(crew.origin)
    people = phone.locator("#home-list .person b")
    people.get_by_text("Vale & Moss").or_(people.get_by_text("Moss & Vale")).wait_for()
    assert people.get_by_text("Moss 🔒", exact=True).count() == 1 and people.get_by_text("Vale 🔒", exact=True).count() == 1
    people.get_by_text(" & ").click()
    phone.locator("#log .msg.assistant strong, #log .msg.assistant b").get_by_text("touches").wait_for()
    assert not phone.locator("#voice").is_visible() and not phone.locator("#new").is_visible()
    phone.fill("#text", "Hi both of you")
    phone.click("#send")
    phone.locator("#log .msg.user", has_text="Hi both of you").wait_for()
    assert looked and Room(home, "den", "vale").called() and Room(home, "den", "moss").called()
    Room(home, "den", "moss").post("Hi! A hill can be inside a cloud.")
    phone.evaluate("refreshHome()")
    phone.locator("#log .msg.assistant", has_text="inside a cloud").wait_for()
    assert "Moss" in phone.locator("#log .by").last.inner_text()
    shot(phone, "group")
    phone.reload()
    phone.locator("#log .msg.user", has_text="Hi both of you").wait_for()
