"""story.json + the narration -> story.js and sound.wav for toytown.html, or for hostshow.html ("page": "hostshow.html").

    python <skill>/scripts/toytown.py story.json --lines                         # the lines for generate_voice, one per spoken shot
    python <skill>/scripts/toytown.py story.json voice.wav "0.00-2.10,2.40-4.0"  # the recording, and when each line starts and ends
    python <skill>/scripts/render.py toytown.html out.mp4 --audio sound.wav

Run it in the folder of the story: it puts the page and three.js there. toytown.example.json is a whole story. Needs numpy.

A shot is spoken ("say": "...") or effort ("huss": 3, that many short breaths) or silent ("hold": 1.2 seconds). Extra shots under
one line: "cut": [{...}, {...}] beside its own "place", "on", "cam"; the line's time is shared between them. "quiet": true stops the music.
Sounds: "sounds": [["fx/laugh.wav", 0.1, 0.5]] in a shot or a cut: file, seconds after the shot starts, loudness 0 to 1. The loudest moment of a
short sound lands on that time. "steps": "fx/step.wav" for the whole story puts a footstep under every foot that lands ("floor" in a shot picks another).
"""
import json
import os
import re
import shutil
import sys
import wave

import numpy as np

SR, BREATH = 48000, .34


def load(path: str, faster: float) -> np.ndarray:
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        x, sr = x.reshape(-1, w.getnchannels()).mean(1), w.getframerate()
    n = int(len(x) * SR / sr / faster)                      # a little faster and higher: nobody in this town has time
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def effect(path: str) -> np.ndarray:
    with wave.open(path) as w:
        if w.getsampwidth() != 2:
            sys.exit(f"{path}: 16-bit wav, please (ffmpeg -i in -c:a pcm_s16le out.wav)")
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, w.getnchannels()).mean(1)
        x = np.interp(np.arange(0, len(x), w.getframerate() / SR), np.arange(len(x)), x).astype(np.float32)
    return x / max(1, np.abs(x).max())


# how often a foot lands in each way of moving: the page swings the legs with sin(t * speed), a foot is down at every zero
FEET = {"run": 17, "walk": 8, "carry": 9, "climb": 9}


def noise(n: int, low: float, high: float, rng) -> np.ndarray:
    f = np.fft.rfft(rng.standard_normal(n))
    hz = np.fft.rfftfreq(n, 1 / SR)
    x = np.fft.irfft(f * np.exp(-((np.log(np.maximum(hz, 1)) - np.log((low * high) ** .5)) / np.log(high / low) * 2.2) ** 2), n)
    return (x / np.abs(x).max()).astype(np.float32)


def breath(rng) -> np.ndarray:
    """'huss': an open breath that closes into an s."""
    n = int(BREATH * .86 * SR)
    t = np.linspace(0, 1, n, dtype=np.float32)
    ramp = lambda a, b: np.clip((t - a) / (b - a), 0, 1)      # noqa: E731
    h = noise(n, 500, 1900, rng) * ramp(0, .08) * (1 - ramp(.38, .62))
    s = noise(n, 4200, 8800, rng) * ramp(.4, .58) * (1 - ramp(.72, 1)) * .55
    return (h + s) * .5


def music(n: int) -> np.ndarray:
    """A small plucked loop, 112 beats a minute."""
    out, beat = np.zeros(n + SR, np.float32), 60 / 112 / 2
    notes = [57, 64, 69, 64, 60, 67, 72, 67, 53, 60, 65, 60, 55, 62, 67, 62]
    t = np.arange(int(.42 * SR)) / SR
    for i in range(int(n / SR / beat)):
        hz = 440 * 2 ** ((notes[i % 16] - 69) / 12)
        x = (np.sin(2 * np.pi * hz * t) + .35 * np.sin(4 * np.pi * hz * t) + .12 * np.sin(6 * np.pi * hz * t)) * np.exp(-t * 9)
        if i % 2 == 0:
            x += .9 * np.sin(2 * np.pi * (52 * t + 28 * (1 - np.exp(-t * 30)) / 30)) * np.exp(-t * 14)
        at = int(i * beat * SR)
        out[at:at + len(t)] += x.astype(np.float32)
    return out[:n]


def pairs(words: list) -> list:
    """Captions of two or three short words: "tries to" reads faster than "to" alone, and a lone "a" looks like a mistake."""
    out: list = []
    for w in words:
        if out and not out[-1][4] and len(out[-1][2]) + len(w[2]) < 11:
            out[-1] = [out[-1][0], w[1], f"{out[-1][2]} {w[2]}", *w[3:5], out[-1][5]]
        else:
            out.append(list(w))
    return out


def weak(story: dict, shots: list, seconds: float) -> list[str]:
    """What makes people swipe away, as far as it can be counted. Whether the story is good, only a person can say."""
    said, out = [s["say"] for s in story["shots"] if s.get("say")], []
    if not said:
        return out
    first = story["shots"][0]
    if not first.get("say") or first.get("quiet"):
        out.append("nothing is said in the first shot: the hook is the first sentence, over a picture where something already happens")
    if len(said[0].split()) > 9:
        out.append(f"the hook has {len(said[0].split())} words; say it in 9 or less")
    out += [f"line {i} has {len(x.split())} words; cut it or make two shots of it" for i, x in enumerate(said, 1) if len(x.split()) > 13]
    out += [f"shot {i} stays {s['to'] - s['from']:.1f} s on one picture; give it a \"cut\" or make it shorter" for i, s in enumerate(shots, 1) if s["to"] - s["from"] > 3.4]
    if seconds > 45:
        out.append(f"{seconds:.0f} s; the best of these end before 45")
    if len(story["shots"]) > 6 and not any(s.get("quiet") for s in story["shots"][len(story["shots"]) // 2:]):
        out.append("the music never stops: put \"quiet\": true on the turn, silence is what makes it land")
    return out


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        story = json.load(f)
    lines = [s["say"] for s in story["shots"] if s.get("say")]
    if "--lines" in sys.argv:
        print(json.dumps(lines, ensure_ascii=False))
        return
    faster = float(story.get("faster", 1.12))
    voice, spans = load(sys.argv[2], faster), [tuple(float(x) / faster for x in p.split("-")) for p in sys.argv[3].split(",")]
    for x, (a, b) in zip([s["say"] for s in story["shots"] if s.get("say")], spans, strict=False):       # "twenty" came back as "20" and was cut off
        if len(x.split()) / max(.1, (b - a) * faster) > 6:
            print(f"VOICE: \"{x}\" would be said in {(b - a) * faster:.1f} s; its end is probably too early, listen and move it to just before the next line")
    if len(spans) != len(lines):
        sys.exit(f"{len(lines)} spoken shots but {len(spans)} times")
    rng, t, sounds, shots, words, spoken = np.random.default_rng(7), 0.05, [], [], [], iter(spans)
    for s in story["shots"]:
        start = t
        if s.get("say"):
            a, b = next(spoken)
            sounds.append((t, voice[max(0, int((a - .03) * SR)):int((b + .06) * SR)]))
            said = s["say"].split()
            size = [len(re.sub(r"\W", "", w)) + 1.6 + 2.2 * w.endswith((".", ",", "?")) for w in said]
            at, place, first = t, 0, len(words)
            for w, k in zip(said, size):
                end = at + (b - a) * k / sum(size)
                last = w.endswith((".", ",", "?", "!", ":")) or place == 2
                words.append([round(at, 3), round(end, 3), w.strip(".,?!:"), 0, last, place])
                at, place = end, 0 if last else place + 1
            if story.get("pairs"):
                words[first:] = pairs(words[first:])
            t += b - a + s.get("after", .16)
        elif s.get("huss"):
            for _ in range(s["huss"]):
                sounds.append((t, breath(rng)))
                words.append([round(t, 3), round(t + BREATH * .9, 3), "HUSS", 1, True, 0])
                t += BREATH
            t += s.get("after", .1)
        else:
            t += float(s.get("hold", 1))
        looks = [{k: v for k, v in s.items() if k != "cut"}, *s.get("cut", [])]
        for i, look in enumerate(looks):
            shots.append({**{k: s[k] for k in ("place", "dark", "quiet", "say") if k in s}, **look, "from": round(start + (t - start) * i / len(looks), 3),
                          "to": round(start + (t - start) * (i + 1) / len(looks), 3)})
    shots[0]["from"] = 0
    n = int(t * SR)
    mix, bed = np.zeros(n + SR, np.float32), music(n)
    for s in shots:                                          # the music stops where the story says so
        if s.get("quiet"):
            bed[int(s["from"] * SR):int(s["to"] * SR)] = 0
    for at, x in sounds:
        mix[int(at * SR):int(at * SR) + len(x)] += x
    fx, known, missing = np.zeros(n + SR, np.float32), {}, set()
    def hit(path, at, gain, end=None):                         # noqa: E306
        if not os.path.isfile(path):
            if path not in missing:
                print("no sound file", path)
            missing.add(path)
            return
        x = known.get(path)
        if x is None:
            x = known[path] = effect(path)
        start = int(at * SR) - (int(np.abs(x).argmax()) if len(x) < SR * .8 else 0)
        x = x[max(0, -start):]
        start = max(0, start)
        if end:
            x = x[:max(0, int(end * SR) - start)].copy()
            fade = min(len(x), int(.12 * SR))
            x[len(x) - fade:] *= np.linspace(1, 0, fade)
        x = x[:max(0, len(fx) - start)]
        fx[start:start + len(x)] += x * gain
    for s in shots:
        for path, after, gain, *tail in s.pop("sounds", []):
            hit(path, s["from"] + after, gain, None if tail else s["to"] + .1)
        walkers = [c for c in s.get("on") or [] if FEET.get(c["do"])]
        if story.get("steps") and walkers:
            step = np.pi / FEET[walkers[0]["do"]]
            for i in range(int(np.ceil(s["from"] / step)), int(s["to"] / step) + 1):
                hit(s.get("floor") or story["steps"], i * step, .2 + .05 * (i % 2))
    # how open the mouth is, 30 times a second, from the loudness of the voice alone
    hop = SR // 30
    loud = np.array([np.sqrt((mix[i:i + hop * 2] ** 2).mean()) for i in range(0, n, hop)])
    loud = np.convolve(loud, [.2, .6, .2], "same")
    mouth = np.clip(loud / max(1e-6, np.percentile(loud[loud > loud.max() * .08], 88)) - .08, 0, 1).round(2).tolist()
    mix = mix[:n] / max(1e-6, np.abs(mix).max()) * .85 + fx[:n] * .5 + bed / max(1e-6, np.abs(bed).max()) * .1
    with wave.open("sound.wav", "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        w.writeframes((np.clip(mix, -1, 1) * 32000).astype(np.int16).tobytes())
    with open("story.js", "w", encoding="utf-8") as f:
        f.write("const STORY=" + json.dumps({"cast": story["cast"], "shots": shots, "words": words, "mouth": mouth, "duration": round(t, 3),
                                              **{k: story[k] for k in ("slots", "gold", "look") if k in story}}, ensure_ascii=False) + ";")
    here = os.path.dirname(os.path.abspath(__file__))
    for name in (story.get("page", "toytown.html"), "three.module.js", "three.core.js"):
        if not os.path.isfile(name):                         # a page changed for this story stays
            shutil.copy(os.path.join(here, name), name)
    for x in weak(story, shots, t):
        print("STORY:", x)
    print(f"{t:.1f} s, {len(shots)} shots, {len(words)} captions. Next: python render.py {story.get('page', 'toytown.html')} sheet.jpg --sheet 24")


if __name__ == "__main__":
    main()
