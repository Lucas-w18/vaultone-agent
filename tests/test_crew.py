"""One brief, said to each model the way its makers ask, with the same words for the same person in every shot."""
import json
import math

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


def _two_seats(size="medium shot"):
    box = {"y": 0, "d": .6, "turn": 0, "colour": "#445566"}
    b = crew.read(json.dumps({"cast": [{"id": "man", "look": "a man of 50 in a grey jacket", "tall": 1.8}], "place": {"look": "a small room with two chairs, the bear on one of them, a window"},
                              "camera": {"lens": "35mm, the man and the bear stay readable"},
                              "set": [{"thing": "back wall", "x": 0, "z": -2, "w": 6, "h": 3, **box, "d": .1}, {"thing": "wooden chair", "x": -1.2, "z": -1, "w": .5, "h": .9, **box},
                                      {"thing": "green armchair", "x": 1.2, "z": -1, "w": .9, "h": .9, **box}, {"thing": "rose bear", "x": 1.2, "z": -1, "w": .2, "h": .25, **box, "y": .45, "d": .2}],
                              "props": [{"thing": "rose bear", "look": "a bear made of roses"}],
                              "shots": [{"size": size, "action": "man looks at the bear", "who": ["man"], "marks": [{"who": "man", "x": -1.2, "z": -1, "face": 60, "pose": "sit"}]},
                                        {"size": "close-up", "action": "man frowns", "who": ["man"]}]}))
    b["product"] = "rose-bear"
    return b


def test_a_shot_that_names_somebody_and_the_product_gets_a_camera_that_sees_both():
    b = crew.staged(_two_seats())
    seat, back, bear = (next(x for x in b["set"] if x["thing"] == t) for t in ("wooden chair", "wooden chair back", "rose bear"))
    assert seat["h"] == .45 and back["y"] == .45 and back["z"] < seat["z"]                # a seat to sit on and a back behind it, no solid block
    assert abs(bear["x"] + 1.2) < .8                                                      # two metres apart nobody fits beside it in an upright picture
    at, aim = b["shots"][0]["camera"]["at"], b["shots"][0]["camera"]["aim"]
    assert 0 < abs(bear["turn"]) < 90 and (bear["turn"] > 0) == (at[0] > bear["x"])        # its front to the camera
    assert at[2] > -1 and -1.2 <= aim[0] <= bear["x"] and "camera" not in b["shots"][1]   # from the open side, between the two; a face alone keeps its own camera
    assert [x["thing"] for x in crew.staged(json.loads(json.dumps(b)))["set"]] == [x["thing"] for x in b["set"]]


def test_a_camera_somebody_placed_by_hand_stays_and_a_film_without_a_product_too():
    b = _two_seats()
    b["shots"][0]["camera"] = mine = {"at": [0, 1, 3], "aim": [0, 1, 0]}
    assert crew.staged(b)["shots"][0]["camera"] == mine
    b = _two_seats()
    b.pop("product")
    assert "camera" not in crew.staged(b)["shots"][0]


def test_the_empty_place_is_described_without_the_people_and_things_of_the_story():
    said = crew.scene_look(_two_seats())
    assert "two chairs" in said and "a window" in said and "35mm" in said and "bear" not in said and "man" not in said


def test_the_camera_changes_sides_between_two_shots_of_the_same_two():
    b = _two_seats()
    b["shots"] = [b["shots"][0], json.loads(json.dumps(b["shots"][0]))]
    one, two = (s["camera"] for s in crew.staged(b)["shots"])
    side = lambda v: math.degrees(math.atan2(v["at"][0] - v["aim"][0], v["at"][2] - v["aim"][2]))      # noqa: E731
    assert abs(side(one) - side(two)) > 25 and "turn" not in one                          # the same view twice in a row looks like a mistake


def test_somebody_of_eighty_is_called_old():
    """"The man" was any man of fifty to the video model (12-27)."""
    b = {"cast": [{"id": "a", "look": "a man of 80, bald on top"}, {"id": "b", "look": "a woman of about 30 with red hair"}, {"id": "c", "look": "an old woman of 82"}]}
    assert [crew.called(b, x) for x in "abc"] == ["the old man", "the woman", "the old woman"]


def test_where_everybody_is_comes_from_the_plan_and_not_from_the_story():
    """The words had him behind the bear, the plan beside it: two men and two bears were filmed (12-27)."""
    at = {"turn": 0, "w": .6, "d": .6}
    b = {"cast": [{"id": "a", "look": "a man of 80, bald"}], "shots": [{"start": "a leans in behind the shoulder of the bear", "marks": [{"who": "a", "x": -.7, "z": 0, "pose": "sit"}]}] * 2,
         "set": [{"thing": "wooden chair", "x": -.7, "z": 0, "y": 0, "h": .45, **at}, {"thing": "armchair", "x": 0, "z": 0, "y": 0, "h": .45, **at}, {"thing": "table top", "x": 2, "z": 0, "y": .7, "h": .05, **at},
                 {"thing": "rose bear", "x": 0, "z": 0, "y": .45, "h": .25, **at}, {"thing": "rose bear", "x": 2, "z": 0, "y": .75, "h": .25, "only": [2], **at}]}
    assert crew.placed(b, 0, ["rose bear"]) == "The old man sits on the wooden chair. The rose bear is on the armchair beside the old man."
    assert crew.placed(b, 1, ["rose bear"]) == "The old man sits on the wooden chair. The rose bear is on the table top."
    assert crew.placed(b, 0, []) == "The old man sits on the wooden chair."
    mug = {"thing": "white mug of coffee", "w": .09, "h": .1, "d": .09, "x": 2.1, "y": .75, "z": .1, "only": [2]}      # seen as a bare block it became roses
    b["set"].append(mug)
    assert crew.placed(b, 1, ["rose bear"]).endswith("White mug of coffee on the table top, real and whole.") and "mug" not in crew.placed(b, 0, ["rose bear"])


def test_the_action_does_not_seat_anybody_a_second_time():
    assert crew.once("The rose bear sits in the green armchair facing the camera, a small checked blanket over its legs; the old man beside it looks down at it.", ["rose bear"]) \
        == "The rose bear with a small checked blanket over its legs; The old man looks down at it."
    assert crew.once("The rose bear sits in the armchair; the old man leans towards it and tells it something, his brows going up.", ["rose bear"]) == "The old man leans towards it and tells it something, his brows going up."
    assert crew.once("The man sits upright with the rose bear on the seat beside him, then he looks down at it.", ["rose bear"]) == "The man sits upright, then he looks down at it."
    assert crew.once("The man stands behind the rose bear then stares at it.", ["rose bear"]) == "The man stands then stares at it."
    assert crew.once("The man takes the rose bear and lifts it.", ["rose bear"]) == "The man takes the rose bear and lifts it."


def test_a_chair_with_a_number_is_a_seat_and_what_stands_on_it_sits():
    b = _two_seats()
    for x in b["set"]:
        x["thing"] = {"wooden chair": "beach chair one", "green armchair": "beach chair two"}.get(x["thing"], x["thing"])
        x["y"] = .9 if x["thing"] == "rose bear" else x["y"]
    for order in (list, reversed):
        c = json.loads(json.dumps(b))
        c["set"] = list(order(c["set"]))
        at = {x["thing"]: x for x in crew.staged(c)["set"]}
        assert crew.staged({**json.loads(json.dumps(c)), "product": "rose-bear-heart"})["shots"][0].get("camera")
        assert at["beach chair two"]["h"] == at["rose bear"]["y"] == .45 and "beach chair one back" in at


def test_who_films_himself_gets_no_second_phone():
    shot = {"size": "close-up", "seconds": 3, "who": ["a"], "start": "a films himself with his phone by the door", "action": "a looks into the phone and speaks into it", "line": "Fine."}
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "a man of 28"}], "place": {"look": "a room"}, "shots": [{**shot, "move": "selfie"}, {**shot, "move": "static"}, {**shot, "move": "handheld", "start": "", "action": "a looks up into the phone, his own phone on the table", "line": ""}]}))
    assert "into the lens, his own phone on the table" in b["shots"][2]["action"]          # who is filmed by hand holds none either; a phone of the story stays
    assert "phone" not in crew.motion(b, 0) + b["shots"][0]["start"] and "into the lens" in crew.motion(b, 0) and "into the phone" in crew.motion(b, 1)


def test_who_stays_seated_stays_in_place():
    def marks(does, **first):
        shot = {"who": ["ana"], "action": does, "marks": [{"who": "ana", "x": -.8, "z": 0, "pose": "sit", "to": {"x": .35, "face": 20}}]}
        return brief(shots=[*([first] if first else []), shot])["shots"][-1]["marks"][0]
    m = marks("she lifts her chin")
    assert (m["x"], m["to"]) == (.35, {"face": 20})                       # where she is wanted next, from the start
    assert marks("she lifts her chin", who=["ana"], action="waits", marks=[{"who": "ana", "x": -.8, "pose": "sit"}])["x"] == -.8      # seen there before: she stays
    assert marks("she rides her bicycle home")["to"]["x"] == .35


def test_who_only_speaks_does_not_end_up_in_the_seat_of_the_next_shot():
    def to(does):
        return brief(shots=[{"who": ["ana"], "action": does, "marks": [{"who": "ana", "x": .8, "z": .7, "pose": "stand", "to": {"x": -1.3, "z": -1.8, "pose": "sit"}}]}])["shots"][0]["marks"][0].get("to")
    assert not to("she holds the lens steady then speaks into it") and to("she sinks onto the sofa")["pose"] == "sit"
    through = lambda does: brief(shots=[{"who": ["ana"], "action": does, "marks": [{"who": "ana", "z": 1.2, "to": {"z": -1.6, "face": 30}}]}])["shots"][0]["marks"][0]["to"]  # noqa: E731
    assert through("she listens with her head still then whispers") == {"face": 30} and through("she tiptoes to the door")["z"] == -1.6


def test_a_table_before_the_knees_gives_way_and_the_seat_stays():
    b = {"set": [{"thing": "sofa", "x": 0, "z": 0, "y": 0, "w": 2, "d": .9, "h": .45}, {"thing": "table", "x": 0, "z": .8, "y": 0, "w": 1, "d": .5, "h": .4}],
         "shots": [{"marks": [{"who": "ana", "x": 0, "z": 0, "pose": "sit"}]}]}
    clip = lambda k, push: [{"clips": [{"who": "ana", "thing": "it", "block": k, "deep": .3, "push": [0, push]}]}]  # noqa: E731
    crew.apart(b, clip(1, -.3), things=True)
    assert b["set"][1]["z"] == 1.1 and b["shots"][0]["marks"][0]["z"] == 0
    crew.apart(b, clip(0, .3), things=True)
    assert b["set"][0]["z"] == 0 and b["shots"][0]["marks"][0]["z"] == .3


def test_a_product_may_lean_on_a_chair_but_not_stand_in_it():
    b = {"set": [{"thing": "chair back", "x": 0, "z": 0, "y": 0, "w": .5, "d": .1, "h": .9}, {"thing": "rose bear", "x": 0, "z": .1, "y": 0, "w": .3, "d": .3, "h": .4}], "shots": [{"marks": []}]}
    seen = lambda deep: [{"clips": [{"who": "rose bear", "thing": "chair back", "block": 0, "deep": deep, "push": [0, deep]}]}]  # noqa: E731
    assert crew.apart(b, seen(.04)) == [] and b["set"][1]["z"] == .1
    assert crew.apart(b, seen(.2)) and b["set"][1]["z"] == .3


def test_a_chair_belongs_to_whoever_sits_on_it():
    def room(**mark):
        return {"set": [{"thing": "chair", "x": 0, "z": 0, "y": 0, "w": .45, "d": .45, "h": .45}, {"thing": "chair back", "x": 0, "z": .17, "y": .45, "w": .45, "d": .1, "h": .45},
                        {"thing": "desk", "x": 0, "z": -.8, "y": 0, "w": 1.4, "d": .6, "h": .75}],
                "shots": [{"start": "", "action": "", "marks": [{"who": "ana", "x": 0, "z": -.4, "pose": "sit", "face": 0, **mark}]}]}
    b = room()
    seats = crew.chairs(b)
    assert b["shots"][0]["marks"][0]["z"] == 0 and b["set"][1]["z"] < 0                    # on the seat, its back behind her
    desk = [{"clips": [{"who": "ana", "thing": "desk", "block": 2, "deep": .2, "push": [0, .2]}]}]
    crew.apart(b, desk, seats=seats)
    assert b["shots"][0]["marks"][0]["z"] == b["set"][0]["z"] == .2 and b["set"][2]["z"] == -.8      # she moves with the chair and never sits on air
    b = room(to={"face": 180})
    crew.chairs(b)
    assert [p["thing"] for p in b["set"]] == ["chair", "desk"]                             # she turns round: a stool
    b = room()
    b["shots"][0]["start"] = "Ana sits on the floor beside the chair"
    crew.chairs(b)
    assert b["shots"][0]["marks"][0]["z"] == -.4
