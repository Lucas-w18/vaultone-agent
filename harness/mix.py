"""How the sounds of a film sit together: every voice brought to the balance of natural speech, one room around voices, actions and a playing radio, and
things heard from where they stand in the set. ffmpeg does the work; this file measures, and writes its filters.

Measured on "The old radio" (12-23): the music had ten times more power below 120 Hz than above it, so a table radio thumped like a club; the s sounds of one
voice were 8 dB above natural speech and its presence 3 dB below; and nothing anybody said ever touched the walls."""
from __future__ import annotations

import math
import os
import re
import subprocess
import wave

RATE = 48000
PLAYS = r"\b(radios?|record players?|gramophones?|phonographs?|turntables?|jukebox|music box|stereo|boombox|cassette player|tape recorder|television|tv|loudspeakers?)\b"
BANDS = ((120, 300), (300, 1000), (1000, 4000), (4000, 8000))
SPEECH = (-3, 0, -7, -15)                                # dB against 300-1000 Hz: the long-term average of speech (Byrne 1994), a little forward where words are understood
# what a small wooden box with one paper cone lets through; it can't hit hard either
RADIO = "pan=stereo|c0=.5*c0+.5*c1|c1=.5*c0+.5*c1,highpass=f=190,highpass=f=190,lowpass=f=4800,equalizer=f=1700:t=q:w=.8:g=6,acompressor=threshold=-26dB:ratio=3:attack=4:release=180"


# music that nobody in the story hears: a piano's single keys were louder than the line that followed, so its peaks are held
SCORE = "lowshelf=f=110:g=-4,acompressor=threshold=-27dB:ratio=4:attack=3:release=220:knee=6"


def _read(ffmpeg: str, path: str, how: str = "anull"):
    import numpy as np
    p = subprocess.run([ffmpeg, "-v", "error", "-threads", "3", "-i", path, "-vn", "-af", how, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed: {p.stderr.decode(errors='replace').strip()[-200:]}")
    return np.frombuffer(p.stdout, np.float32).astype(float)


def balance(sound) -> list[float]:
    """The power of each of BANDS against 300-1000 Hz, in dB, over the moments that are not a pause."""
    import numpy as np
    step = RATE // 20
    parts = sound[:len(sound) // step * step].reshape(-1, step)
    power = (parts ** 2).mean(1)
    if not len(power) or power.max() < 1e-7:
        return list(SPEECH)
    spectrum = (np.abs(np.fft.rfft(parts[power > power.max() / 100] * np.hanning(step))) ** 2).sum(0)
    at = np.fft.rfftfreq(step, 1 / RATE)
    level = [10 * math.log10(spectrum[(at >= a) & (at < b)].sum() + 1e-12) for a, b in BANDS]
    return [x - level[1] for x in level]


def moving(left: str, right: str) -> str:
    """Two gains as formulas of the time t. The silence adelay puts in front carries no time, and one such moment made the whole film noise: so count samples."""
    return f"asetpts=N/SR/TB,aeval=exprs='val(0)*({left})|val(1)*({right})':c=same"


def spoken(sound) -> tuple[float, float]:
    """From the first word to the last, in seconds."""
    import numpy as np
    step = RATE // 20
    loud = (sound[:len(sound) // step * step].reshape(-1, step) ** 2).mean(1)
    at = np.flatnonzero(loud > loud.max(initial=0) / 300)
    return (float(at[0] / 20), float((at[-1] + 1) / 20)) if len(at) else (0.0, len(sound) / RATE)


def voice(ffmpeg: str, path: str, top: int = 12000) -> tuple[str, tuple[float, float]]:
    """(the filters that bring a recorded line close to natural speech, when it is spoken). Corrections stay small: a whisper has no low end and may keep
    its breath."""
    gains, sound = [0.0, 0.0, 0.0], None
    for _ in range(3):                                   # a wide filter gives its middle all of it and the band less: so look at the result and correct
        how = (f"highpass=f=80,lowpass=f={top},lowshelf=f=260:g={gains[0]:.1f},equalizer=f=2300:t=o:w=1.8:g={gains[1]:.1f},equalizer=f=6000:t=o:w=1.4:g={gains[2]:.1f},"
               "acompressor=threshold=-24dB:ratio=2.5:attack=8:release=140:knee=6")
        now = _read(ffmpeg, path, "anull" if sound is None else how)
        sound = now if sound is None else sound
        low, _, presence, hiss = (want - x for want, x in zip(SPEECH, balance(now), strict=True))
        gains = [max(a, min(b, g + x)) for g, x, a, b in zip(gains, (low, presence, hiss), (-4, -3, -8), (3, 5, 3), strict=True)]
    return how, spoken(sound)


CARVED = "volume=-10dB,equalizer=f=2200:t=o:w=2:g=-5"      # music under a voice


def fader(talks: list[tuple[float, float]], under: bool) -> str:
    """The gain of the music while nobody speaks, or (`under`) of its lower copy while somebody does: the two always add up to one. Between lines less than
    1.5 s apart it stays down, a fader that jumps after every sentence is heard."""
    joined: list[list[float]] = []
    for a, b in sorted(talks):
        if joined and a - joined[-1][1] < 1.5:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    down = "+".join(f"clip((t-{a - .5:.3f})/.4,0,1)*clip(({b + 1:.3f}-t)/.8,0,1)" for a, b in joined)
    gain = down if under else f"1-({down})"
    return moving(gain, gain)


def loudest(ffmpeg: str, path: str) -> float:
    """The level of the loudest tenth of a second, in dB. A knock is over before a loudness meter has noticed it: two of them were the loudest moments of a film."""
    sound, step = _read(ffmpeg, path), RATE // 10
    parts = sound[:max(step, len(sound) // step * step)]
    return 10 * math.log10(max((float((parts[k:k + step] ** 2).mean()) for k in range(0, len(parts), step // 2)), default=0) + 1e-12)


def level(ffmpeg: str, path: str, how: str, goal: float) -> str:
    """`how`, and behind it the one gain that makes its result `goal` LUFS. loudnorm rode the volume inside a line."""
    said = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-threads", "3", "-i", path, "-vn", "-af", how + ",ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120).stderr
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", said)
    if not found or float(found[-1]) < -60:
        raise ValueError("nothing to be heard")
    return f"{how},volume={max(-30.0, min(30.0, goal - float(found[-1]))):.1f}dB"


def room(b: dict, path: str) -> bool:
    """Writes the echo of the film's room, its size taken from the set; False outdoors, or where nobody built walls."""
    things = [t for t in b.get("set") or [] if isinstance(t, dict)]
    walls = [t for t in things if re.search(r"\bwalls?\b", str(t.get("thing")))]
    if not walls:
        return False
    import numpy as np
    wide, deep = (max(3.0, min(15.0, max(t[k] + t[s] / 2 for t in things) - min(t[k] - t[s] / 2 for t in things))) for k, s in (("x", "w"), ("z", "d")))
    high = max(2.2, min(6.0, max(t["h"] for t in walls)))
    volume, surface = wide * deep * high, 2 * (wide * deep + wide * high + deep * high)
    last = max(.2, min(1.2, .161 * volume / (.32 * surface)))                 # Sabine, for a furnished room
    r, t = np.random.default_rng(7), np.arange(int(last * 1.2 * RATE)) / RATE
    at, out = np.fft.rfftfreq(len(t), 1 / RATE), []
    for side in range(2):
        noise = np.fft.rfft(r.standard_normal(len(t)))
        body, air = (np.fft.irfft(noise * keep, len(t)) for keep in (((at > 220) & (at < 2500)), ((at >= 2500) & (at < 7000))))
        tail = body * np.exp(-6.9 * t / last) + .7 * air * np.exp(-6.9 * t / (last * .6))
        tail *= np.clip((t - .008) / .012, 0, 1)          # the walls answer after the word, not with it
        for k, metres in enumerate((wide, deep, 2 * high)):                   # and the nearest ones answer first
            tail[int((metres * (.7 + .11 * side) / 343 + .002) * RATE)] += (-1) ** k * 6 / (k + 2)
        heard = np.abs(np.fft.rfft(tail)[(at > 300) & (at < 3000)]) ** 2                             # as loud as what goes in, where speech is
        out.append(tail / np.sqrt(heard.mean()))
    data = np.stack(out, 1)
    with wave.open(path + ".part", "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
    os.replace(path + ".part", path)
    return True


def source(b: dict, first: int) -> dict | None:
    """The thing in the set the music comes out of: the shot it comes in with (`first`) shows or tells how a radio, a record player ... begins to play."""
    s = b["shots"][first]
    told = " ".join(str(s.get(k) or "") for k in ("focus", "action", "start"))
    if not first or not re.search(PLAYS, told, re.I):
        return None
    return next((t for t in b.get("set") or [] if re.search(PLAYS, str(t.get("thing")), re.I)), None)


def place(b: dict, view: list, n: int, thing: dict) -> tuple[float, float]:
    """(from -1 left to 1 right, metres away) of a thing or a person's mark in shot n, also when it is outside the picture. A close-up hears with the ears of the
    person in it, so a radio across the room stays across the room. (0, 1.5) when the plan does not say."""
    try:
        cam, people, marks = view[n]["camera"], view[n]["people"], {m["who"]: m for m in b["shots"][n].get("marks") or []}
        x, _, z = cam["at"]
        half = 18 / cam["lens"]
        angle = lambda t: math.atan2(t["x"] - x, z - t["z"])                  # noqa: E731
        far = math.hypot(thing["x"] - x, thing["z"] - z)
        seen = [p for p in people if p.get("in", True) and p["who"] in marks]
        if len(seen) == 1 and seen[0]["away"] < 2:
            who = marks[seen[0]["who"]]
            far = max(far, math.hypot(thing["x"] - who["x"], thing["z"] - who["z"]))
        flat = [t["x"] for t in view[n]["view"]["things"] if t["thing"] == thing.get("thing")]
        if flat:
            return max(-1.0, min(1.0, 2 * flat[0] - 1)), far
        if not seen:
            return 0.0, far
        ahead = angle(marks[seen[0]["who"]]) - math.atan((2 * seen[0]["x"] - 1) * half)
        return math.sin(angle(thing) - ahead), far
    except (LookupError, TypeError, ValueError):
        return 0.0, 1.5


def sides(x: float, far: float) -> tuple[float, float]:
    """The gain of the left and right loudspeaker: a third of the way to the side at most, and quieter with distance, but less than in life."""
    gain, x = min(1.0, (1.5 / max(far, .5)) ** .5), max(-1.0, min(1.0, x)) * .33
    return gain * math.cos((1 + x) * math.pi / 4) * 2 ** .5, gain * math.sin((1 + x) * math.pi / 4) * 2 ** .5


def ride(gains: list[tuple[float, float]], starts: list[float], over: float = .2) -> str:
    """A filter that moves both sides from shot to shot, each move a glide of `over` seconds across the cut."""
    def line(k: int) -> str:
        return f"{gains[0][k]:.3f}" + "".join(f"{now[k] - was[k]:+.3f}*clip((t-{at - over / 2:.3f})/{over},0,1)" for was, now, at in zip(gains, gains[1:], starts[1:], strict=False))
    return moving(line(0), line(1))
