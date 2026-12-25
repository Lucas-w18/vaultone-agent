---
name: web-games
description: "Make a polished 2D or 3D game (or interactive 3D page) that opens from a link in any browser, phone included, with three.js or canvas: design, controls, feel, graphics, HUD, and a script that plays it and reports what is broken. Use for browser games and 3D web pages. For a game built in an engine use godot-games."
---

# Browser games

One folder with `index.html` and the files it needs, no build step and nothing from the internet: it can be opened, sent,
hosted anywhere or sold as it is. For 3D, get three.js (MIT) once and copy both files beside the page:

```
npm pack three && tar -xzf three-*.tgz package/build package/LICENSE
```

`three.module.js` and `three.core.js`, plus `<script type="importmap">{"imports":{"three":"./three.module.js"}}</script>`.

## 1. Design, five lines

What the player does (one verb), what they want, what gets in the way, what changes over a minute, what a better player
does differently. If the first ten seconds aren't fun with grey boxes, change this and not the graphics.

## 2. Playable first

- State in one object: `window.game = { state: { score: 0, lives: 3, over: false } }`. The test script reads it.
- One `update(dt)` and one `draw()`; clamp `dt` to 0.05 s. Fixed order: input, move, hit, score, effects, draw.
- Keys and touch from the start. On a phone the thumb covers the lower third: nothing important there.
- Start in play or one tap from it. After losing, restart in under a second without a menu.
- Hitboxes kinder than the picture for the player, larger for what they collect.

## 3. Make it feel good

Every action answers within one frame: something moves, sounds and changes size. Then read, when you get there:

| Read with load_skill(name, file=...) | for |
|---|---|
| `references/game-feel.md` | hits, shake, pauses, camera, sound cues |
| `references/genre-design.md` | levels and difficulty for the kind of game |
| `references/authoring-recipes.md` | models, lights and shadows built in code |
| `references/technical-art.md` | keeping it at 60 frames a second |
| `references/shader-cookbook.md` | materials, sky, glow |
| `references/ui-patterns.md` | HUD, menus, touch buttons |
| `references/vfx-architecture.md`, `vfx-geometry-and-motion.md`, `vfx-shaders-and-textures.md` | explosions, trails, magic |
| `references/physics-engine-selection.md` | only when it needs real physics |

They were written for a TypeScript project with sibling skills (`threejs-...`) that aren't here: take the values and the
code, and skip what refers to those. Pictures and sound: `generate_image`, `generate_music`, and Web Audio for effects.

## 4. Play it, every time you change something

```
python scripts/play.py index.html sheet.jpg --keys "Space@1 ArrowLeft@2:0.5"
python scripts/play.py index.html phone.jpg --phone
```

Fix every line it prints, then look at the sheet with view_image: can you tell what to do, who you are, what hurts, what
the score is? Play once to win and once to lose, with keys that do that, and check that the state says so. A game nobody
has lost and won is not finished.
