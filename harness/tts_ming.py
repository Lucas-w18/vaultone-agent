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
    spans, j = [], 0
    for line in lines:
        mine = [_norm(w) for w in line.split() if _norm(w)]
        start = end = None
        for w in mine:
            for k in range(j, min(j + 4, len(heard))):            # small look-ahead: a dropped or merged word
                if heard[k][0] == w or (len(w) > 3 and heard[k][0].startswith(w[:4])):
                    start = heard[k][1] if start is None else start
                    end, j = heard[k][2], k + 1
                    break
        spans.append([start, end])
    # a line Whisper did not place sits between its neighbours
    for i, s in enumerate(spans):
        if s[0] is None:
            lo = spans[i - 1][1] if i and spans[i - 1][1] is not None else 0.0
            hi = next((x[0] for x in spans[i + 1:] if x[0] is not None), total)
            spans[i] = [lo, hi]
    return [[round(a, 3), round(b, 3)] for a, b in spans]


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
    print(json.dumps({"spans": spans_for(words, job["lines"], len(wav) / sr),
                      "heard": " ".join(w for w, _, _ in words).strip(), "seconds": len(wav) / sr}))


if __name__ == "__main__":
    main()
