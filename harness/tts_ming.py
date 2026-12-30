"""Ming-3.0-tts (inclusionAI, MIT), run in its own venv (C:/ai/ming-tts/.venv): reads a
whole ad script in one take, in a voice described in words, with a breath between
longer lines, and reports where each line starts and ends from Whisper's word
timings (so talking shots and captions are cut on the words actually spoken).
Standalone on purpose: it never imports the harness.

    python tts_ming.py job.json   # {"lines": [...], "voice": "...", "out": "x.wav", "model": dir, "code": dir,
                                  #  "whisper": dir}
    -> prints {"spans": [[start, end], ...], "heard": "what Whisper heard"}
"""
import json
import os
import re
import sys
from itertools import pairwise
from pathlib import Path

import numpy as np
import soundfile as sf


def script(lines: list[str]) -> str:
    """One take; a breath before a line that follows a long one, as people do."""
    out = [lines[0]]
    for prev, line in pairwise(lines):
        out.append(("[Breathing] " if len(prev.split()) >= 9 else "") + line)
    return " ".join(out)


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def spans_for(words: list[tuple], lines: list[str], total: float) -> list[list[float]]:
    """Each line's (start, end) from Whisper's words: walk the script's words in order and
    match them to what was heard (numbers may come back as digits, so a miss just moves on)."""
    heard = [(_norm(w), a, b) for w, a, b in words if _norm(w)]
    spans, j, found = [], 0, []
    for line in lines:
        mine = [_norm(w) for w in line.split() if _norm(w)]
        start = end = None
        hits = []
        for n, w in enumerate(mine):
            for k in range(j, min(j + 4, len(heard))):            # small look-ahead: a dropped or merged word
                if heard[k][0] == w or (len(w) > 3 and heard[k][0].startswith(w[:4])):
                    start = heard[k][1] if start is None else start
                    end, j = heard[k][2], k + 1
                    hits.append((n, k))
                    break
        spans.append([start, end])
        found.append((hits[0][1], hits[-1][1], hits[0][0] == 0, hits[-1][0] == len(mine) - 1) if hits else None)
    # "Number twelve" came back as "Number 12": the line ended after "Number", and the film lost the rest (12-30). What was heard between two lines belongs to the one that misses a word there
    edges = [(i, a, b) for i, (a, b) in enumerate(pairwise([(-1, -1, True, True), *found, (len(heard), len(heard), True, True)]))]
    for i, a, b in edges:                                          # a: line i - 1, b: line i
        if a and b and b[0] - a[1] > 1:
            left, right = a[1] + 1, b[0] - 1
            cut = right + 1 if b[2] else left if a[3] else max(range(left, right + 2), key=lambda k: heard[k][1] - heard[k - 1][2])
            if cut > left and not a[3]:
                spans[i - 1][1] = heard[cut - 1][2]
            if cut <= right and not b[2]:
                spans[i][0] = heard[cut][1]
    # a line Whisper did not place sits between its neighbours
    for i, s in enumerate(spans):
        if s[0] is None:
            lo = spans[i - 1][1] if i and spans[i - 1][1] is not None else 0.0
            hi = next((x[0] for x in spans[i + 1:] if x[0] is not None), total)
            spans[i] = [lo, hi]
    return [[round(a, 3), round(b, 3)] for a, b in spans]


def snug(spans: list, wav, sr: int) -> list[list[float]]:
    """Each line from silence to silence: Whisper marks a word late, and "Valentine's" and "Pray" lost their first sound in the film (12-30)."""
    step = sr // 100
    loud = np.sqrt((np.asarray(wav, np.float32)[:len(wav) // step * step].reshape(-1, step) ** 2).mean(1))
    quiet = loud < .06 * np.percentile(loud, 95)
    still = lambda k: quiet[max(0, k - 2):k + 3].all()                                                                  # noqa: E731
    out = []
    for i, (a, b) in enumerate(spans):
        first, last = int(a * 100), int(b * 100)
        lo = max(first - 40, int((spans[i - 1][1]) * 100) + 1 if i else 0)
        hi = min(last + 40, int(spans[i + 1][0] * 100) - 1 if i + 1 < len(spans) else len(quiet) - 1)
        s = next((k for k in range(min(first, len(quiet) - 1), lo - 1, -1) if still(k)), first)
        e = next((k for k in range(last, hi + 1) if still(k)), last)
        out.append([round(float(min(a, s / 100)), 3), round(float(max(b, e / 100)), 3)])
    return out


def main() -> None:
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sys.path.insert(0, job["code"])
    os.chdir(job["code"])
    import torch
    if job.get("speaker"):   # Phonon (gradium, Apache-2.0): a recorded catalogue voice, the most natural to the ear
        import ptts
        tts = ptts.TTS("hf://gradium/phonon-31m-en", lang="en", quant="q8")
        tts.save(job["out"], " ".join(job["lines"]), voice=job["speaker"])
        wav, sr = sf.read(job["out"], dtype="float32")
        _time(job, wav, sr)
        return
    from ming_tts import MingTTS
    free = torch.cuda.mem_get_info()[0] if torch.cuda.is_available() else 0
    dev = "cuda:0" if free > 4e9 else "cpu"                    # a render holding the card: the CPU, slower
    model = MingTTS(job["model"], device=dev, text_normalization=False)
    if dev == "cpu":
        model.model = model.model.float()                      # bf16 matmuls fail on the CPU path
    ref = job.get("ref")
    if ref:   # a real person's recorded voice (their consent): cloned, the most natural result there is
        wav = model.synthesize(task="TTS", language_id="English", text=script(job["lines"]),
                               prompt_wav_path=ref["wav"], prompt_text=ref["text"], use_spk_emb=True, raw_text=True)
    else:
        wav = model.synthesize(task="VOICE_DESIGN", text=script(job["lines"]), controls={"style": job["voice"]},
                               use_zero_spk_emb=True, raw_text=True)
    wav = wav.squeeze(0).float().cpu().numpy().astype(np.float32)
    sf.write(job["out"], wav, 44100)
    del model
    torch.cuda.empty_cache()
    _time(job, wav, 44100)


def _time(job: dict, wav, sr: int) -> None:
    from faster_whisper import WhisperModel
    asr = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=job["whisper"])
    segs, _ = asr.transcribe(job["out"], beam_size=5, word_timestamps=True)
    words = [(w.word, w.start, w.end) for s in segs for w in s.words]
    print(json.dumps({"spans": snug(spans_for(words, job["lines"], len(wav) / sr), wav, sr),
                      "heard": " ".join(w for w, _, _ in words).strip(), "seconds": len(wav) / sr}))


if __name__ == "__main__":
    main()
