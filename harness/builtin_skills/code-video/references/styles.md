# Full animations in code: styles, story, voice

Everything here is drawn by the page itself: no photos, no stock, no video model. Pick ONE style and stay in it.

## Story first (15 to 60 seconds)

- **Second 0 to 1.5: the hook.** Something is already happening, and the first words are a question or a claim people want settled: "You
  would not feel yourself fall in." No title card, no "in this video".
- **One idea per sentence, one picture per idea.** A new picture or a clear change every 1.5 to 3 seconds. The picture shows what the
  words do not say.
- **Raise it twice, then turn it.** Bigger, bigger, then the thing nobody expected. End on a picture that could start the video again.
- Facts have to be true. Check numbers with web_search; leave out what you can't check.

## The voice leads

1. Write the script as short lines, one thought each, the way someone would say it to a friend. 2 to 3 words a second.
2. `generate_voice(lines=[...])` (find_tools, studio) gives a wav and the start and end of every line in seconds.
3. Put those times in the page and hang every scene on them. Nothing is timed by guess:
   ```js
   const V=[[0.0,2.1],[2.4,5.0]];                       // from generate_voice
   const line=(t,i)=>cl((t-V[i][0])/(V[i][1]-V[i][0]));  // 0..1 while line i is spoken
   ```
   The picture moves 0.1 s BEFORE the word it belongs to. DURATION = end of the last line + 1.2.
4. Captions: 1 to 4 words at a time, the spoken word in the accent colour, always at the same height.
5. Add sound for what moves: whoosh, pop, tick, thud, made with ffmpeg (`sine`, `anoisesrc`, `afade`) or generate_music for a bed at -18 dB.

## Styles

| Style | Looks like | How to draw it | Good for |
|---|---|---|---|
| Flat vector explainer | round simple shapes, 5 colours, glow, tiny characters with big eyes | SVG or canvas paths, gradients inside shapes, 3 to 5 parallax layers, everything breathes with sine | science, "what if", how things work |
| Whiteboard doodle | black marker on white, a line that draws itself | `stroke-dashoffset` along each path, jitter the points by 1 px every 4 frames, one accent colour | lessons, money, history |
| Stick figure comedy | round head, stick body, very readable poses, exaggerated faces | a skeleton of 10 joints, poses as angle lists, blend between poses with overshoot, smear lines when fast | jokes, relatable moments, stories |
| Paper cut-out | layered paper, soft shadows, slight tilt, torn edges | shapes with a drop shadow, noise texture, move in steps at 12 fps | fairy tale, history, craft |
| Motion poster | one saturated colour with black and white, giant condensed capitals, photos as ink cut-outs, pages; pictures shredded into the next | take `film-poster` and rewrite only its .data.js. Make a photo for at least half the scenes with generate_image: ONE thing, "high contrast black and white photograph, hard side light, plain white background", with cut_out: true, for `pic`, a place at night for `full`; a different picture for every scene. A scene starts .1 s before its line and each word comes when it is said; two or three `shred`; seconds = end of the last line + 1.7 | news, true crime, money, history |
| Kinetic type | words are the actors: they fall, stretch, push each other | one text object per word, set on the voice, scale jumps on stressed words, camera flies between words | quotes, rants, speeches, lyrics |
| Physics toy | marbles, dominoes, ropes, soft balls, endlessly satisfying | fixed-step simulation with a seed, run from 0 to t and cached; a click or note on every hit | loops, music, counting, "which one wins" |
| Generative loop | thousands of particles, flow fields, fractals, morphing geometry | canvas or a shader, all motion as functions of angle so the last frame meets the first | music, calm, wallpaper |
| Data race | bars or lines overtaking each other, big year counter | ease ranks as well as values, label the leader, pause at turning points; real data with its source on screen | rankings, history, money |
| Isometric world | a tiny 3D city, room or machine | three.js with an orthographic camera, soft shadows, warm lamps against blue, things pop in with overshoot | systems, places, business, games |
| Pixel art | 160 x 90 pixels scaled up, 16 colours | draw on a small canvas, `imageSmoothingEnabled=false`, whole pixels only, walk cycles of 4 to 6 frames | nostalgia, games, comedy |
| One line | a single line that keeps turning into the next drawing | resample two paths to the same number of points and blend them, keep the pen moving | feelings, love, a life in 30 seconds |
| Retro poster | grain, two or three inks, sunburst, bold shapes | multiply blend, halftone dots, misprint offset of 3 px | travel, space, products, music |
| Clay or toy 3D | rounded thick shapes, soft light, little dents | three.js, large bevels, roughness 0.9, 12 fps steps, fingerprint noise in the normals | children, food, cute characters |
| Embroidery | satin stitches of real thread on linen in a wooden hoop, restitched as it moves | copy `scripts/embroidery.html`; draw with `thread(colour, angle, length, path)` and `stroke(...)`: every shape gets the direction its thread lies in; big simple shapes, 8 poses a second | lullabies, love, seasons, small stories, gifts |
| Code or terminal | text typing itself, windows, cursors | monospace grid, real typing rhythm with pauses, zoom to the line that matters | software, AI, hacking stories |

## What separates it from a slideshow

- **Characters act.** Anticipation before a move, overshoot after it, blinks every 2 to 4 seconds, eyes look at a thing before the body
  turns to it. A shape with two dots for eyes and good timing is a character.
- **Transitions are ideas:** the planet becomes the pupil of an eye, the falling drop becomes the next title. Zoom through things. No fades.
- **The camera is alive:** drift, push in on the point, shake for two frames on an impact, whip to the next place.
- **Depth:** near things large, dark and slightly blurred, far things pale and slow.
- **Contrast of speed:** hold still for half a second before the big moment. Everything moving all the time reads as nothing.
- Same outline width, same corner radius, same palette in every scene.
