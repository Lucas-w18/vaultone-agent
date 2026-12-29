"""What is said in a recording: what the owner tells the harness, and what an actor really says. A video model that speaks by itself can look right and say something else: of two takes of "That's Dad's song."
one said "And why is there land?" (12-23), and nobody notices who only looks at pictures. Both listeners run on the CPU, so they
never wait for the graphics card: Parakeet for the owner (0.8 s a sentence where Whisper took 3.7, both without a wrong word, 12-29), Whisper small.en for films."""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
import tempfile
import threading


def _paths(cfg: dict) -> tuple[str, str] | None:
    from . import ads
    root = cfg.get("ming_tts_dir", ads.MING_TTS_DIR)
    py = os.path.join(root, ".venv", *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
    model = cfg.get("whisper_dir", ads.WHISPER_DIR)
    return (py, model) if os.path.isfile(py) and os.path.isdir(model) else None


def available(cfg: dict) -> bool:
    return _paths(cfg) is not None


PARAKEET = ("encoder-model.int8.onnx", "decoder_joint-model.int8.onnx", "nemo128.onnx", "vocab.txt", "config.json")
_ear, _one = None, threading.Lock()


def dictation() -> str:
    """The folder of the model that writes down what the owner says; "" when it is not installed."""
    import importlib.util

    from .paths import AI_DIR
    folder = os.path.join(AI_DIR, "parakeet")
    return folder if importlib.util.find_spec("onnx_asr") and all(os.path.isfile(os.path.join(folder, f)) for f in PARAKEET) else ""


def dictated(recording: bytes, ffmpeg: str) -> str:
    """The owner's words out of whatever a browser records (webm, mp4, ogg). The model stays loaded: it takes 1.5 s to load and under 1 s to listen."""
    global _ear
    with tempfile.TemporaryDirectory() as d:
        raw, wav = os.path.join(d, "in"), os.path.join(d, "said.wav")
        with open(raw, "wb") as f:
            f.write(recording)
        p = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", raw, "-vn", "-ar", "16000", "-ac", "1", wav], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        if p.returncode or not os.path.isfile(wav):
            raise ValueError("that recording could not be read")
        with _one:
            if _ear is None:
                import onnx_asr
                _ear = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", dictation(), quantization="int8", providers=["CPUExecutionProvider"])
            return str(_ear.recognize(wav)).strip()


def heard(cfg: dict, wav: str) -> str:
    """The words in a recording; "" when nobody speaks."""
    paths = _paths(cfg)
    if not paths:
        raise RuntimeError("no speech recognition installed")
    p = subprocess.run([paths[0], os.path.abspath(__file__), paths[1], wav], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=300)
    if p.returncode:
        raise RuntimeError(f"speech recognition failed: {p.stderr.strip()[-200:]}")
    return p.stdout.strip()


NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]     # the recogniser writes "Three days" as "3 days"


def match(line: str, said: str) -> float:
    """How much of the line was said, 0 to 1. By letters, so "Dad's" and "dads" are the same word and one misheard word does not sink a line."""
    a, b = (re.sub(r"\b\d\d?\b", lambda m: NUMBERS[int(m[0])] if int(m[0]) < len(NUMBERS) else m[0], re.sub(r"[^a-z0-9 ]", "", x.lower().replace("-", " "))) for x in (line, said))
    return difflib.SequenceMatcher(None, " ".join(a.split()), " ".join(b.split()), autojunk=False).ratio() if a.strip() and b.strip() else 0.0


ENOUGH = .85


if __name__ == "__main__":
    from faster_whisper import WhisperModel
    sys.stdout.reconfigure(encoding="utf-8")
    segments, _ = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=sys.argv[1], local_files_only=True).transcribe(sys.argv[2], beam_size=5, language="en")
    print(" ".join(s.text.strip() for s in segments))
