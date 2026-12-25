"""Make deterministic game cues with the optional ZzFX 1.4.0 synth."""
import argparse
import base64
import hashlib
import json
import os
import subprocess
import wave
from pathlib import Path

from harness.gpu import model_turn

RATE = 44100
ENGINE_HASH = "43f321101a935892c112a291e2e943b4da33159b43fcd4a21f3eae710f4a27ff"

# (semitones from A4, milliseconds). The eight-beat loop runs at 120 BPM.
SCORES = {
    "pickup": [(3, 80), (10, 160)],
    "miss": [(-5, 120), (-10, 240)],
    "clear": [(-2, 120), (2, 120), (5, 120), (10, 440)],
    "loop": [(-12, 250), (-5, 250), (3, 500), (2, 250), (-5, 250), (-2, 500),
             (-17, 250), (-10, 250), (-2, 500), (5, 250), (2, 250), (-5, 500)],
}

# Only the browser playback API needs AudioContext. Build the samples offline.
RENDER = """
import {readFileSync} from 'node:fs';
const {source, notes} = JSON.parse(readFileSync(0, 'utf8'));
globalThis.AudioContext = class {};
const {ZZFX} = await import('data:text/javascript;base64,' + source);
for (const [pitch, ms] of notes) {
    const duration = ms / 1000;
    const samples = ZZFX.buildSamples(.65, 0, ZZFX.getNote(pitch),
        .012, duration * .15, duration * .85 - .012);
    const pcm = Buffer.alloc(Math.round(duration * ZZFX.sampleRate) * 2);
    // Leave the final sample silent at every splice, including loop wrap.
    for (let i = 0; i < samples.length - 1; i++)
        pcm.writeInt16LE(Math.round(samples[i] * 32767), i * 2);
    process.stdout.write(pcm);
}
"""


def synth(notes):
    default = "C:/ai" if os.name == "nt" else Path.home() / "ai"
    engine = Path(os.environ.get("VAULTONE_AI_DIR") or default) / "zzfx/package/ZzFX.js"
    source = engine.read_bytes()
    if hashlib.sha256(source).hexdigest() != ENGINE_HASH:
        raise ValueError(f"Expected the original zzfx@1.4.0 module at {engine}")
    data = {"source": base64.b64encode(source).decode("ascii"), "notes": notes}
    result = subprocess.run(["node", "--input-type=module", "-e", RENDER],
                            input=json.dumps(data).encode(), stdout=subprocess.PIPE,
                            timeout=15, check=True)
    if len(result.stdout) != 2 * sum(round(ms * RATE / 1000) for _, ms in notes):
        raise ValueError("Unexpected PCM length from ZzFX")
    return result.stdout


def write_cue(name, path):
    if path.suffix.lower() != ".wav":
        raise ValueError("Use a .wav output")
    with model_turn():
        pcm = synth(SCORES[name])
    with path.open("xb") as stream, wave.open(stream, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        out.writeframes(pcm)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zzfx", required=True, choices=SCORES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        write_cue(args.zzfx, args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
