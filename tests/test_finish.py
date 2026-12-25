import json
import subprocess

import pytest

np = pytest.importorskip("numpy")

from harness import crew, film, finish
from harness.paths import find_ffmpeg

FF = find_ffmpeg({})
needs_ffmpeg = pytest.mark.skipif(not FF, reason="no ffmpeg here")
CAMERA = {"lens": "40mm", "stock": "35mm film, fine grain", "palette": "deep red, cream, teal", "contrast": "soft shadows"}
THINGS = np.array([[90, 14, 14], [120, 200, 170], [230, 215, 180], [30, 40, 80], [190, 130, 100], [20, 20, 22], [140, 70, 30]]) / 255      # wall, dress, counter, jacket, skin, dark, hair


def picture(share, seed=0):
    """A shot as linear light: the same things, in other amounts."""
    r = np.random.default_rng(seed)
    return finish.linear(np.clip(np.concatenate([c + r.normal(0, .02, (n, 3)) for c, n in zip(THINGS, share)]), 0, 1))


def brief(medium="film", **camera):
    return {"medium": medium, "camera": {**CAMERA, **camera}, "shots": [{"join": "cut"}, {"join": "cut"}]}


def test_oklab_there_and_back():
    x = finish.linear(THINGS)
    assert np.allclose(finish.from_lab(finish.to_lab(x)), x, atol=1e-6) and np.allclose(finish.coded(x), THINGS, atol=1e-6)
    assert finish.to_lab(np.ones((1, 3)))[0] == pytest.approx([1, 0, 0], abs=1e-3)


def test_a_shot_like_the_hero_stays_and_a_close_up_is_not_repainted():
    wide, close = finish.palette(picture([4000, 900, 2500, 900, 300, 2500, 200])), finish.palette(picture([900, 200, 300, 4000, 4500, 900, 500], 1))
    p, rest = finish.match(wide, wide)
    lab = finish.to_lab(wide[0])
    assert np.abs(p).max() < 1e-6 and np.allclose(rest(lab), lab, atol=1e-6)
    p, rest = finish.match(close, wide)                  # half of it is face and jacket: that is a close-up, not another light
    assert np.abs(p[1:3]).max() < .06
    lab = finish.to_lab(finish.timed(finish.linear(THINGS), p))
    assert np.linalg.norm((rest(lab) - finish.to_lab(finish.linear(THINGS)))[:, 1:], axis=1).max() < .02


def test_a_shot_in_the_wrong_light_comes_back_but_never_too_far():
    share, hero = [3000, 900, 2500, 900, 600, 2000, 300], finish.palette(picture([4000, 900, 2500, 900, 300, 2500, 200]))
    wrong = finish.palette(np.clip(finish.timed(picture(share, 2), np.array([-.3, .2, 0, 0, 0])), 0, 1))
    p, _ = finish.match(wrong, hero)
    assert p[1] < -.07 and p[0] > .08 and finish.distance((finish.timed(wrong[0], p), wrong[1]), hero) < finish.distance(wrong, hero)
    far = finish.palette(np.clip(finish.timed(picture(share, 2), np.array([-1.5, 1.2, .5, 0, 0])), 0, 1))
    assert (np.abs(finish.match(far, hero)[0]) <= np.array(finish.LIMIT) + 1e-9).all()


def test_white_cloth_never_turns_pink():
    """Halfway from cream to lavender lies pink."""
    cream, lavender = (np.tile(finish.linear(np.array([c]) / 255), (3000, 1)) for c in ([245, 228, 205], [215, 210, 232]))
    wall = picture([3000, 900, 0, 900, 600, 2000, 300])
    p, rest = finish.match(finish.palette(np.concatenate([wall, cream])), finish.palette(np.concatenate([wall, lavender])))
    was, now = finish.to_lab(cream[:1]), rest(finish.to_lab(finish.timed(cream[:1], p)))
    assert now[0, 2] < was[0, 2] and now[0, 1] - was[0, 1] < .012


def test_the_look_keeps_blacks_whites_and_faces():
    r = finish.recipe(brief())
    out = lambda *c: finish.graded(finish.linear(np.array([c]) / 255), r)[0] * 255                                  # noqa: E731
    assert 1 < out(0, 0, 0).max() < 6                    # not quite black, not milky
    assert 235 < out(255, 255, 255).min() < 252          # rolls off, still white
    grey = np.array([out(v, v, v).mean() for v in range(0, 256, 5)])
    assert (np.diff(grey) > 0).all()
    for face in ((241, 194, 160), (198, 134, 100), (141, 85, 54), (92, 54, 36)):                                  # from pale to dark
        a, b = finish.to_lab(finish.linear(np.array(face) / 255)), finish.to_lab(finish.linear(out(*face) / 255))
        turned = np.degrees(np.arctan2(b[2], b[1]) - np.arctan2(a[2], a[1]))
        assert abs(turned) < 3 and abs(np.hypot(*b[1:]) / np.hypot(*a[1:]) - 1) < .12 and abs(b[0] - a[0]) < .03, face


def test_the_brief_decides_the_finish():
    r = finish.recipe(brief())
    assert r["contrast"] == 0 and r["grain"] and r["glow"] and r["cool"] == finish.HUES["teal"] and r["warm"] == finish.HUES["cream"]       # "deep red" is no deep shadow
    assert finish.recipe(brief(contrast="deep shadows"))["contrast"] > 0
    assert finish.recipe(brief(stock="16mm film"))["grain"] > r["grain"] and not r["weave"] and finish.recipe(brief(stock="super 8"))["weave"]
    phone, anime = finish.recipe(brief("phone")), finish.recipe(brief("anime"))
    assert not phone["glow"] and not phone["print"] and not anime["grain"]
    x = np.linspace(0, 1, 9)[:, None] * [1, .8, .6]
    assert np.allclose(finish.graded(x, anime), finish.coded(x), atol=1e-6)              # a drawn film keeps its colours


def shots(folder, *sources, size="320x180", seconds=2.0):
    for i, c in enumerate(sources, 1):
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"{c}s={size}:r=24:d={seconds}", "-f", "lavfi", "-i", "sine=f=330:r=48000,volume=0.1", "-t", str(seconds), "-pix_fmt", "yuv420p",
                        "-colorspace", "bt709", str(folder / f"shot{i}.mp4")], check=True)


def a_film(tmp_path, **more):
    shot = {"size": "medium shot", "action": "She waits", "who": [], "seconds": 2}
    b = crew.read(json.dumps({"medium": "film", "cast": [], "place": {"look": "a kitchen"}, "camera": CAMERA, "shots": [shot, {**shot, "size": "close-up", "move": "push in"}], **more}))
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, FF)
    f._sound = lambda name, want: None
    return f


def pixels(path, fmt="gray"):
    raw = subprocess.run([FF, "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", fmt, "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape((-1, 180, 320) + ((3,) if fmt == "rgb24" else ())).astype(float)


@needs_ffmpeg
def test_grain_moves_and_is_strongest_between_black_and_white(tmp_path):
    f = a_film(tmp_path)
    shots(tmp_path, "gradients=c0=black:c1=white:x0=0:y0=0:x1=319:y1=0:speed=0.00001:", "testsrc2=")
    f.cut()
    a = pixels(tmp_path / "film.mp4")[6:14]
    d = a - a.mean(0)
    dark, middle, white = (d[:, :, x:x + 24].std() for x in (0, 125, 296))
    assert middle > 1.0 and dark < middle * .7 and white < middle * .7
    assert abs(np.corrcoef(d[2, :, 100:200].ravel(), d[3, :, 100:200].ravel())[0, 1]) < .3
    assert abs(film.length(FF, f.path("film.mp4")) - 4) < .1 and not f.has("grain.raw") and f.has("look2.cube")


@needs_ffmpeg
def test_loud_enough_and_never_clipping(tmp_path):
    f = a_film(tmp_path)
    f.b["shots"][0].update(line="Hello", speaker="")
    shots(tmp_path, "testsrc2=", "testsrc2=", seconds=3.0)
    f.cut()
    lufs, peak = finish.loudness(FF, f.path("film.mp4"))
    assert abs(lufs + 14) < .6 and peak <= -1
    f.b["shots"][0]["line"] = ""
    f.cut()
    assert abs(finish.loudness(FF, f.path("film.mp4"))[0] + 23) < .6                       # nobody speaks and nothing plays: the room stays quiet


@needs_ffmpeg
def test_a_finish_that_fails_leaves_the_plain_cut(tmp_path, monkeypatch, capsys):
    f = a_film(tmp_path)
    shots(tmp_path, "testsrc2=", "testsrc2=")
    monkeypatch.setattr(finish, "looks", lambda *a: 1 / 0)
    f.cut()
    assert f.has("film.mp4") and "not graded" in capsys.readouterr().err
    monkeypatch.setattr(finish, "prepare", lambda *a: (["nosuchfilter", "nosuchfilter"], "[cut]null[v]"))
    f.cut()
    assert abs(film.length(FF, f.path("film.mp4")) - 4) < .1 and "not graded" in capsys.readouterr().err
    f.b["finish"] = False
    monkeypatch.setattr(finish, "prepare", lambda *a: pytest.fail("switched off"))
    f.cut()


@needs_ffmpeg
def test_a_take_that_keeps_rolling_shares_its_table(tmp_path):
    f = a_film(tmp_path)
    shots(tmp_path, "color=0x7a2222:", "color=0x226a6a:", "color=0x226a6a:")
    f.b["shots"] = [{"join": "cut"}, {"join": "cut"}, {"join": "continue"}]
    clips = [f.path(f"shot{i}.mp4") for i in (1, 2, 3)]
    done = finish.looks(FF, str(tmp_path), f.b, clips, [2, 2, 2])
    assert done[1] == done[2] and (tmp_path / "look2.cube").read_bytes() == (tmp_path / "look3.cube").read_bytes()


def level(path, start, seconds, hz):
    said = subprocess.run([FF, "-hide_banner", "-ss", str(start), "-t", str(seconds), "-i", path, "-af", f"bandpass=f={hz}:w=60,bandpass=f={hz}:w=60,volumedetect", "-vn", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    return float(said.split("mean_volume:")[1].split()[0])


@needs_ffmpeg
def test_the_music_makes_room_for_a_voice_and_the_film_without_it_has_the_same_picture(tmp_path):
    f = a_film(tmp_path, music="a slow pad, 90 bpm")
    f.b["shots"][0]["line"] = "Hello"
    shots(tmp_path, "testsrc2=", "testsrc2=", seconds=4.0)
    subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=f=2000:r=48000:d=12", f.path("music.mp3")], check=True)
    f.cut()
    film_, bare = f.path("film.mp4"), f.path("film-nomusic.mp4")
    cut = film.length(FF, film_) / 2
    assert level(film_, cut + 1.2, 1.2, 2000) - level(film_, 1, 1.5, 2000) > 4            # under the voice, and back up when it is over
    assert level(bare, 1, 1.5, 2000) < level(film_, 1, 1.5, 2000) - 15
    assert (pixels(film_) == pixels(bare)).all()


def test_without_ffmpeg_both_films_are_still_asked_for(tmp_path, monkeypatch):
    f, ran = a_film(tmp_path, music="piano"), []
    f.ffmpeg = "no-such-ffmpeg"
    monkeypatch.setattr(film, "length", lambda ff, clip: 4.0)
    monkeypatch.setattr(film.Film, "_ff", lambda self, *a: ran.append(a))
    f.write("music.mp3", b"la")
    f.cut()
    assert [a[-1] for a in ran] == [f.path("film.mp4"), f.path("film-nomusic.mp4")]
    assert any("music.mp3" in str(x) for x in ran[0]) and not any("music.mp3" in str(x) for x in ran[1])


@needs_ffmpeg
def test_cuts_stay_on_the_beat(tmp_path):
    f = a_film(tmp_path)
    f.b["score"] = {"mode": "song", "bpm": 100}
    shots(tmp_path, "color=0x7a2222:", "color=0x2222aa:", seconds=4.04)
    f.cut()
    assert abs(film.length(FF, f.path("film.mp4")) - 2 * 3.6) < .1
    red, blue = pixels(f.path("film.mp4"), "rgb24").reshape(-1, 180 * 320, 3)[::3].mean(1)[:, [0, 2]].T
    change = next(i for i in range(1, len(red)) if (blue[i] > red[i]) != (blue[i - 1] > red[i - 1])) * 3 / 24
    assert abs(change - 3.6) < .13


@needs_ffmpeg
@pytest.mark.parametrize("music", [False, True])
def test_a_voice_lies_on_its_own_shot_in_the_finished_film(tmp_path, music):
    """The takes were in sync and the film was not: a mix of one voice dropped the silence before it, and the line ran over the first shot (12-23)."""
    b = crew.read(json.dumps({"cast": [{"id": "a", "look": "x"}], "place": {"look": "a bar"}, "finish": False, "shots": [
        {"size": "wide shot", "action": "x", "seconds": 2}, {"size": "medium shot", "action": "y", "seconds": 2},
        {"size": "close-up", "who": ["a"], "line": "Hello", "action": "z", "seconds": 2}]}))
    film.Film.begin(str(tmp_path), b, False)
    f = film.Film(str(tmp_path), {}, FF)
    for i, (colour, seconds) in enumerate((("red", 2.03), ("green", 2.03), ("blue", 2.03))):
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", f"color={colour}:s=320x180:r=24:d={seconds}", "-f", "lavfi", "-i",
                        f"anoisesrc=d={seconds}:seed={i + 3}:a=.4,volume='between(t,.6,1.3)':eval=frame,aformat=channel_layouts=stereo:sample_rates=48000", "-c:a", "aac", "-shortest",
                        str(tmp_path / f"shot{i + 1}.mp4")], check=True)
    if music:
        subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=9:r=48000", str(tmp_path / "music.mp3")], check=True)
    f._cut("film.mp4", music)
    assert f.out_of_place() == []
    subprocess.run([FF, "-v", "error", "-i", str(tmp_path / "film.mp4"), "-vn", "-af", "atrim=start=0.5,asetpts=PTS-STARTPTS", str(tmp_path / "early.wav")], check=True)
    assert f.out_of_place("early.wav") == [2]                    # and the check sees it
