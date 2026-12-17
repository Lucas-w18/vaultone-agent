---
name: godot-games
description: "Make a small playable game on this PC with Godot 4 (MIT licence): write the project as text files, run it headless to catch errors, play-test it with a scripted bot, and export a web build that runs in any browser. Use when asked for a game, a playable ad, an interactive toy, or a game asset test."
---

# Making a game with Godot

Godot projects are plain text, so you write the whole game with file tools and check it from the shell.
Godot is at `$VAULTONE_AI_DIR/godot/Godot_v4.8-stable_win64_console.exe` (`C:/ai/godot` on Windows), referred to as `GODOT` below.
Use the `_console` build: it prints errors to the shell.

## 1. Pick a game that ships

Pick one mechanic that is fun inside 10 seconds, for example dodge, stack, match, aim and release, or survive waves.
Don't plan levels you can't test. One polished screen beats five broken ones.
Keep the art simple: shapes, `generate_image` sprites with transparent backgrounds, or `generate_3d` .glb models.

For full tracks use `generate_music` (ACE-Step). For a short, repeatable game cue, the optional
`scripts/cues.py` beside this skill writes a mono 44.1 kHz PCM WAV. Run it with the harness Python
and Node 24 on PATH. Choose `pickup`, `miss`, `clear` or `loop` (four seconds at 120 BPM).
Enable looping in Godot's WAV import settings for the last one. Use a fresh filename each time.

```
python scripts/cues.py --zzfx pickup game/assets/pickup.wav
```

Install once in a new `zzfx` folder under `VAULTONE_AI_DIR` (default `C:/ai` on Windows, `~/ai`
elsewhere). Run `npm pack --ignore-scripts zzfx@1.4.0` there, then `tar -xf zzfx-1.4.0.tgz`.
The script checks the hash of `package/ZzFX.js` before running it offline. [ZzFX](https://github.com/KilledByAPixel/ZzFX)
is MIT licensed for commercial use. Keep the copyright and license notice if shipping its code.
The WAVs use original note sequences and no external samples.

## 2. Project layout

```
game/
  project.godot          # [application] run/main_scene="res://main.tscn"; [rendering] renderer="gl_compatibility"
  main.tscn              # the root scene
  main.gd                # its script (GDScript 2: typed vars, @onready, signals)
  export_presets.cfg     # the Web preset below
  assets/                # png, glb, ogg
```

Use `renderer/rendering_method="gl_compatibility"` in project.godot. The web export needs it, and it runs on any phone.

You can build scenes in code from `_ready()` instead of writing big .tscn files.
That is easier to write correctly by hand. A main.tscn only needs one Node2D or Node3D with main.gd attached.

GDScript traps that break the build:
- `var d := x` only works when Godot knows x's type. Values from an untyped Array, a Dictionary, `get_node()`, or
  an untyped function need `var d: float = x` (or `Vector2`, `int` ...).
- An autoload script must `extends Node`.
- `get_tree().quit()` when the bot is done or the player dies, or the run never ends.

Traps that build fine but look broken:
- Child nodes draw on top of their parent. A node's own `_draw()` ends up behind a background `ColorRect`
  you added as its child. Draw the player in its own child node added after the background, or give the
  background `show_behind_parent = true`.

## 3. Check it without a screen

```
GODOT --headless --path game --import                 # imports assets; run after adding any file
GODOT --headless --path game --quit-after 600         # runs ~10 s of the game; every SCRIPT ERROR prints here
```

Fix every `SCRIPT ERROR` and `ERROR` line before you go on. A run with zero errors is the minimum.
It does not prove the game is fun.

## 4. Play-test with a bot

Add `autoplay.gd` as an autoload, active only when `OS.get_cmdline_user_args()` has `--bot`.
It feeds inputs (`Input.action_press`), and every second it prints one line, for example `t=3 score=40 alive=true`.
At the end it prints `RESULT ...` and calls `get_tree().quit()`. It must also quit when the player dies, or the
run never ends; `--quit-after` is only the safety limit.

Run it like this:

```
GODOT --headless --path game --quit-after 3000 -- --bot
```

Read the lines and check the game works as designed:
- the score goes up;
- losing is possible;
- a round takes the time you meant it to.

Tune speeds and spawn rates from these numbers, not by guessing.

## 5. See it

Take screenshots with `get_viewport().get_texture().get_image().save_png("user://shot.png")` from the bot.
This needs a window, so run without `--headless`.
Look at them with `view_image`, and fix anything unreadable, off-screen or ugly.

## 6. Export for the web

Create export_presets.cfg:

```
[preset.0]
name="Web"
platform="Web"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="build/index.html"

[preset.0.options]
variant/thread_support=false
```

Then export:

```
mkdir game/build
GODOT --headless --path game --export-release "Web" build/index.html
```

`build/` is the whole game: index.html plus .wasm and .pck files. Threads are off, so it runs on any static host
(itch.io, GitHub Pages, a Shopify page) without special headers.
Before you say it's done, serve it locally to check: `python -m http.server -d game/build 8060`.

## Rules

- A game is done only when the headless run has no errors, the bot run shows the mechanic works, and the web build exists.
- Write the controls on screen, and make it work with both touch and keyboard.
- Use only your own or generated assets. Don't copy existing games' names, characters, art, music or levels.
