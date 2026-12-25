"""Qwen3-TTS VoiceDesign, run in its own venv (C:/ai/qwen-tts/venv): reads a
whole ad script in one take, in a voice described in words, and reports
where each line starts and ends. Standalone on purpose: it never imports the
harness, so its torch/transformers stay out of the harness venv.

    python tts_qwen.py job.json      # {"lines": [...], "voice": "...", "out": "x.wav", "model": dir}
    -> prints {"spans": [[start, end], ...]}
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel


def spans_for(wav: np.ndarray, sr: int, lines: list[str]) -> list[list[float]]:
    """Line boundaries: each line's share of the letters, moved to the quietest
    moment (the pause between sentences) within 0.5 s of that estimate."""
    hop = int(sr * 0.02)
    energy = np.array([np.sqrt(np.mean(wav[i:i + hop] ** 2)) for i in range(0, len(wav) - hop, hop)])
    loud = np.nonzero(energy > energy.max() * 0.05)[0]
    start, end = (loud[0] * hop / sr, (loud[-1] + 1) * hop / sr) if len(loud) else (0.0, len(wav) / sr)
    total = sum(len(x) for x in lines)
    cuts, acc = [], 0
    for x in lines[:-1]:
        acc += len(x)
        guess = start + (end - start) * acc / total
        lo, hi = int((guess - 0.5) * sr / hop), int((guess + 0.5) * sr / hop)
        lo, hi = max(lo, 0), min(hi, len(energy) - 1)
        cuts.append((lo + int(np.argmin(energy[lo:hi + 1]))) * hop / sr if hi > lo else guess)
    bounds = [start] + cuts + [end]
    return [[round(bounds[i], 3), round(bounds[i + 1], 3)] for i in range(len(lines))]


def main() -> None:
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    model = Qwen3TTSModel.from_pretrained(job["model"], device_map="cuda:0", dtype=torch.bfloat16)
    wavs, sr = model.generate_voice_design(text=" ".join(job["lines"]), instruct=job["voice"], language="English")
    wav = np.asarray(wavs[0], dtype=np.float32)
    sf.write(job["out"], wav, sr)
    print(json.dumps({"spans": spans_for(wav, sr, job["lines"]), "seconds": len(wav) / sr}))


if __name__ == "__main__":
    main()
