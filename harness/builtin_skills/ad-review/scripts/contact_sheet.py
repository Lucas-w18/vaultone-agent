"""Tile a video into one image a reviewer can read: N frames a second, 10 across.

usage: python contact_sheet.py VIDEO OUT.jpg [fps=2.5]
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from harness.paths import find_ffmpeg  # noqa: E402


def ffmpeg() -> str:
    """The shared ffmpeg lookup (harness.paths.find_ffmpeg); exits when none is found."""
    found = find_ffmpeg()
    if found:
        return found
    sys.exit("ffmpeg not found")


def main(video: str, out: str, fps: float = 2.5) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", video, "-vf",
                    f"fps={fps},scale=216:-1,tile=10x5", "-frames:v", "1", out], check=True)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 2.5)
