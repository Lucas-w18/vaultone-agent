# A shot that looks filmed: scripts/filmed.py

For one object, a table, a room corner, a machine: 5 to 10 seconds nobody takes for 3D. No people. Blender renders it (Cycles), from a short Python file.

1. Copy `scripts/filmed-table.py` to `shot.py` and change it. Blender's Python here: `C:/ai/blender-bpy/.venv/Scripts/python.exe` (else `pip install bpy`).
2. Things, surfaces and rooms: names from polyhaven.com (all CC0). `python filmed.py get kitchen_wood:4k comfy_cafe:4k`, or let the shot fetch them.
3. Look small: `<blender python> filmed.py shot.py frames --sheet 8 --scale 40 --samples 24`, then view `frames/sheet.jpg`. Four rounds.
4. All frames: `--gpu --minutes 8`, again until it stops asking. Rendering is heavy work: one job at a time on the PC.
5. `<blender python> filmed.py shot.py film.mp4 --develop frames --audio sound.wav`

| Call | |
|---|---|
| `film(seconds, look={...})` | first. look: exposure, contrast, warm, glow, grain, colour |
| `room(name, turn, strength)` | the HDRI around it. Try 4 turns: a window behind the subject is best |
| `sun(high, turn, strength)`, `window(sun)` | low sun from behind (turn -30), cut by a window and leaves that sway |
| `place(name, at, turn, only=[...])` | a scanned model in its true size, in metres |
| `surface(name, metres)`, `dust(at, around)` | a scanned material; specks on it |
| `camera(path, look, lens, fstop, focus)` | `[(second, (x, y, z)), ...]`, held by a real hand (tracked movement) |
| `follow(object, times, places, quats)` | puts an object where your physics says, blurred along its real path |
| `track({"a": (x, y, z)})` | points.js: where a part is on the picture, for words over the film |

What made it real, most important first:
- **Sun against shade.** A hard patch of low sun, the rest dark. Even light looks like 3D.
- **A move with weight.** Work it out as physics (a spinning coin: 1/67000 s steps), never by easing. Its sound comes from the same numbers.
- **Few sharp things.** Lens 60, f/9, 25 cm away: the background is only colour. The focus arrives late.
- **True sizes**, scanned things, nothing perfect: smudges, dust, dents, wear on raised parts and dirt in the low ones.
- **The camera is a phone in a hand:** small moves, rolling shutter, grain, a little glow, a window that burns out.

What gives it away: a wood grain too large for the object, the same shine everywhere, scratches all of one length, an empty background, metal in a white room (it needs dark things to mirror).

For a cutaway or a machine: the same script with `shake=0` and plain materials; then lay words over it in a motion.js page (frames in `clip/`, `track` for the lines).
