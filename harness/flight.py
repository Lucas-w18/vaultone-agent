"""Pictures become one endless camera flight: into a window, an eye or a flower of the first and out into the next, without a cut.

  python -m harness.flight OUT.mp4 one.jpg two.jpg three.jpg ... [--loop] [--music "slow waltz, music box"] [--seconds 4]

The local model looks at two neighbours and names the door between them; the video model gets both pictures, the first as its first frame and the second as its last, and
flies. A take that cheats with a cut is measured and filmed again. Every step leaves a file in OUT's folder of the same name, so changing one picture films only its two flights.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

from . import gpu, media, qa
from . import workflows as wf
from .paths import find_ffmpeg

W, H, FPS, TAKES = 704, 1280, 24, 3
CUT = 1.3                                                  # 18 good flights measured .85 to 1.03 (12-30), a cut into another picture 1.4 to 3.8
REST, SKIM = 4.0, 4                                        # the model brakes at every picture and stands there for a second: 20 s of flight became 16.5 without a jerk (12-30)
STAY = .8                                                  # the last picture stays a moment
DOOR = """You are the camera operator of a film that is one single flight through several pictures. You get two pictures: the camera starts in the first and must arrive in the second.
Choose the door: one thing that is really in the first picture, that the camera can fly straight into (a window, the eye of an animal, a flower, a lamp, a door, a dark gap, the sky), and that suits what waits in the second in shape, colour or meaning. Large and near the middle is easier to fly into than small and at the edge.
Never a face or a person: up close they smear. If somebody is in the way, the door is the light, the wall or the sky behind them, and "between" says that they slide out of the picture at the bottom.
Answer with JSON only: {"door": "the thing and where it is, in a few words", "between": "what slides past the camera inside it, in a few words", "arrive": "what the second picture shows, in one short sentence"}"""
FLY = ("The camera flies fast and smoothly straight forward into {door}, closer and closer until it fills the whole picture; {between} slides past the camera on all sides, light grows in the middle, "
       "and the camera comes out of it into the next place: {arrive} One continuous camera move, no cut, no fade. The look of the pictures stays. No text.")


def jump(frames) -> float:
    """How far one step between two frames stands out of the steps around it: a flight changes fast but evenly, a cut is one lonely spike."""
    import numpy as np
    step = np.abs(np.diff(np.asarray(frames, np.float32), axis=0)).mean(axis=(1, 2))
    return max((float(s / (max(*step[max(0, i - 3):i], *step[i + 1:i + 4]) + 2)) for i, s in enumerate(step[1:-1], 1)), default=0.0)


def awake(frames) -> list[int]:
    """The frames worth showing: the first, the last, and in between those where something has moved since the last one shown."""
    import numpy as np
    step, keep, moved = np.abs(np.diff(np.asarray(frames, np.float32), axis=0)).mean(axis=(1, 2)), [0], 0.0
    for i, s in enumerate(step, 1):
        moved += float(s)
        if moved >= REST or i - keep[-1] >= SKIM or i == len(step):
            keep.append(i)
            moved = 0.0
    return keep


class Flight:
    def __init__(self, out: str, home: str, pictures: list[str], loop: bool = False, music: str = "", seconds: float = 4, say=print):
        self.cfg = media.config(home) or {}
        self.ffmpeg = find_ffmpeg(self.cfg)
        self.out, self.home, self.loop, self.music, self.seconds, self.say = os.path.abspath(out), home, loop, music, seconds, say
        self.dir = os.path.splitext(self.out)[0]
        os.makedirs(self.dir, exist_ok=True)
        if len(pictures) < 2:
            raise ValueError("a flight needs at least two pictures")
        self.stills = [self._fit(p) for p in pictures]
        self.legs = list(zip(self.stills, self.stills[1:] + self.stills[:1]))[:None if loop else -1]

    def _ff(self, *args: str) -> bytes:
        return subprocess.run([self.ffmpeg, "-v", "error", "-y", *args], check=True, capture_output=True, stdin=subprocess.DEVNULL).stdout

    def _fit(self, picture: str) -> str:
        """The picture upright and named after what is in it: another picture under the same name is another flight."""
        with open(picture, "rb") as f:
            to = os.path.join(self.dir, hashlib.sha256(f.read()).hexdigest()[:10] + ".png")
        if not os.path.isfile(to):
            self._ff("-i", picture, "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}", "-frames:v", "1", to)
        return to

    def _leg(self, a: str, b: str) -> str:
        return os.path.join(self.dir, f"{os.path.basename(a)[:-4]}-{os.path.basename(b)[:-4]}-{self.seconds:g}")

    def door(self, a: str, b: str) -> str:
        """What the video model is told about the way from one picture to the next."""
        to = self._leg(a, b) + ".json"
        if not os.path.isfile(to):
            shown = []
            for p in (a, b):
                with open(p, "rb") as f:
                    shown.append(f.read())
            text = media.see(self.cfg.get("edit_model") or qa.VLM, DOOR, shown, side=1024, max_tokens=4000, temperature=1.0)
            found = json.loads(re.search(r"\{.*\}", text, re.S).group())
            with open(to, "w", encoding="utf-8") as f:
                json.dump({k: str(found[k]).strip().rstrip(".") + ("." if k == "arrive" else "") for k in ("door", "between", "arrive")}, f, ensure_ascii=False, indent=1)
        with open(to, encoding="utf-8") as f:
            return FLY.format(**json.load(f))

    def small(self, clip: str):
        import numpy as np
        raw = self._ff("-i", clip, "-vf", "scale=72:128,format=gray", "-f", "rawvideo", "-")
        return np.frombuffer(raw, np.uint8).reshape(-1, 128, 72)

    def film(self, comfy, a: str, b: str, prompt: str) -> str:
        """The first take without a cut, or the one with the smallest."""
        to = self._leg(a, b) + ".mp4"
        if os.path.isfile(to):
            return to
        names = []
        for p in (a, b):
            with open(p, "rb") as f:
                names.append(comfy.upload(f.read(), os.path.basename(p)))
        takes = []
        for seed in range(1, TAKES + 1):
            take = f"{to[:-4]}-{seed}.mp4"
            with open(take, "wb") as f:
                f.write(comfy.fetch(comfy.run(wf.ltx(self.cfg, names[0], prompt, self.seconds, W, H, last=names[1], seed=seed))[0]))
            takes.append((jump(self.small(take)), take))
            self.say(f"  take {seed}: jump {takes[-1][0]:.1f}")
            if takes[-1][0] < CUT:
                break
        os.replace(min(takes)[1], to)
        return to

    def tune(self, comfy, seconds: float) -> str:
        to = os.path.join(self.dir, "music-" + hashlib.sha256(self.music.encode()).hexdigest()[:8] + f"-{seconds:.0f}.mp3")
        if not os.path.isfile(to):                         # the music model ends its piece early: 16 s of loop had 5 s of silence (12-30)
            made = comfy.fetch(comfy.run(wf.music(self.cfg, self.music + ", instrumental, no vocals", seconds * 2 + 10 if self.loop else seconds + 2))[0])
            with open(to, "wb") as f:
                f.write(made)
        return to

    def shown(self, clips: list[str]) -> list[list[int]]:
        """Of every flight the frames that are shown. Two flights share the picture between them, so the second starts one later; a loop leaves its last one out as well, it is the first again."""
        kept = [awake(self.small(c))[bool(i):] for i, c in enumerate(clips)]
        return [k[:-1] if self.loop and i == len(kept) - 1 else k for i, k in enumerate(kept)]

    def join(self, clips: list[str], music: str = "") -> str:
        """One film without a stop."""
        ins, graph = [], ""
        for i, (c, keep) in enumerate(zip(clips, self.shown(clips))):
            ins += ["-i", c]
            graph += f"[{i}:v]select='{'+'.join(f'eq(n,{k})' for k in keep)}',setpts=N/{FPS}/TB,fps={FPS},format=yuv420p,setsar=1[v{i}];"
        n = len(clips)
        graph += "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1[all];"
        graph += "[all]null[v]" if self.loop else f"[all]tpad=stop_mode=clone:stop_duration={STAY}[v]"
        silent = os.path.join(self.dir, "silent.mp4")
        self._ff(*ins, "-filter_complex", graph, "-map", "[v]", "-c:v", "libx264", "-crf", "17", "-preset", "slow", "-movflags", "+faststart", silent)
        if not music:
            os.replace(silent, self.out)
            return self.out
        long = self._long(silent)
        # a loop's music runs on: what comes after the last picture is laid, fading, over the first second, so the ear finds no start either
        sound = (f"[1:a]loudnorm=I=-15:TP=-1.5,asplit[x][y];[x]atrim=0:{long:.3f},afade=t=in:d=1[a];[y]atrim={long:.3f}:{long + 1:.3f},asetpts=PTS-STARTPTS,afade=t=out:d=1[b];[a][b]amix=inputs=2:normalize=0[s]"
                 if self.loop else f"[1:a]loudnorm=I=-15:TP=-1.5,afade=t=out:st={max(0, long - 1.5):.2f}:d=1.5[s]")
        self._ff("-i", silent, "-i", music, "-filter_complex", sound, "-map", "0:v", "-map", "[s]", "-c:v", "copy", "-ar", "48000",
                 "-c:a", "aac", "-b:a", "192k", "-t", f"{long:.3f}", "-movflags", "+faststart", self.out)
        return self.out

    def _long(self, clip: str) -> float:
        from . import previz
        return previz.probe(self.ffmpeg, clip)[2]

    def make(self) -> str:
        """All doors are named before the first flight: the model that looks and the one that films do not fit on the card together."""
        with gpu.model_turn(self.home, timeout=12 * 3600, who="VaultOne", doing="A flight through pictures"):
            ways = []
            try:
                for a, b in self.legs:
                    ways.append(self.door(a, b))
                    self.say(f"{len(ways)} of {len(self.legs)}: into {ways[-1].split('forward into ')[1].split(', closer')[0]}")
            finally:
                media.unload_llms()
            comfy, clips = media.Comfy(self.cfg), []
            comfy.start()
            try:
                for (a, b), way in zip(self.legs, ways):
                    clips.append(self.film(comfy, a, b, way))
                    self.say(f"flown {len(clips)} of {len(self.legs)}")
                music = self.tune(comfy, sum(map(len, self.shown(clips))) / FPS) if self.music else ""
            finally:
                comfy.free()
                media._stop_later()
        return self.join(clips, music)


def main(argv: list[str] | None = None) -> int:
    from .instructions import vaultone_home
    a = argparse.ArgumentParser(prog="vaultone flight", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("out")
    a.add_argument("pictures", nargs="+")
    a.add_argument("--loop", action="store_true", help="fly back into the first picture, so the video never ends")
    a.add_argument("--music", default="", help="instruments and mood; without it the film is silent")
    a.add_argument("--seconds", type=float, default=4, help="from one picture to the next")
    o = a.parse_args(argv)
    if gone := [f for f in o.pictures if not os.path.isfile(f)]:
        a.error("no such file: " + ", ".join(gone))
    print("Done:", Flight(o.out, vaultone_home(), o.pictures, o.loop, o.music, o.seconds, lambda x: print(x, flush=True)).make())
    return 0


if __name__ == "__main__":
    sys.exit(main())
