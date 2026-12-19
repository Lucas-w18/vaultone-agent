"""Tile a video into one image a reviewer can read: N frames a second, 10 across.

usage: python contact_sheet.py VIDEO OUT.jpg [fps=2.5]
"""
import os
import shutil
import subprocess
import sys


def ffmpeg() -> str:
    """ffmpeg on PATH, else one under VAULTONE_AI_DIR/ffmpeg (C:/ai or ~/ai by default)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    root = os.path.join(os.environ.get("VAULTONE_AI_DIR") or ("C:/ai" if os.name == "nt" else os.path.expanduser("~/ai")),
                        "ffmpeg")
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for d, _, files in os.walk(root):
        if name in files:
            return os.path.join(d, name)
    sys.exit("ffmpeg not found")


def main(video: str, out: str, fps: float = 2.5) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", video, "-vf",
                    f"fps={fps},scale=216:-1,tile=10x5", "-frames:v", "1", out], check=True)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 2.5)
