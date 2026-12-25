"""Cut a 15 second vertical ad from inspected 24 fps takes.

python scripts/spot.py plan.json NEW_DIR --ffmpeg ffmpeg

Paths in the plan are relative to it. Provide voice (wav), lines, spans (in
seconds from ads.speak), title, optional music and delay (whole frames), and
shots. Each shot specifies file, optional start and limit in frames, and
optional caption height y in output pixels. Set frames to lock a specific
length, e.g. the presenter. Set on_line to start a shot at a spoken line
(one-based). Other shots share the time between these cues.
"""
import argparse
import filecmp
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import ads, gpu  # noqa: E402

TOTAL = 15 * ads.FPS
STYLES = {
    "classic": "",
    "editorial": r"\fnGeorgia\b1\fs66\bord3\shad2\1c&HEBF7FF&",
    "bold": r"\fnImpact\fs78\bord5\shad1\1c&H00E5FF&",
    "minimal": r"\fnArial\b1\fs55\bord2\shad2",
    "note": r"\fnGeorgia\i1\fs62\bord3\1c&HE1F0FF&",
}


def allocate(shots, counts, total=TOTAL):
    """Fill short takes first. Never reuse frames or extend past a reviewed limit."""
    lengths = []
    free = {}
    remaining = total
    for i, (shot, count) in enumerate(zip(shots, counts, strict=True)):
        start = shot.get("start", 0)
        limit = shot.get("limit", count - start)
        n = shot.get("frames", limit)
        if not all(type(v) is int for v in (start, limit, n)) or not (
                start >= 0 and 0 < n <= limit <= count - start):
            raise ValueError(f"invalid frame range for shot {i + 1}")
        if "frames" in shot:
            remaining -= n
            lengths.append(n)
        else:
            free[i] = limit
            lengths.append(0)
    for i in sorted(free, key=free.get):
        lengths[i] = min(free[i], remaining // len(free))
        remaining -= lengths[i]
        del free[i]
    if remaining or not all(n > 0 for n in lengths):
        raise ValueError(f"need exactly {total} distinct source frames")
    return lengths


def delay_frames(plan):
    delay = plan.get("delay", 0)
    if type(delay) is not int or delay < 0:
        raise ValueError("delay must be nonnegative whole frames")
    return delay


def timeline(plan, counts):
    """Keep locked takes and divide each interval between narration cues independently."""
    shots = plan["shots"]
    if len(shots) != len(counts) or not shots:
        raise ValueError("need a frame count for each shot")
    delay = delay_frames(plan)
    boundaries = [(0, 0)]
    for i, shot in enumerate(shots):
        if "on_line" not in shot:
            continue
        line = shot["on_line"]
        if not i or type(line) is not int or not 2 <= line <= len(plan["spans"]):
            raise ValueError(f"invalid on_line for shot {i + 1}")
        frame = round(plan["spans"][line - 1][0] * ads.FPS) + delay
        if not boundaries[-1][1] < frame < TOTAL:
            raise ValueError(f"out-of-order cue for shot {i + 1}")
        boundaries.append((i, frame))
    boundaries.append((len(shots), TOTAL))
    lengths = []
    for (i, start), (j, end) in pairwise(boundaries):
        try:
            lengths.extend(allocate(shots[i:j], counts[i:j], end - start))
        except ValueError as exc:
            raise ValueError(f"shots {i + 1} to {j} cannot fill frames {start} to {end - 1}: {exc}") from exc
    return lengths


def captions(plan, lengths):
    """Split across cuts so a caption can move clear of the next subject."""
    delay = delay_frames(plan)
    look = plan.get("style", "classic")
    if look not in STYLES:
        raise ValueError(f"choose a caption style from {', '.join(STYLES)}")
    header = ads.captions([""], [(0, 0)], "", "", "", 15).split("Dialogue:")[0]
    events = [header]

    def add(a, b, text, style="Cap"):
        text = ads._esc(text)
        if look == "bold":
            text = text.upper()
        start = 0
        for shot, n in zip(plan["shots"], lengths, strict=True):
            lo, hi = max(a, start), min(b, start + n)
            if hi > lo:
                # Floor to centiseconds so the event starts on the intended frame.
                t, u = (ads._ts(f * 100 // ads.FPS / 100) for f in (lo, hi))
                y = int(shot.get("y", 315))
                events.append(f"Dialogue: 0,{t},{u},{style},,0,0,0,,{{\\an5\\pos(510,{y}){STYLES[look]}}}{text}\n")
            start += n

    last = 0
    for i, (line, (a, b)) in enumerate(zip(plan["lines"], plan["spans"], strict=True)):
        if not last <= a < b or b * ads.FPS + delay > TOTAL:
            raise ValueError("speech overlaps or exceeds the spot")
        last = b
        words = 2 if look == "bold" else 4
        for text, s, e in ([(line, a, b)] if not i else ads.chunks(line, a, b, words=words)):
            add(round(s * ads.FPS) + delay, round(e * ads.FPS) + delay, text, "Cap" if i else "Hook")
    if not last:
        raise ValueError("missing narration")
    end = round(last * ads.FPS) + delay
    if TOTAL - end >= ads.FPS:
        add(end + 2, TOTAL, plan["title"], "Hook")
    return "".join(events)


def verify(ff, path, expected, *, audio=True):
    """Decode and check the edit before delivery. Return freeze warnings for review."""
    sound = ["-map", "0:a:0"] if audio else []
    proc = subprocess.run([ff, "-hide_banner", "-nostats", "-xerror", "-i", path,
                           "-map", "0:v:0", *sound, "-vf",
                           "scale=270:-2,freezedetect=n=-50dB:d=0.75",
                           "-progress", "pipe:1", "-f", "null", "-"],
                          capture_output=True, text=True, errors="replace", check=True)
    count = int(re.findall(r"^frame=(\d+)", proc.stdout, re.M)[-1])
    if count != expected:
        raise ValueError(f"expected {expected} decoded frames, got {count}")
    return [float(t) for t in re.findall(r"freeze_start: ([\d.]+)", proc.stderr)]


def check_export(info):
    """Check the file that will actually be reviewed, including its disclosure."""
    streams = {s["codec_type"]: s for s in info["streams"]}
    video = streams.get("video", {})
    if (video.get("width"), video.get("height")) != (ads.W, ads.H):
        raise ValueError("wrong export dimensions")
    for kind in ("audio", "video"):
        if not abs(float(streams.get(kind, {}).get("duration", 0)) - TOTAL / ads.FPS) < 0.01:
            raise ValueError(f"wrong {kind} duration")
    if not info["format"].get("tags", {}).get("comment", "").startswith("AI-generated"):
        raise ValueError("missing AI disclosure in MP4 metadata")


def render(source, out, ff):
    plan = json.loads(source.read_text(encoding="utf8"))
    if not isinstance(plan, dict):
        raise ValueError("expected a JSON object")
    base = source.resolve().parent
    shots = plan["shots"]
    files = [(base / s["file"]).resolve() for s in shots]
    probe = Path(ff).with_name("ffprobe" + Path(ff).suffix)
    counts = []
    for path in files:
        info = json.loads(subprocess.check_output([
            probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=avg_frame_rate,nb_frames", "-of", "json", path]))["streams"][0]
        if info["avg_frame_rate"] != f"{ads.FPS}/1":
            raise ValueError("expected native 24 fps takes")
        counts.append(int(info["nb_frames"]))
    lengths = timeline(plan, counts)
    ranges = {}
    for path, shot, n in zip(files, shots, lengths, strict=True):
        a = shot.get("start", 0)
        if any(a < end and a + n > start for start, end in ranges.setdefault(path, [])):
            raise ValueError("overlapping cuts reuse the same frames")
        ranges[path].append((a, a + n))
    subs = captions(plan, lengths)
    out.mkdir(parents=True, exist_ok=False)
    (out / "fonts").mkdir()
    if Path(ads.FONT).is_file():
        shutil.copy(ads.FONT, out / "fonts")
    (out / "captions.ass").write_text(subs, encoding="utf8")
    (out / "frames.json").write_text(json.dumps(lengths))

    def run(*args):
        subprocess.run([ff, "-v", "error", "-n", *args], cwd=out, check=True)

    with gpu.model_turn():
        delay = plan.get("delay", 0) * 48000 // ads.FPS
        run("-i", base / plan["voice"], "-af", f"aresample=48000,adelay={delay}S:all=1", "voice.wav")
        cuts = []
        warnings = {}
        for i, (path, shot, n) in enumerate(zip(files, shots, lengths, strict=True)):
            name = f"cut{i}.mp4"
            run("-ss", str(shot.get("start", 0) / ads.FPS), "-i", path, "-frames:v", str(n),
                "-an", "-c:v", "libx264", "-crf", "14", *ads.AI_TAG, name)
            # Inspect before assembly can mask a frozen take with grain or phone sway.
            frozen = verify(ff, out / name, n, audio=False)
            if frozen:
                warnings[name] = frozen
            cuts.append(name)
        music = str(base / plan["music"]) if plan.get("music") else None
        ads.assemble(ff, str(out), cuts, [n / ads.FPS for n in lengths], "mix.mp4", music=music)
        run("-i", "mix.mp4", "-t", "15", "-c:v", "copy", "-af", "apad=whole_dur=15",
            "-c:a", "aac", "-b:a", "192k", *ads.AI_TAG, "-movflags", "+faststart", "review.mp4")
        frozen = verify(ff, out / "review.mp4", TOTAL)
        if frozen:
            warnings["review.mp4"] = frozen
        check_export(json.loads(subprocess.check_output([
            probe, "-v", "error", "-show_entries", "stream=codec_type,width,height,duration:format_tags=comment",
            "-of", "json", out / "review.mp4"])))
        report = {"frames": TOTAL, "seconds": TOTAL / ads.FPS, "freeze_starts": warnings,
                  "ai_generated": True, "posting_note": "Enable the platform's AI-generated label before posting."}
        (out / "review.json").write_text(json.dumps(report, indent=2))
        print(report)
        script = Path(__file__).resolve().parents[1] / "harness/builtin_skills/ad-review/scripts/contact_sheet.py"
        env = {**os.environ, "PATH": str(Path(ff).parent) + os.pathsep + os.environ.get("PATH", "")}
        subprocess.run([sys.executable, script, out / "review.mp4", out / "sheet.jpg", "3"], check=True, env=env)
        run("-i", "review.mp4", "-vf", "scale=144:256,tile=12x1", "-frames:v", "1", "opening.jpg")
        marks = [0]
        for i in range(1, len(lengths)):
            cut = sum(lengths[:i])
            marks.extend([cut - 1, cut])
        marks.append(TOTAL - 1)
        select = "+".join(f"eq(n,{k})" for k in sorted(set(marks)))
        rows = (len(marks) + 5) // 6
        run("-i", "review.mp4", "-vf", f"select='{select}',scale=216:384,tile=6x{rows}",
            "-frames:v", "1", "boundaries.jpg")


def gallery(out, workspace, title):
    """Copy only a finished draft, poster and public fields into the local Media grid."""
    report = json.loads((out / "review.json").read_text(encoding="utf8"))
    if (report.get("frames") != TOTAL or report.get("seconds") != 15
            or report.get("ai_generated") is not True or report.get("freeze_starts") != {}):
        raise ValueError("review the export before adding it to Media")
    video = out / "review.mp4"
    poster = out / "cover.jpg"
    if not video.stat().st_size or not poster.stat().st_size:
        raise ValueError("empty video or poster")
    with video.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    folder = workspace / "media"
    folder.mkdir(exist_ok=True)
    stem = "spot-" + digest[:24]
    target = folder / (stem + ".mp4")
    if target.exists():
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise FileExistsError(target)
        return target
    meta = {"tool": "spot", "title": title, "ai_generated": True, "draft": True}
    # Stage on the destination volume. Link the movie last so no partial MP4 is served.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        (stage / "info").write_text(json.dumps(meta), encoding="utf8")
        shutil.copyfile(poster, stage / "poster")
        shutil.copyfile(video, stage / "movie")
        for src, ext in (("info", ".json"), ("poster", ".jpg"), ("movie", ".mp4")):
            dst = folder / (stem + ext)
            try:
                os.link(stage / src, dst)
            except FileExistsError:
                if dst.is_symlink() or not filecmp.cmp(stage / src, dst, shallow=False):
                    raise
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--gallery", type=Path, metavar="WORKSPACE")
    parser.add_argument("--label", help="title for the Media grid")
    args = parser.parse_args()
    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        parser.error("ffmpeg is required")
    render(args.plan, args.out.resolve(), ffmpeg)
    if args.gallery:
        with gpu.model_turn():
            subprocess.run([ffmpeg, "-v", "error", "-n", "-ss", "0.6", "-i", args.out / "review.mp4",
                            "-vf", "scale=360:-2", "-frames:v", "1", args.out / "cover.jpg"], check=True)
        print(gallery(args.out, args.gallery, args.label or args.out.name))
