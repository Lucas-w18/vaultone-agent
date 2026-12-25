"""One brief, said to each model the way its makers ask, with the same words for the same person in every shot."""
import json

import pytest

from harness import crew

BRIEF = {"title": "Late", "logline": "A driver comes in.", "medium": "Film", "cast": [
    {"id": "Ana", "look": "a woman of about 45, auburn hair tied back, in a mint dress", "voice": "low, unhurried, American"},
    {"id": "tom", "look": "a man of about 55, short beard, navy jacket"}],
    "place": {"look": "a small diner, teal counter, red stools", "when": "night after rain", "light": "warm lamps above the counter, dark corners", "sound": "a fridge hum"},
    "camera": {"lens": "35mm, the room stays readable", "stock": "35mm film, fine grain", "palette": "teal, dark red, cream"},
    "shots": [{"size": "Wide", "angle": "eye level", "move": "crane down", "who": ["tom"], "action": "he walks to the door, then stops", "seconds": "5"},
              {"size": "close-up", "angle": "low", "move": "Arc 180 slowly", "who": ["ana", "ghost"], "start": "she holds a cup", "action": "she looks up, then smiles",
               "line": "You're late.", "speaker": "Ana", "seconds": 40}], "constant": ["the mint dress"]}


def brief(**k):
    return crew.read("Here it is:\n```json\n" + json.dumps({**BRIEF, **k}) + "\n```")


def test_an_answer_becomes_a_brief_the_studio_can_film():
    b = brief()
    assert b["medium"] == "film" and [s["size"] for s in b["shots"]] == ["wide shot", "close-up"]
    s = b["shots"][1]
    assert (s["angle"], s["move"], s["who"], s["seconds"], s["speaker"]) == ("low angle", "arc 180", ["ana"], 10.0, "ana")
    for wrong, why in (({"shots": []}, "no shots"), ({"place": {}}, "no place")):
        with pytest.raises(ValueError, match=why):
            brief(**wrong)
    with pytest.raises(ValueError, match="not JSON"):
        crew.read("sorry")


def test_ltx_gets_one_paragraph_with_the_move_the_words_and_the_sound_and_no_tags():
    b = brief()
    v = crew.video(b, 1)
    assert "\n" not in v and v.startswith("A close-up") and 'says: "You\'re late."' in v and "half a circle around the woman of about 45" in v
    assert "fridge hum, no music" in v and "auburn hair" in v and "mint dress" in v
    assert not any(x in v for x in ("@", "[", "{", "Audio:", "Camera:", "..", " ."))


def test_a_still_says_what_it_is_first_and_the_camera_last():
    b = brief()
    s = crew.still(b, 1)
    assert s.startswith("Film still, close-up, low angle: a woman of about 45") and s.endswith("fine grain.") and "soft highlights" in s
    assert "8K" not in s and "masterpiece" not in s
    assert "Real skin" in s and "Real skin" not in crew.still(brief(medium="anime"), 1)


def test_the_sheets_show_three_views_on_grey_and_an_empty_place():
    b = brief()
    c, p = crew.sheet_panels(b["cast"][0]["look"]), crew.location_sheet(b)
    assert list(c) == ["plain", "face", "front", "back"] and all("mid-grey" in x and "auburn hair" in x for x in c.values())
    assert "from behind" in c["back"] and "image 1" not in c["face"]
    assert "without people" in p and "teal counter" in p and "auburn" not in p
    assert "mint" not in crew.scene_look(b) and "mint dress" in crew.sheet(b)


def test_an_agent_gets_terms_the_form_and_the_text_for_each_model(tmp_path):
    from harness.models.types import ToolCall
    from harness.tools import Dispatcher
    d = Dispatcher(str(tmp_path), None, jail=str(tmp_path), media={"x": 1}, allowed_tools=("film_brief",))
    go = lambda **a: d.execute(ToolCall("film_brief", a))                 # noqa: E731
    assert "underlight" in go(look_up="scary").content and "logline" in go().content
    r = go(brief=BRIEF)
    assert not r.is_error and 'rig "arc 180"' in r.content and "Character sheet of tom" in r.content and "Location sheet" in r.content
    assert go(brief={"shots": []}).is_error


def test_every_move_in_a_brief_is_a_rig_on_the_3d_stage():
    from pathlib import Path
    stage = (Path(crew.__file__).parent / "builtin_skills" / "code-video" / "scripts" / "blockout.html").read_text(encoding="utf-8")
    assert [m for m in crew.MOVES if f'"{m}"' not in stage] == []


def test_the_set_and_the_marks_survive_a_models_slips_and_carry_over_between_shots():
    b = brief(set=[{"thing": "counter", "x": "1", "w": 4, "h": 1, "d": .7, "colour": "cream"}, {"thing": "ghost wall", "w": 3, "h": 0, "d": 1}, "a stool"], shots=[
        {"size": "wide shot", "who": ["ana", "tom"], "action": "x", "marks": [{"who": "Ana", "x": -1, "z": 999, "pose": "sitting"}]},
        {"size": "medium", "angle": "over the shoulder", "who": ["tom", "ana"], "focus": "ana", "action": "y"}])
    assert [(p["thing"], p["x"], p["colour"]) for p in b["set"]] == [("counter", 1.0, "#9a948c")] and b["lens"] == 35
    one, two = b["shots"][0]["marks"], {m["who"]: m for m in b["shots"][1]["marks"]}
    assert one[0]["pose"] == "sit" and one[0]["z"] == 40 and all(m["lead"] for m in one)
    assert two["ana"]["x"] == -1 and two["ana"]["lead"] and not two["tom"]["lead"]
    assert crew.read(json.dumps(b))["shots"][1]["marks"] == b["shots"][1]["marks"]      # a brief read twice, as the phone sends it back


def test_the_sounds_are_listed_for_the_mix_and_a_shot_can_go_on():
    b = brief(place={"look": "a bar", "sounds": ["rain on a window", ""]}, shots=[
        {"action": "x", "join": "continue", "sounds": [{"what": "a cup put down", "at": "2"}, {"at": 1}, "thud"]}, {"action": "y", "join": "Continue"}, {"action": "z"}])
    assert crew.bed(b) == ["rain on a window"] and b["shots"][0]["sounds"] == [{"what": "a cup put down", "at": 2.0}]
    assert [s["join"] for s in b["shots"]] == ["cut", "continue", "cut"] and "a cup put down, rain on a window, no music" in crew.video(b, 0)
    assert crew.bed(brief()) == ["a fridge hum"]            # a brief from before


def test_somebody_who_walks_starts_the_next_shot_where_they_ended():
    b = brief(shots=[{"who": ["ana"], "action": "x", "marks": [{"who": "ana", "x": 0, "pose": "walk", "to": {"x": 2, "pose": "sitting", "z": "?"}}]},
                     {"who": ["ana"], "action": "y"}, {"who": ["ana"], "action": "z", "marks": [{"who": "ana", "x": 1, "to": "there"}]}])
    m = [s["marks"][0] for s in b["shots"]]
    assert m[0]["to"] == {"x": 2.0, "z": 0.0, "pose": "sit"} and (m[1]["x"], m[1]["pose"]) == (2.0, "sit") and "to" not in m[1] and "to" not in m[2]


def test_cuts_go_in_steps_and_the_camera_never_turns_back_on_itself():
    def shots(*rows):
        return [(s["size"], s["move"]) for s in brief(shots=[{"size": z, "move": m, "action": "x"} for z, m in rows])["shots"]]
    assert shots(("extreme wide shot", "push in"), ("extreme close-up", "pull back")) == [("extreme wide shot", "push in"), ("medium close-up", "static")]
    assert shots(("wide shot", "static"), ("medium shot", "static"), ("close-up", "static")) == [("wide shot", "static"), ("medium shot", "push in"), ("close-up", "static")]


def test_the_moving_picture_is_told_only_what_moves():
    b = brief(shots=[{"size": "wide", "who": ["ana", "tom"], "focus": "tom", "move": "arc 180", "action": "Ana turns, then Tom's hand stops", "line": "You're late.", "speaker": "ana"}])
    m = crew.motion(b, 0)
    assert "The woman turns, then the man's hand stops." in m and "half a circle around the man" in m and 'The woman says, in a voice that is low, unhurried, American: "You\'re late."' in m
    assert "diner" not in m and "lamps" not in m and "mint" not in m and "35mm" not in m and m.startswith("One continuous shot without cuts")


# ── the editor's check ──────────────────────────────────────────────────────
def cut(*shots, light="daylight", **k):
    """A plan nothing is wrong with, but for what a test puts into it."""
    base = [{"size": "medium shot", "who": ["ana", "tom"], "seconds": 5}, {"size": "wide shot", "who": ["ana", "tom"], "seconds": 6},
            {"size": "close-up", "who": ["ana"], "seconds": 3}, {"size": "medium close-up", "who": ["tom"], "seconds": 4}]
    rows = [{"action": "x", "move": "arc 180", **a, **b} for a, b in zip(base, [*shots, *[{}] * 4], strict=False)]
    return brief(place={"look": "a bar", "light": light}, shots=rows, **k)


def test_the_editor_finds_nothing_in_a_good_plan():
    assert crew.check(cut()) == [] and "editor" not in crew.sheet(cut())


@pytest.mark.parametrize("plan, said", [
    (dict(shots=[{"size": "wide shot"}, {"size": "medium shot"}]), "Shot 1 is a wide shot"),
    (dict(shots=[{"marks": [{"who": "ana", "x": 0}, {"who": "tom", "x": 1}]}, {"marks": [{"who": "ana", "x": 0}, {"who": "tom", "x": 3}]}]), 'tom jumps between shot 1 and shot 2. Either let it happen in shot 1: "to": {"x": 3.0'),
    (dict(shots=[{"action": "Tom walks to the bar"}]), "Somebody walks in shot 1"),
    (dict(shots=[{"action": "Ana sits down on a stool"}]), "Somebody sits down in shot 1"),
    (dict(shots=[{"action": "Tom hands her the cup", "marks": [{"who": "ana", "x": 0}, {"who": "tom", "x": 2.5}]}]), "2.5 m apart and can't reach"),
    (dict(shots=[{"action": "he sits then stands then turns then nods then waves"}]), "Shot 1 needs about 7 seconds for its action"),
    (dict(shots=[{"line": "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"}]), "Shot 1 needs about 7 seconds for its words"),
    (dict(shots=[{"size": "medium close-up", "who": ["tom"]}] * 2), "Shots 1 and 2 are the same picture"),
    (dict(light="a neon sign outside", set=[{"thing": "counter", "w": 4, "h": 1, "d": 1}]), "The light comes from a sign, but the set has none"),
    (dict(light="soft and warm"), "The light has no source"),
    (dict(shots=[{}, {}, {}, {"size": "medium shot"}]), "tom is never seen closer than a medium shot"),
    (dict(shots=[{"seconds": 4}] * 4), "Every shot lasts 4 seconds"),
    (dict(shots=[{"move": "push in"}] * 3), "3 of 4 shots push in"),
])
def test_the_editor_says_what_is_wrong_and_what_to_do(plan, said):
    found = crew.check(cut(*plan.pop("shots", []), **plan))
    assert len(found) == 1 and said in found[0], found


def test_a_plan_after_a_reel_keeps_the_reels_cut_but_not_a_jump():
    b = cut({"size": "wide shot", "seconds": 4, "marks": [{"who": "tom", "x": 0}]}, {"size": "medium shot", "seconds": 4, "marks": [{"who": "tom", "x": 4}]}, {"seconds": 4}, {"seconds": 4})
    assert len(crew.check(b)) == 3 and [x[:9] for x in crew.check(b, shape=False)] == ["tom jumps"]


def test_words_about_hands_make_a_picture_of_hands():
    hands = lambda **s: brief(shots=[{"size": "extreme close-up", "who": ["ana"], **s}])["shots"][0]["hands"]     # noqa: E731
    assert hands(action="her fingers close on the keys") and hands(action="she turns the cup", focus="hands")
    assert not hands(action="she lifts her hand to her face") and not hands(action="her hand drops", size="close-up", line="No.") and not hands(action="her hand drops", size="medium shot")


def test_the_model_gets_one_second_go_whatever_was_wrong():
    ask = lambda *a: (lambda q, said=list(a): said.pop(0))                    # noqa: E731
    with pytest.raises(ValueError):
        crew.plan(ask("nothing", "nothing", json.dumps(BRIEF)), "q")
    b = json.dumps({**BRIEF, "place": {**BRIEF["place"], "light": "soft"}})
    assert crew.plan(ask("nothing", b), "q")["place"]["light"] == "soft"          # two answers are all there is

    def dead(q, said=[b]):                                                    # noqa: B006
        if not said:
            raise RuntimeError("the model server is gone")
        return said.pop()
    assert crew.plan(dead, "q")["title"] == "Late"


def test_what_a_person_moves_in_3d_goes_into_the_plan_and_nothing_else_does():
    import copy
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "a cook"}, {"id": "b", "look": "a guest"}], "place": {"look": "a bar", "light": "a lamp"}, "set": [{"thing": "lamp", "w": 1, "h": 1, "d": 1}],
                              "shots": [{"size": "medium shot", "move": "static", "who": ["a", "b"], "action": "She waits", "marks": [{"who": "a", "x": 0, "z": 0}, {"who": "b", "x": 1, "z": 0}], "seconds": 4},
                                        {"size": "close-up", "move": "push in", "who": ["a"], "action": "She looks up", "marks": [{"who": "a", "x": 0, "z": 0}], "seconds": 3}]}))
    assert crew.moved(b, b) == b                         # opening and saving changes nothing
    new = copy.deepcopy(b)
    new["set"][0].update(x=2, thing="a famous logo")
    new["shots"][0].update(size="wide shot", own=True, action="something else")
    new["shots"][0]["marks"][1]["x"] = 1.5
    new["shots"][1].update(lens=85, move="static", own=True, camera={"at": [0, 1.5, 3], "aim": [0, 1.5, 0], "to": {"at": [0, 1.5, 1], "aim": [0, 1.5, 0]}})
    out = crew.moved(b, new)
    one, two = out["shots"]
    assert out["set"][0]["x"] == 2 and out["set"][0]["thing"] == "lamp" and one["size"] == "wide shot" and one["action"] == "She waits" and one["marks"][1]["x"] == 1.5
    assert two["lens"] == 85 and two["camera"]["to"]["at"] == [0, 1.5, 1] and two["move"] == "push in"            # the way of the camera has a name for the video model
    assert crew.moved(out, out) == out
    still = copy.deepcopy(b)
    still["shots"][1].update(move="static", own=True)
    assert crew.moved(b, still)["shots"][1]["move"] == "static"                    # two still shots in a row: the rule against it gives way to a person's choice


def test_a_broken_plan_is_refused():
    import copy

    import pytest
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "a cook"}], "place": {"look": "a bar"}, "set": [{"thing": "lamp", "w": 1, "h": 1, "d": 1}],
                              "shots": [{"size": z, "who": ["a"], "action": "She waits", "marks": [{"who": "a", "x": 0, "z": 0}]} for z in ("medium shot", "close-up")]}))
    jump, gone, short, empty = (copy.deepcopy(b) for _ in range(4))
    jump["shots"][1]["marks"][0]["x"] = 3
    gone["shots"][0]["marks"] = []
    short["shots"].pop()
    for bad, why in ((jump, "a jumps between shot 1 and shot 2"), (gone, "missing"), (short, "another film"), ({}, "not complete"), ({**empty, "set": [{}]}, "not complete")):
        with pytest.raises(ValueError, match=why):
            crew.moved(b, bad)
    odd = copy.deepcopy(b)
    odd["shots"][0]["camera"] = {"at": [0, 1, "x"], "aim": [0, 1, -2]}
    assert crew.moved(b, odd)["shots"][0]["camera"]["at"] == [0, 1, 0]
    odd["shots"][0]["camera"] = {"at": [0, 1], "aim": None}
    assert "camera" not in crew.moved(b, odd)["shots"][0]


def test_the_way_of_a_camera_placed_by_hand_gets_the_nearest_name():
    at = lambda *p: {"at": list(p), "aim": [0, 1.5, 0]}                                # noqa: E731
    for end, name in ((at(0, 1.5, 3), "static"), (at(0, 1.5, 1), "push in"), (at(0, 1.5, 5), "pull back"), (at(0, 4, 3), "crane up"), (at(3, 1.5, 0), "arc 180"),
                      ({"at": [2, 1.5, 3], "aim": [2, 1.5, 0]}, "side tracking")):
        assert crew._path(at(0, 1.5, 3), end) == name


def test_somebody_who_starts_with_a_number_gets_a_noun_and_lists_become_words():
    b = crew.read(json.dumps({"cast": [{"id": "Baker", "look": "23, slight build, dark hair"}], "place": {"look": "a bakery", "sounds": ["an oven"]}, "camera": {"palette": ["gold", "blue"]},
                              "shots": [{"size": "close-up", "who": ["baker"], "action": "x"}]}))
    assert b["cast"][0]["look"] == "a baker of 23, slight build, dark hair" and crew.called(b, "baker") == "the baker"
    assert b["camera"]["palette"] == "gold, blue" and b["place"]["sounds"] == ["an oven"]


def test_the_first_frame_does_not_name_people_who_are_not_in_it():
    b = crew.read(json.dumps({"cast": [{"id": "nora", "look": "a woman of 62"}, {"id": "dan", "look": "a man of 28"}], "place": {"look": "a bakery"},
                              "shots": [{"size": "close-up", "who": ["nora"], "action": "x", "start": "Nora holds a loaf. Dan stands across from her."},
                                        {"size": "wide shot", "who": ["nora", "dan"], "action": "x", "start": "Nora holds a loaf. Dan stands across from her."}]}))
    assert crew.start(b, 0) == "the woman holds a loaf." and "the man stands across" in crew.start(b, 1)


def test_a_close_up_of_a_face_is_not_asked_to_show_hands_and_steps():
    shot = {"who": ["a"], "action": "a steps forward then taps the crust", "seconds": 6}
    said = lambda size: [x for x in crew.check(crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "y"}, "shots": [{**shot, "size": size}]}))) if "needs more room" in x]      # noqa: E731
    assert said("close-up") and not said("medium shot")


def test_somebody_who_speaks_shows_the_mouth():
    said = lambda angle: any("hides the mouth" in x for x in crew.check(crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "y"}, "shots": [     # noqa: E731
        {"size": "close-up", "angle": angle, "who": ["a"], "action": "a looks up", "line": "Yes.", "seconds": 4}]}))))
    assert said("side view") and not said("eye level")


def test_a_person_whose_name_is_a_job_is_not_called_the_the():
    b = crew.read(json.dumps({"cast": [{"id": "baker", "look": "a baker of 23"}], "place": {"look": "y"}, "shots": [{"size": "wide shot", "who": ["baker"], "action": "The baker looks up, then baker smiles"}]}))
    assert crew.nameless(b, b["shots"][0]["action"]) == "the baker looks up, then the baker smiles"
