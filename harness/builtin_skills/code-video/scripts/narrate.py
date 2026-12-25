"""Lay a narration over a finished film, each line where its scene begins:
python narrate.py film.mp4 voice.wav out.mp4 --lines "0-1.4,1.9-3.7" --at "0.3,2.2"
--lines: start-end of every line in voice.wav, as generate_voice gives them. --at: the second of the film each one starts.
The film's own sound steps back while somebody speaks. Prints lines that run into each other or past the end, and changes nothing about the picture."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def ffmpeg() -> str:
    from render import ffmpeg as find
    return find()


def problems(lines: list, at: list, seconds: float) -> list:
    out = []
    if len(lines) != len(at):
        return [f"{len(lines)} lines but {len(at)} times in --at"]
    ends = [t + b - a for (a, b), t in zip(lines, at)]
    for i, end in enumerate(ends):
        if i + 1 < len(at) and end > at[i + 1] - .1:
            out.append(f"line {i + 1} ends at {end:.1f} s, line {i + 2} starts at {at[i + 1]:.1f} s: make it shorter or the scene longer")
    if ends[-1] > seconds - .3:
        out.append(f"the last line ends at {ends[-1]:.1f} s, the film at {seconds:.1f} s")
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("film")
    p.add_argument("voice")
    p.add_argument("out")
    p.add_argument("--lines", required=True)
    p.add_argument("--at", required=True)
    a = p.parse_args()
    lines = [tuple(map(float, x.split("-"))) for x in a.lines.split(",")]
    at = [float(x) for x in a.at.split(",")]
    ff = ffmpeg()
    about = subprocess.run([ff, "-hide_banner", "-i", a.film], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", about).groups()
    seconds, sound = int(h) * 3600 + int(m) * 60 + float(s), "Audio:" in about
    if bad := problems(lines, at, seconds):
        print("\n".join(bad))
        return 1
    n = len(lines)
    g = [f"[1:a]highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=8:release=120,loudnorm=I=-16:TP=-2:LRA=7,aresample=48000,aformat=channel_layouts=stereo,asplit={n}" + "".join(f"[c{i}]" for i in range(n))]
    for i, ((x, y), t) in enumerate(zip(lines, at)):         # the aresample keeps the silence before a line: without it a mix may drop it, and the line comes too early
        g.append(f"[c{i}]atrim={max(0, x - .04):.3f}:{y + .12:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.03,adelay={t * 1000:.0f}:all=1,aresample=async=1:first_pts=0,apad,atrim=0:{seconds:.3f}[v{i}]")
    g.append("".join(f"[v{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0:duration=longest,asplit[said][key]")
    if sound:
        g += [f"[0:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{seconds:.3f}[bed]", "[bed][key]sidechaincompress=threshold=0.02:ratio=5:attack=30:release=450[low]",
              "[low][said]amix=inputs=2:normalize=0:duration=first[mix]"]
    else:
        g += ["[key]anullsink", "[said]anull[mix]"]
    g.append("[mix]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    r = subprocess.run([ff, "-v", "error", "-y", "-i", a.film, "-i", a.voice, "-filter_complex", ";".join(g), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", a.out], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    print(r.stderr.strip()[-400:] or f"{a.out}: {n} lines")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
