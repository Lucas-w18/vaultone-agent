"""Quick brief: the talk a pair of earbuds can hold, and what a pinch can never do."""
import json
import threading
import time

import pytest

from harness import inbox
from harness.gateway import gesture
from harness.models.types import Response
from tests.test_gateway import make_gw, project  # noqa: F401


def answer(say, *options):
    return Response(text="Thinking about it.\n" + json.dumps({"say": say, "options": list(options)}))


@pytest.fixture()
def talk(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gesture.Voice, "speak", lambda self, text: None)
    script = []
    gw, holder = make_gw(project, script)
    g = gw.gesture

    def press(do):
        return g.call({"do": do, "id": g.now["id"]})

    def heard():
        """What the phone hears once the captain has thought."""
        for _ in range(400):
            now = press("look")
            if now["state"] != "think":
                return now
            time.sleep(.02)
        raise AssertionError("still thinking")
    return type("Talk", (), {"gw": gw, "g": g, "press": staticmethod(press), "heard": staticmethod(heard), "script": script, "holder": holder})


def told(t):
    return [m["content"] for m in t.g.live.session.messages if m["role"] == "user"]


def test_one_thing_is_a_yes_or_no_and_a_yes_gets_it_done(talk):
    talk.script += [answer("The film is ready.", "Send it to your phone"), answer("Sent.")]
    assert talk.press("wake")["state"] == "think"
    now = talk.heard()
    assert now["say"] == "The film is ready. Should I send it to your phone? Two, yes. Three, no."
    assert "on it" in talk.press("yes")["say"]
    end = talk.heard()                             # nothing left to decide: it says so and turns itself off
    assert end["say"] == "Sent." and end["state"] == "asleep"
    assert "They chose: Send it to your phone. Do it now." in told(talk)[-1]


def test_several_things_are_all_told_first_then_asked_one_by_one(talk):
    talk.script += [answer("Two bear stories did well.", "Make a new one", "Fix the last one", "Stop for today"), answer("Fixed.")]
    talk.press("wake")
    assert talk.heard()["say"] == ("Two bear stories did well. You can choose. Make a new one. Fix the last one. Or: Stop for today. "
                                   "One by one now. Make a new one? Two, yes. Three, no.")
    assert talk.press("no")["say"] == "Fix the last one? Two, yes. Three, no."
    talk.press("yes")
    talk.heard()
    assert "They chose: Fix the last one." in told(talk)[-1]


def test_no_to_everything_offers_others_and_a_last_no_goes_to_sleep(talk):
    talk.script += [answer("An idea.", "Paint it red"), answer("Others.", "Paint it blue", "Leave it"), answer("x")]
    talk.press("wake")
    talk.heard()
    assert talk.press("no")["say"].startswith("Want other options?")
    talk.press("yes")
    assert "Paint it blue" in talk.heard()["say"] and "They want none of these: Paint it red" in told(talk)[-1]
    talk.press("no"), talk.press("no")
    assert talk.press("no")["state"] == "asleep"


def test_a_late_or_double_press_answers_nothing(talk):
    talk.script += [answer("Choose.", "A thing", "B thing")]
    talk.press("wake")
    old = talk.heard()["id"]
    now = talk.press("no")
    assert talk.g.call({"do": "yes", "id": old})["id"] == now["id"] and talk.g.step == "pick"
    with pytest.raises(ValueError):
        talk.g.call({"do": "buy"})


def test_an_agents_question_is_answered_with_its_own_choices(talk, monkeypatch):
    inbox_question = {"id": "m1", "from": "scout", "text": "Which one first?", "options": ["News", "Models"], "question": True}
    left, sent = [inbox_question], []
    monkeypatch.setattr(inbox, "unread", lambda *a: list(left))
    monkeypatch.setattr(talk.gw, "answer_message", lambda mid, form: (sent.append((mid, form)), left.clear()))
    assert talk.press("wake")["say"].startswith("On. scout asks: Which one first? You can choose. News. Or: Models.")
    talk.press("no")
    end = talk.press("yes")
    assert end["say"] == "Passed on. That was all." and end["state"] == "asleep" and talk.g.live is None     # no thinking for it
    assert sent == [("m1", {"option": 1, "wake": True})]


def pend(t, tool, **arguments):
    from harness.gateway.core import Pending
    p = Pending("p" + tool, "s", time.monotonic() + 60, {"tool": tool, "arguments": arguments, "reason": "outside its folder"})
    t.gw._pending[p.id] = p
    return p


def test_an_approval_needs_two_different_gestures(talk):
    p = pend(talk, "read_file", path="notes.txt")
    assert "Allow it?" in talk.press("wake")["say"]
    assert "three pinches allow it" in talk.press("yes")["say"]
    talk.press("yes")                               # the habit: it stops it
    assert p.event.is_set() and not p.approved
    talk.gw._pending.clear()
    p = pend(talk, "list_dir", path="films")
    talk.press("wake"), talk.press("yes"), talk.press("no")
    assert p.approved


@pytest.mark.parametrize(("tool", "arguments"), [("queue_post", {"text": "hi"}), ("bash", {"command": "rm -rf films"}), ("bash", {"command": "git push"}),
                                                 ("send_money", {}), ("bash", {"command": "x" * 200})])
def test_posting_money_deleting_and_what_is_too_long_to_hear_wait_for_the_screen(talk, tool, arguments):
    p = pend(talk, tool, **arguments)
    talk.script += [answer("All quiet.")]
    assert "needs your screen" in talk.press("wake")["say"]
    talk.heard(), talk.press("yes")
    assert not p.event.is_set()


def test_going_to_sleep_keeps_the_question_and_runs_nothing(talk):
    talk.script += [answer("An idea.", "Paint it red")]
    talk.press("wake")
    talk.heard()
    talk.press("sleep")
    before = len(told(talk))
    assert "Paint it red" in talk.press("wake")["say"] or "paint it red" in talk.press("look")["say"]
    assert len(told(talk)) == before
    talk.g.result, talk.g.item = {"kind": "captain", "at": time.monotonic() - gesture.KEEP - 1, "say": "Old.", "options": ["Old thing"]}, {}
    talk.script += [answer("A fresh look.")]
    talk.press("wake")
    assert talk.heard()["say"] == "A fresh look."


def test_a_chat_that_is_being_answered_goes_first(talk):
    talk.script += [answer("Now it is my turn.")]
    talk.gw._busy.acquire()
    talk.press("wake")
    threading.Timer(.3, talk.gw._busy.release).start()
    assert talk.heard()["say"].startswith("Now it is my turn.")


def test_the_captain_cannot_post_spend_run_or_change_files(talk):
    talk.script += [answer("x")]
    talk.press("wake")
    talk.heard()
    offered = {t["name"] for t in talk.holder["client"].tools_seen[-1]}
    assert {"web_search", "send", "board_post", "studio_start"} <= offered
    assert not offered & {"bash", "write_file", "edit_file", "queue_post", "reply_comment", "browser_act", "delegate"}


@pytest.mark.parametrize(("text", "say", "options"), [
    ('```json\n{"say": "Hi **there**", "options": ["One.", "One", 3, "Two"]}\n```', "Hi there", ["One", "Two"]),
    ('{"say": "It is done. Shall I go on?", "options": ["Go on"]}', "It is done.", ["Go on"]),
    ("Just words, see https://x.y/z", "Just words, see a link", []), ("", "I have no answer to that.", []), ('{"say": ""}', '"say": ""', [])])
def test_whatever_the_model_writes_becomes_something_to_hear(text, say, options):
    assert gesture.card(text) == {"say": say, "options": options}


def test_a_spoken_line_has_no_way_out_of_its_folder(talk):
    from harness.gateway import GatewayError
    with pytest.raises(GatewayError):
        talk.gw.gesture_voice("../../gateway_token")


def test_closing_the_app_does_not_wait_for_a_line_being_spoken(tmp_path, monkeypatch):
    from harness.gateway.gesture import Voice
    voice, speaking, go = Voice(str(tmp_path)), threading.Event(), threading.Event()
    monkeypatch.setattr(voice, "_make", lambda *a: (speaking.set(), go.wait(10)))
    t = threading.Thread(target=voice.speak, args=("hello",))
    t.start()
    assert speaking.wait(5)
    began = time.monotonic()
    voice.rest(now=True)
    assert time.monotonic() - began < 1
    go.set()
    t.join(5)


def test_failed_speech_leaves_no_partial_recording(tmp_path, monkeypatch):
    from pathlib import Path
    voice = gesture.Voice(str(tmp_path))

    def failed(text, path):
        Path(path).write_bytes(b"unfinished")
        raise RuntimeError("voice stopped")
    monkeypatch.setattr(voice, "_make", failed)
    assert voice.speak("hello") is None
    assert not Path(voice.path("new")).exists()


def test_a_busy_old_recording_does_not_break_the_new_one(tmp_path, monkeypatch):
    from pathlib import Path
    voice = gesture.Voice(str(tmp_path))
    monkeypatch.setattr(gesture, "VOICES", 1)
    monkeypatch.setattr(voice, "_make", lambda text, path: Path(path).write_bytes(text.encode()))
    old = voice.path(voice.speak("one"))
    gesture.os.utime(old, (100, 100))

    def busy(path):
        raise PermissionError(path)
    monkeypatch.setattr(gesture.os, "remove", busy)
    assert voice.speak("two") == voice.key("two")
