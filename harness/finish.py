"""The finishing of a film: every shot timed to one hero shot, one film look over all of them, one loudness.

Each shot gets a small .cube table with everything that only depends on a pixel's colour (the match, the tone curve, the tint), so ffmpeg
applies it at full speed in 10 bits. What depends on the neighbours comes once over the whole cut: halation, then grain. All on the CPU.

What was measured on LTX-2.5 footage (2026-12-22): its noise is 0.1 to 0.4 of 255 where a camera has 1 to 3, and its finest detail is already
38 to 42 dB down. So it gets grain and no extra softening.

The colour space is Oklab (Bjorn Ottosson, public domain, bottosson.github.io/posts/oklab).
"""
from __future__ import annotations

import os
import re
import subprocess

RGB_LMS = ((.4122214708, .5363325363, .0514459929), (.2119034982, .6806995451, .1073969566), (.0883024619, .2817188376, .6299787005))
LMS_LAB = ((.2104542553, .7936177850, -.0040720468), (1.9779984951, -2.4285922050, .4505937099), (.0259040371, .7827717662, -.8086757660))
SIZE = 33                                                # points a side in a table; more changes nothing that can be seen
SPREAD = (.45, .22, .04, .16, .12)                       # how far a shot plausibly is from its neighbour: stops of light, warmth, green, contrast, colour
LIMIT = (.3, .12, .02, .05, .06)                         # and no further than this, whatever the numbers say: more green or magenta than this and white collars turn pink
LIGHT = (.6, 1, 1)                                       # a close-up may honestly be brighter than the wide shot: lightness counts less than colour
SOFT, LOOSE = .0015, .03                                 # how blurred a counterpart may be, and how dear it is to leave a colour without one
SKIN = (52, 26)                                          # skin of every tone lies around this hue (degrees), about this wide
HUES = {"red": 27, "orange": 55, "amber": 72, "gold": 85, "yellow": 105, "green": 145, "teal": 195, "cyan": 200, "blue": 255, "purple": 305, "pink": 0,
        "magenta": 330, "copper": 50, "brown": 60, "cream": 90, "rust": 40, "navy": 262, "mint": 165, "turquoise": 190, "ochre": 80, "olive": 115}


# ── colour ───────────────────────────────────────────────────────────────────
def to_lab(rgb):
    """Oklab of linear light."""
    import numpy as np
    return np.cbrt(np.maximum(rgb, 0) @ np.array(RGB_LMS).T) @ np.array(LMS_LAB).T


def from_lab(lab):
    import numpy as np
    return (lab @ np.linalg.inv(LMS_LAB).T) ** 3 @ np.linalg.inv(RGB_LMS).T


def linear(v):
    import numpy as np
    return np.where(v <= .04045, v / 12.92, ((np.maximum(v, 0) + .055) / 1.055) ** 2.4)


def coded(v):
    import numpy as np
    return np.where(v <= .0031308, v * 12.92, 1.055 * np.maximum(v, .0031308) ** (1 / 2.4) - .055)


def ramp(v, low: float, high: float):
    import numpy as np
    t = np.clip((v - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def skin(lab):
    """0 to 1: how much a colour could be somebody's skin."""
    import numpy as np
    hue, chroma = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])), np.hypot(lab[..., 1], lab[..., 2])
    away = np.abs((hue - SKIN[0] + 180) % 360 - 180)
    return (1 - ramp(away, SKIN[1] * .6, SKIN[1] * 1.3)) * ramp(chroma, .015, .04) * (1 - ramp(chroma, .13, .18)) * ramp(lab[..., 0], .2, .35)


def faces(was, now):
    """`now` with every colour that was skin turned back where the match took it further from the hue of skin (olive or pink) than it was."""
    import numpy as np
    hue = lambda lab: (np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) - SKIN[0] + 180) % 360 - 180                  # noqa: E731
    back = np.radians((hue(was) - hue(now)) * skin(was) * ramp(np.abs(hue(now)) - np.abs(hue(was)), 0, 2))
    a, b = now[..., 1], now[..., 2]
    return np.stack([now[..., 0], a * np.cos(back) - b * np.sin(back), a * np.sin(back) + b * np.cos(back)], -1)


# ── the match ────────────────────────────────────────────────────────────────
def frames(ffmpeg: str, clip: str, seconds: float, n: int = 8):
    """`n` small frames spread over the part that is used, as linear light."""
    import numpy as np
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", clip, "-t", f"{seconds:.3f}", "-vf", f"fps={n / seconds:.4f},scale=160:160:flags=area:in_color_matrix=bt709", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, stdin=subprocess.DEVNULL, timeout=120).stdout
    if not raw or len(raw) % 76800:
        raise ValueError(f"no picture in {os.path.basename(clip)}")
    return linear(np.frombuffer(raw, np.uint8).reshape(-1, 3) / 255)


def palette(light):
    """(colours, weights): the picture as a few hundred colours. The root of the area, so a face counts beside a wall; skin counts double."""
    import numpy as np
    lab = to_lab(light)
    ok = (lab[:, 0] > .12) & (light.max(1) < .97)        # black and burnt-out white have lost their colour
    lab, light = lab[ok], light[ok]
    _, which, count = np.unique(np.round(lab / (.05, .02, .02)).astype(int), axis=0, return_inverse=True, return_counts=True)
    which = which.reshape(-1)
    mean = np.stack([np.bincount(which, light[:, k]) for k in range(3)], 1) / count[:, None]
    keep = count > len(which) * .0004
    weight = np.sqrt(count[keep]) * (1 + skin(to_lab(mean[keep])))
    return mean[keep], weight / weight.sum()


def timed(rgb, p):
    """Linear light through the five controls of a colour timer."""
    import numpy as np
    stops, warm, green, contrast, colour = p
    out = rgb * 2.0 ** np.array([stops + warm / 2 - green / 3, stops + green * 2 / 3, stops - warm / 2 - green / 3])
    y = np.maximum(out @ np.array([.2126, .7152, .0722]), 1e-6)[..., None]
    lab = to_lab(out * (y / .18) ** (2.0 ** contrast - 1))
    return from_lab(lab * np.array([1, 2.0 ** colour, 2.0 ** colour]))


def pull(x, wx, y, wy):
    """(where the counterparts of each colour of x lie among y, how much of it found any). Optimal transport that may leave things over: two shots of one
    place never show the same things in the same amounts, so averages lie (a close-up of a blue jacket is not a blue film). Soft counterparts
    are always drawn a little to the middle, which would grey the shot, so the pull of x on itself is taken off."""
    import numpy as np

    def towards(z, wz):
        near = np.exp(-(((x[:, None] - z[None]) * LIGHT) ** 2).sum(-1) / SOFT)
        u, v, give = np.ones(len(x)), np.ones(len(z)), LOOSE / (LOOSE + SOFT)
        for _ in range(120):
            u = (wx / np.maximum(near @ v, 1e-30)) ** give
            v = (wz / np.maximum(near.T @ u, 1e-30)) ** give
        plan = u[:, None] * near * v
        return plan @ z / np.maximum(plan.sum(1), 1e-12)[:, None], plan.sum(1)
    (there, found), (here, _) = towards(y, wy), towards(x, wx)
    return there - here, found


def match(shot, hero):
    """(the timer's five controls, a function on Oklab colours for the rest) that bring a shot onto the hero. First the light, as one correction of the
    whole picture. Then the things themselves, because a video model paints the same dress mint here and teal there: each hue goes most of the way to
    its counterparts, never far, and smoothly, so nothing breaks at an edge. Colours without a counterpart stay, and skin moves less than half."""
    import numpy as np
    (a, wa), (b, wb) = shot, hero
    goal, p, limit = to_lab(b), np.zeros(5), np.array(LIMIT)
    prior = 3e-5 / np.array(SPREAD) ** 2                 # what nothing speaks for stays where it is
    for _ in range(8):
        here = to_lab(timed(a, p))
        d, w = pull(here, wa, goal, wb)
        lean = np.stack([(to_lab(timed(a, p + e)) - here) / .01 for e in np.eye(5) * .01], -1) * np.array(LIGHT)[:, None]
        p = p + np.linalg.solve(np.einsum("n,nck,ncl->kl", w, lean, lean) + np.diag(prior), np.einsum("n,nck,nc->k", w, lean, d * LIGHT) - prior * p)
        p = np.clip(p, -limit, limit)
    x = to_lab(timed(a, p))
    d, w = pull(x, wa, goal, wb)

    def rest(lab):
        out = np.empty_like(lab)
        for i in range(0, len(lab), 4096):               # a table has 36 thousand points
            near = np.exp(-(((lab[i:i + 4096, None] - x) * (.5, 1, 1)) ** 2).sum(-1) / (2 * .05 ** 2)) * w
            move = near @ d / (near.sum(-1) + .02)[:, None] * (.3, .8, .8) * (1 - .6 * skin(lab[i:i + 4096]))[:, None]
            move[:, 1] *= ramp(np.hypot(lab[i:i + 4096, 1], lab[i:i + 4096, 2]), .04, .09)      # white cloth may get warmer or colder, never pink
            out[i:i + 4096] = move * np.minimum(1, .05 / np.maximum(np.linalg.norm(move, axis=1), 1e-9))[:, None]
        return lab + out
    return p, rest


def distance(a, b) -> float:
    """How far two palettes are apart, in hundredths of Oklab: each colour to its nearest in the other, both ways round."""
    import numpy as np
    d = np.sqrt(((to_lab(a[0])[:, None] - to_lab(b[0])[None]) ** 2).sum(-1))
    return float((d.min(1) * a[1]).sum() + (d.min(0) * b[1]).sum()) * 50


# ── the look ─────────────────────────────────────────────────────────────────
def recipe(b: dict) -> dict:
    """What the brief's own words ask of the finish. Drawn films only get their shots matched."""
    from . import crew
    c, medium = b["camera"], b["medium"]
    said = " ".join(str(c.get(k) or "") for k in ("stock", "contrast")).lower()       # not the palette: "deep red" is no deep shadow
    has = lambda *words: any(re.search(rf"\b{w}\b", said) for w in words)                                            # noqa: E731
    r = {"grain": 0.0, "size": .75, "glow": 0.0, "contrast": 0.0, "black": 0.0, "print": 0.0, "cool": None, "warm": None, "weave": False, "lift": 0.0}
    if not crew.MEDIA[medium]["real"]:
        return {**r, "grain": 1.2} if medium == "stop motion" else r
    # felt, not seen. Twice this much was judged next to the camera's own picture: darker, greener faces and noise, the look of an effect (12-23)
    r.update({"film": {"grain": 2.0, "glow": .15, "black": .008, "print": .35}, "phone": {"grain": .8, "size": .5},
              "commercial": {"grain": .8, "print": .25, "black": .004}, "documentary": {"grain": 2.0, "print": .25, "black": .008}}[medium])
    if medium == "phone":
        return r
    if has("16mm", "super 8", "coarse", "heavy grain"):
        r.update(grain=2.8, size=.9)
    if has("fine grain", "fine-grained"):
        r["grain"] *= .85
    if has("65mm", "70mm", "large format", "digital", "clean"):
        r["grain"] *= .6
    if has("halation"):
        r["glow"] = .45
    if has("deep", "crushed", "hard", "high", "strong", "bleach bypass"):
        r.update(contrast=.04, black=r["black"] * .5)
    if has("lifted", "faded", "milky", "low", "pastel"):
        r.update(contrast=-.08, black=r["black"] + .02)
    r["weave"] = has("gate weave", "super 8", "projected", "home movie")
    hues = [h for w, h in HUES.items() if re.search(rf"\b{w}s?\b", str(c.get("palette") or "").lower())]
    r["cool"] = next((h for h in hues if 140 <= h <= 275), None)
    r["warm"] = next((h for h in hues if 38 <= h <= 110), None)
    return r


def curve(v, r: dict):
    """A print's curve on coded values: blacks that are not quite black, a little bend for contrast, highlights that roll off and never clip."""
    import numpy as np
    v = np.clip(v, 0, 1.4)
    v = np.where(v < 1, np.minimum(v, 1) ** (1 / (1 + r.get("lift", 0))), v)
    v = v + r["contrast"] * 4 * v * (1 - np.minimum(v, 1)) * (v - .5)
    if r["print"]:
        t = np.clip((v - .7) / .3, 0, 1.15)
        v = np.where(v > .7, .7 + .3 * (t - .13 * r["print"] * t ** 3), v)
    return r["black"] * (1 - np.clip(v, 0, 1)) ** 4 + v


def graded(light, r: dict):
    """Linear light to coded values, in the film's look."""
    import numpy as np
    lab = to_lab(light)
    face, chroma = skin(lab)[..., None], np.hypot(lab[..., 1], lab[..., 2])[..., None]
    if r["print"]:                                       # dyes, not lamps: the strongest colours get denser instead of brighter, and highlights lose theirs
        dense = r["print"] * ramp(chroma, .10, .28) * (1 - face)
        lab = lab * np.concatenate([1 - .07 * dense, *[(1 - .16 * dense) * (1 - .3 * r["print"] * ramp(lab[..., :1], .85, 1.0))] * 2], -1)
    plain, lab = lab, to_lab(linear(curve(coded(from_lab(lab)), r)))
    kept = plain[..., 1:] * lab[..., :1] / np.maximum(plain[..., :1], 1e-4)         # a curve on three channels also turns colours: right for a wall, not for a face
    lab[..., 1:] += (kept - lab[..., 1:]) * face
    for hue, how in ((r["cool"], .010 * ramp(lab[..., :1], .05, .25) * (1 - ramp(lab[..., :1], .25, .55))), (r["warm"], .006 * ramp(lab[..., :1], .45, .85))):
        if hue is not None:
            lab[..., 1:] += r["print"] * how * (1 - .8 * face) * np.array([np.cos(np.radians(hue)), np.sin(np.radians(hue))])
    return np.clip(coded(from_lab(lab)), 0, 1)


def cube(path: str, r: dict, p=None, rest=None) -> None:
    import numpy as np
    axis = np.linspace(0, 1, SIZE)
    blue, green, red = np.meshgrid(axis, axis, axis, indexing="ij")          # red runs fastest in a .cube file
    light = linear(np.stack([red, green, blue], -1).reshape(-1, 3))
    out = graded(from_lab(faces(to_lab(light), rest(to_lab(timed(light, p))))) if rest else light, r)
    with open(path, "w", encoding="ascii") as f:
        f.write(f"LUT_3D_SIZE {SIZE}\n" + "\n".join("{:.5f} {:.5f} {:.5f}".format(*x) for x in out) + "\n")


def looks(ffmpeg: str, folder: str, b: dict, clips: list[str], seconds: list[float]) -> list[list[float]]:
    """Writes look<n>.cube for every shot and returns what the timer did to each. The hero is the shot the others have to move least for. A shot that
    keeps rolling from the one before shares its table: a correction in the middle of a take would be seen."""
    import numpy as np
    takes: list[list[int]] = []
    for i, s in enumerate(b["shots"]):
        if i and s.get("join") == "continue":
            takes[-1].append(i)
        else:
            takes.append([i])
    pics = [palette(np.concatenate([frames(ffmpeg, clips[i], seconds[i]) for i in t])) for t in takes]
    far = [sum(distance(p, q) * sum(seconds[i] for i in t) for q, t in zip(pics, takes, strict=True)) for p in pics]
    hero, r, done = far.index(min(far)), recipe(b), [[0.0] * 5 for _ in clips]
    if recipe(b)["print"]:                               # the models take "deep shadows" for a cellar: a dark film gets its middle tones back, black and white stay
        mean = float(np.mean([np.mean(to_lab(frames(ffmpeg, clips[i], seconds[i]))[..., 0]) for i in range(len(clips))]))
        r["lift"] = float(np.clip((.42 - mean) * 1.6, 0, .28))
    for k, t in enumerate(takes):
        p, rest = (np.zeros(5), None) if k == hero else match(pics[k], pics[hero])
        if p[0] < -.1:                                   # a lit face is not pulled down to a dark neighbour
            p[0] = -.1
        for i in t:
            cube(os.path.join(folder, f"look{i + 1}.cube"), r, p, rest)
            done[i] = [round(float(x), 3) for x in p]
    return done


# ── over the whole film ──────────────────────────────────────────────────────
def plate(path: str, size: float) -> int:
    """A sheet of grain for ffmpeg to throw at every frame from another corner; returns its side. Real grain is clumps, not single pixels: `size` is
    their radius in pixels, and it has to survive the compression of the app it is posted in."""
    import numpy as np
    side = 2560
    fine, coarse = (np.random.default_rng(k).standard_normal((side, side)).astype(np.float32) for k in (1, 2))
    f = np.hypot(np.fft.fftfreq(side)[:, None], np.fft.rfftfreq(side)[None]).astype(np.float32)
    made = np.fft.irfft2(np.fft.rfft2(fine) * np.exp(-2 * (np.pi * f * size) ** 2) + .12 * np.fft.rfft2(coarse) * np.exp(-2 * (np.pi * f * size * 2.5) ** 2) * 2.5, (side, side))
    with open(path, "wb") as out:
        out.write(np.clip(128 + 36 * made / made.std(), 0, 255).astype(np.uint8).tobytes() + b"\x80" * (side * side // 2))
    return side


def overlay(r: dict, size: tuple[int, int], sheet: str, side: int) -> str:
    """The filters between the joined shots [cut] and the finished picture [v]."""
    (w, h), out, at = size, [], "cut"
    if r["glow"]:                                        # light that went through the film, came back from behind and hit the red layer again: only outside the bright area itself
        sigma = w * h / 1088 / 1920 * 2.6
        out.append(f"[{at}]split[sharp][lamp];[lamp]scale={w // 4}:{h // 4}:flags=area,format=gray10,lut=y='clip((val-700)*4,0,1023)',split[core][far];[far]gblur=sigma={sigma:.2f}:steps=2[halo];"
                   f"[halo][core]blend=all_mode=subtract,scale={w}:{h}:flags=bilinear,format=gbrp10,colorchannelmixer=rr={r['glow']:.3f}:gg={r['glow'] * .28:.3f}:bb={r['glow'] * .04:.3f}[red];"
                   f"[sharp][red]blend=all_mode=screen[lit]")
        at = "lit"
    out.append(f"[{at}]" + (f"scale=iw*1.008:-2,crop={w}:{h}:x='(iw-ow)/2+3*(random(1)-.5)':y='(ih-oh)/2+4*(random(2)-.5)'," if r["weave"] else "")
               + "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p10[flat]")
    if not r["grain"]:
        return ";".join([*out, "[flat]format=yuv420p[v]"])
    # strongest in the lower middle tones, a fifth of it in black and in white: 36 steps on the sheet become `grain` steps of 255
    how = f"{r['grain'] / 36:.4f}*(.2+.8*exp(-pow((x-420)/260,2)))"
    out.append(f"movie='{sheet}':f=rawvideo:format_opts='pixel_format=yuv420p\\:video_size={side}x{side}\\:framerate=24',loop=-1:1,crop={w}:{h}:x='2*floor(random(3)*(iw-ow)/2)':"
               f"y='2*floor(random(4)*(ih-oh)/2)',format=yuv420p10[dust]")
    return ";".join([*out, f"[flat][dust]lut2=c0='clip(x+(y-512)*{how},0,1023)':c1=x:c2=x:shortest=1,format=yuv420p[v]"])


def loudness(ffmpeg: str, path: str) -> tuple[float, float]:
    """(LUFS over the whole film, true peak in dBTP)."""
    said = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-map", "0:a", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=600).stderr
    end = said[said.rindex("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", end)[1]), float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", end)[1])


def prepare(ffmpeg: str, folder: str, b: dict, clips: list[str], seconds: list[float], size: tuple[int, int]) -> tuple[list[str], str]:
    """(the filters of each shot, the filters over the joined film) for an ffmpeg that runs in `folder`. The tables stay there: they open in any grading
    program."""
    from . import previz
    if len({previz.probe(ffmpeg, c)[:2] for c in clips}) == 1:
        size = previz.probe(ffmpeg, clips[0])[:2]
    r = recipe(b)
    looks(ffmpeg, folder, b, clips, seconds)
    side = plate(os.path.join(folder, "grain.raw"), r["size"]) if r["grain"] else 0
    return ([f"scale=in_color_matrix=bt709,format=gbrp10,lut3d=look{i + 1}.cube" for i in range(len(clips))], overlay(r, size, "grain.raw", side))


def master(ffmpeg: str, path: str, foreground: bool) -> None:
    """The film as loud as the apps play (ads.LUFS) with true peaks under -1.5 dBTP; the picture is copied. One gain for the whole film and a limiter that
    looks between the samples: ffmpeg's loudnorm falls back to riding the volume when peaks are in the way, and the room would breathe. A film
    with neither voice nor music goes to -23, the level of broadcasting: at -14 its rain would be as loud as another film's shouting."""
    from .ads import LUFS
    goal, new = LUFS if foreground else -23.0, path[:-4] + ".loud.mp4"
    had, top = loudness(ffmpeg, path)[0], -2.0
    if had < -60:
        return
    gain = goal - had
    for _ in range(6):
        p = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", path, "-af", f"volume={gain:.2f}dB,aresample=192000,alimiter=limit={top}dB:attack=2:release=80:level=0:latency=1,aresample=48000",
                            "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", new], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=600)
        if p.returncode:
            raise RuntimeError(f"ffmpeg failed: {p.stderr.strip()[-300:]}")
        now, peak = loudness(ffmpeg, new)
        if abs(now - goal) < .4 and peak <= -1.5:
            break
        gain, top = gain + 1.5 * (goal - now), top - max(0.0, peak + 1.6) / 2      # the limiter eats part of what is added
    os.replace(new, path)
