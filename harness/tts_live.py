"""Phonon (gradium, Apache-2.0) kept loaded: one JSON line in {"text", "out", "voice"}, "ok" out. Runs in the voice's own venv."""
import json
import os
import sys


def main() -> None:
    sys.path.insert(0, sys.argv[1])
    os.chdir(sys.argv[1])
    answers, sys.stdout = sys.stdout, sys.stderr      # whatever the library prints is not an answer
    import ptts
    tts = ptts.TTS("hf://gradium/phonon-31m-en", lang="en", quant="q8")
    for line in sys.stdin:
        try:
            job = json.loads(line)
            tts.save(job["out"], job["text"], voice=job["voice"])
            print("ok", file=answers, flush=True)
        except Exception as e:  # one bad line must not end the voice
            print("failed " + " ".join(str(e).split())[:200], file=answers, flush=True)


if __name__ == "__main__":
    main()
