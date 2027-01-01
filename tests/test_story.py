"""A story is written ending first and read by somebody who wants to scroll on."""
import json

from harness import crew, story


def _said(*says):
    return json.dumps({"title": "Otto", "logline": "x", "hooks": ["a"], "stake": "he is seen", "why": "check your fridge", "lines": [{"say": s, "see": "the fridge"} for s in says]})


FLAT = _said("Otto lives in a fridge.", "He turns on the light.", "He likes the milk.", "He likes the eggs.", "He sits on the butter.", "", "The lamp is warm.", "He sleeps.")
GOOD = _said("Never open your fridge at three a.m.", "Otto has one second to hit the light.", "So he runs.", "But last night she opened it eleven times.", "He ran ten times.", "", "She wasn't hungry.",
             "So next time, knock first.")


def _viewer(stay, **k):
    return json.dumps({"lines": [{"n": i + 1, "waiting_for": "the light", "got": "a laugh", "stay": s} for i, s in enumerate(stay)], "guessed_at": 0, "send": "my sister", "fix": [], **k})


def _model(stories, viewers, ideas):
    """A model that answers by what it is asked."""
    asked = []

    def ask(q):
        asked.append(q)
        if q.startswith("You invent"):
            return ideas
        if q.startswith("Tell this story"):
            return "TOLD"
        return viewers.pop(0) if q.startswith("You are on the sofa") else stories.pop(0)
    return ask, asked


def test_the_version_the_viewer_watches_longer_wins():
    ideas = json.dumps({"ideas": [{"ending": "a", "story": "one strong leg", "stop": 10, "wait": 10, "send": 1}, {"ending": "b", "story": "she knits", "stop": 7, "wait": 7, "send": 7}]})
    bad, good = _viewer([90, 60, 50, 40, 30, 30, 20, 10], fix=["line 2: give him a clock"]), _viewer([95, 95, 92, 92, 90, 90, 88, 88])
    ask, asked = _model([FLAT, "no json", GOOD], [bad, good, bad, good, good, bad], ideas)                # one viewer in three is wrong each time
    d = story.write(ask, "a man in a fridge", "stop motion")
    told, wrote = ([q for q in asked if q.startswith(x)] for x in ("Tell this", "You write"))
    assert "she knits" in told[0] and "one strong leg" in told[1] and "TOLD" in wrote[0]                  # one weak leg and an idea falls behind
    assert "give him a clock" in wrote[2] and "leaves at line 2" in wrote[2] and "Nothing turns" in wrote[2]
    assert d["lines"][0]["say"].startswith("Never open") and d["scroll"]["end"] == 88 and len(wrote) == 3 # good enough: no third round
    assert "SAY: (silence)" in story.filmed(d) and "knock first" in story.filmed(d)


def test_a_worse_rewrite_or_no_answer_keeps_the_first():
    ask, _ = _model([GOOD, FLAT, "sorry"], [_viewer([70] * 8)] * 3 + [_viewer([80] * 8)] * 3, "no json")
    d = story.write(ask, "", "film")
    assert "knock first" in d["lines"][-1]["say"] and d["scroll"]["end"] == 70
    assert story.scroll(json.loads(GOOD), lambda q: "I like it") == {}


def test_a_giant_and_a_child_have_their_own_height():
    b = crew.read(json.dumps({"cast": [{"id": "girl", "look": "a girl", "tall": 14}, {"id": "otto", "look": "a man"}], "place": {"look": "a fridge"},
                              "shots": [{"who": ["girl"], "action": "x", "marks": [{"who": "girl", "z": 7, "y": -9}]}]}))
    assert b["cast"][0]["tall"] == 14 and "tall" not in b["cast"][1] and b["shots"][0]["marks"][0]["y"] == -9


def test_but_and_so_glued_to_every_line_is_sent_back():
    d = json.loads(_said("Never open that.", "But it burns.", "So he runs.", "But he falls.", "So he hides.", "", "But it was fake.", "So he laughs."))
    assert any("Too many lines begin" in x for x in story.weak(d)) and not any("Too many" in x for x in story.weak(json.loads(GOOD)))


def test_a_viewer_who_answers_in_words_when_it_was_guessed_does_not_end_the_story():
    for said, line in (("never", 0), ("line 2", 2), ([3], 3), (None, 0)):
        assert story.scroll(json.loads(GOOD), lambda q, said=said: _viewer([70] * 8, guessed_at=said))["guessed"] == line
