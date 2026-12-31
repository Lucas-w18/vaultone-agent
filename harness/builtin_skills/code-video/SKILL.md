---
name: code-video
description: "Make a professional animated video in code: moving type, product promos, explainers, diagrams, charts, app demos, titles, and real clips or photos inside an animated layout. A web page is drawn frame by frame into an MP4, so text is sharp and motion is smooth. Use for motion graphics, or when a video needs readable words, exact layout or an interface. For live-action footage use generate_video or make_ad."
---

# Video from code

An HTML page draws any moment `t`; `scripts/render.py` makes the MP4. `scripts/motion.js` has the hard parts: easing, type, camera,
match cuts, colours, motion blur, sounds. You write the picture and a list of times.

```
python scripts/scene.py take film-turn myfilm             # a finished film to rewrite: myfilm/scene.html
python scripts/render.py myfilm/scene.html sheet.jpg --sheet 16               # look first
python scripts/render.py myfilm/scene.html cut.jpg --sheet 12 --from 3 --to 4      # one move, close up
python scripts/bed.py pulse 14 bed.wav # quiet music: pulse, clock, wonder, room
python scripts/render.py myfilm/scene.html out.mp4 [--audio bed.wav] # 1080x1920, 30 fps
python scripts/narrate.py out.mp4 voice.wav final.mp4 --lines "0-1.4,1.9-3.7" --at "0.3,2.2"   # voice-over
```

## 1. Start from the closest one

| Take | For |
|---|---|
| `film-turn` | explaining something: one drawing that keeps growing |
| `film-air` | numbers: one real curve, close and then whole (put your data in the .data.js file) |
| `film-ask` | an app, product or launch: real screens and words |
| `film-map` | a map, places, comparing sizes |
| `film-moon` | paper collage: old pictures, one surprising fact |
| `film-water` | a realistic 3D object with one unbroken camera move: globe, water, light, timed to a narrator |
| `film-dolls` | a true story told by the one it happened to: drawn dolls, camera moves, crowds, no graphics card. Rewrite its .data.js and its scenes; the figures are in `film-dolls.figures.js` |
| `film-poster` | news, crime, money: giant words on one colour, cut-out photos, walls of pages, a shredder between pictures. Rewrite only its .data.js |
| `film-frame` | a history or a making-of in one fixed frame: the counter rolls, only the picture changes. Rewrite its .data.js; `frame.py` sets the cuts by the voice |
| `film-blank` | anything else on motion.js |
| `filmed-table.py` | a real-looking shot of an object: read `references/filmed.md` |

Read the page you took, then load_skill(name="code-video", file="references/motion.md") for every call. Keep how it is built; change
story, drawing, colours, times. Other looks: `scene.py list black hole` searches 132 bigger pages.
Also: `references/styles.md` (a story with a narrator), `references/formats.md` (trends, toy town, talking host).
For `film_from_3d`: `scripts/blockout.html` at 1920x1088, 24 fps.

## 2. Plan in five lines

One idea in a sentence. Then 4 to 6 beats for 12 to 16 seconds: time, the words (1 to 5), the picture, what it turns into.
One thing stays through all beats: a line, a shape, a number. Without it you have a slideshow.
Films that explain have a voice-over, unless silence was asked for: one short line per beat, recorded first with `generate_voice` (find_tools, studio); beats last as long
as their line, then `narrate.py` puts each line on its scene.

## 3. What the checks can't see

- **Show the thing the words are about**, drawn, large, half the frame. Cover the words: the pictures alone must still tell it.
- **Every move has a reason:** it shows what matters next. When a headline has landed it stands still and something else moves.
- **Never two leaders.** Words leave, then the picture moves, then new words come.
- **Scenes turn into each other** through something on screen (`cut` with match or from). At most one plain cut or push.
- **Change sizes:** very close, then very wide. Fast steps, then a stop.
- **Two typefaces, one accent, flat grounds.** No gradient cards, glow, floating particles, emoji, icons in circles, or bounce on everything.
- **Real words, real numbers.** Check facts with web_search.

## 4. Check it

`render.py` lists what is wrong: cut off, too small, too faint, gone too soon, under the app's buttons, all at once, no easing, too still.
Fix every line. Then view_image the sheet like someone new to it: what do I read, where do I look, is any frame empty,
crowded, like the last? Look at each cut close up. Three rounds. Then the MP4.

Without motion.js: any page with `window.DURATION` and `window.seek = t => {...}`. Everything from `t`: no timers, no CSS transitions, no
unseeded random, no network. A clip in the page: `ffmpeg -i clip.mp4 -q:v 3 clip/%03d.jpg`; in `each` set the image to frame
`1 + Math.floor(t * 24)` and return `img.decode()`.
