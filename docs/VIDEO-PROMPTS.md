# Writing a video

Studio, `make_ad` and the agents all take the same script. Pick a **type** (what happens: talking, POV,
demo, story...), a **look** (how it is filmed), then write the lines and shots. "Write it for me" fills
everything in from the photo; you can change any of it.

## A shot

One line per shot, in story order:

```
camera: first frame | moves: the action, beat by beat | sound: what you hear | show: what must be seen
```

- **camera**: `talk`, `push in`, `handheld`, `orbit`, `macro`, `dolly`, `pov`, `static`, `pull back`,
  `tilt up`, `fpv`, `crash zoom`. Leave it out and shots go by position.
- **first frame**: who, where, the light. This becomes the still the video starts from, so be concrete:
  age, build, clothes, where each hand is, what holds what.
- **moves**: one action as 3-5 beats joined with "then", ending in an end state
  ("lifts the scraper, then pulls it down the glass in one stroke, then holds up the clear windshield").
  A clip with no end state drifts or loops.
- **sound** (optional): what you would really hear ("boots on snow, plastic scraping ice"). The video
  model makes it with the picture, in sync; it plays under the voice. Left out, the shot gets the quiet
  ambience of the place. Never music or voices here: those come from the voice-over and music bed.
- **show**: the one thing the viewer must see. The still and every take are checked for it.

A `talk` shot has no moves: the person says that slot's words to the lens, and the clip is
re-rolled until SyncNet says the lips follow the voice.

## Looks

| look | what it is |
|---|---|
| `ugc` (default) | a customer's own phone video: natural, a little imperfect |
| `documentary` | observational, available light, unposed |
| `cinematic` | a film scene: 35mm lens, motivated light, colour grade |
| `studio` | product commercial: seamless backdrop, soft key and rim light |
| `film` | nostalgic 16mm: warm, grainy, halation |
| `animated` | a 3D animated short |
| `claymation` | handmade plasticine on a cardboard-and-felt set, stepped stop-motion feel |
| `anime` | hand-drawn 2D anime: cel shading, limited animation, painted backgrounds |
| `infographic` | flat 2D motion graphics: shapes, icons, simple diagrams (captions carry the words) |

A look also sets how the voice sounds recorded: a phone a metre away (`ugc`, `documentary`), a quiet
room (`cinematic`, `film`) or clean (`studio`, `animated`, `claymation`, `anime`, `infographic`). A look sets the stills' description, the end of every motion prompt, and what the quality check
holds each shot to (the photographic looks must pass as real; `animated` may look like a cartoon
but anatomy and physics must still make sense). They live in `harness/prompting.py`, `LOOKS`;
add one there with the same four fields.

## How a shot is built

1. **Character image**: anyone in the ad gets one reference sheet first (front, three-quarter, side,
   back, a neutral and a smiling close-up); every scene is drawn from it, so the face and outfit hold.
2. **Scene image**: camera angle and lens for the move (`talk` = eye level, 26mm phone at arm's length;
   `macro` = extreme close-up), the scene, the look's light, real physics (everything rests on or is held
   by something, shadows and reflections match the light); checked by the vision model and redrawn if wrong.
3. **Motion**: the action with its end state, the camera relative to the subject, weight, contact and
   gravity, the scene's sound; every take checked frame by frame and re-rolled if it breaks.

## What the harness does with it

`harness/prompting.py` rewrites each shot the way LTX-2.5 and Wan 2.2 are trained to read prompts:

- one present-tense paragraph, **the action first**, then the camera relative to the subject and
  where it settles, then the look;
- the still is not described again (the model would redraw it instead of animating it);
- water, smoke, hair and fabric are told to move gently (calm physics stays stable);
- no negative prompts and no "realistic, 8K, masterpiece": the distilled models run at guidance 1,
  where neither does anything; every rule is said as what should be there;
- talking shots quote the exact words heard in that slot, ask for natural lip-sync to the audio,
  pin a blink, an eyebrow raise and a nod to words, hold the camera still, and start with a beat of
  stillness (cut off afterwards) so the lips have something to lock onto;
- shots cut on the pause between two spoken lines, so no talking shot starts mid-word;
- the mix keeps each shot's own sound under the voice, with a faint room tone throughout: a real mic
  never records digital silence, and dead air between words is one of the clearest tells of a
  synthetic voice.

Sources: the LTX-2.5 prompt guide (ltx.io/blog/ltx-2-5-prompt-guide), the LTX open-source prompting
docs (docs.ltx.io), and community talking-avatar write-ups for LTX-2.5.

## The edit

Hard cuts with a short synthesised whoosh ending on each one; a talking shot of 3 s or more punches in
12% halfway through (a jump cut: the picture is cropped, never retimed, so the lips stay on the voice);
captions are 1-3 words with one keyword in gold and a small pop-in. Research notes:
`docs/research/AI-VIDEO-METHODS.md`.

## The voice

Ming-3.0-tts reads the script in one take (breaths between long lines), and each line is timed on the
words Whisper hears, so talking shots and captions land on the right word. A voice described in words
is good; a real voice is better. For a voice nobody can tell apart from a person, record 10-20 seconds
of someone talking naturally (yourself, or someone who has agreed to it), and set in the media config:

```yaml
voice_ref: {wav: "C:/voices/me.wav", text: "exactly what is said in the recording"}
```

Every ad then speaks in that voice. Only clone a voice with its owner's permission.

## Material looks and hook moves (from Higgsfield's style and viral galleries, 2026-12-12)

Their animation styles are named by material (Knitted, Vinyl Toy, Paper, Gouache), because the material, its
light and how it moves is something a model can draw. Here: `toy`, `knitted`, `papercraft`, `painted`, plus
`editorial` (colour-block sets, hard sun, one surprising prop: their product-shot templates).

Their viral hooks are impossible moments. Two that a real camera can do are camera keys: `freeze` (bullet time:
the action hangs while the camera arcs; gravity isn't asked for) and `dive` (a drone plunge onto the subject).
Use one as shot 1.

## Product fidelity, end to end

1. The supplier photo is cleaned of text, and the check confirms the product survived.
2. A vision model writes the product down once (shape, parts, colours); every still and motion prompt carries it.
3. With one photo, a product sheet (every side) is drawn, checked against the real photo, and used only if it passes.
4. Every still is checked against the real photo; a reject is edited (Qwen-Edit: the flawed still + the real photo + the fix), not redrawn.
5. Every clip of a real look is checked against the real photo too; a reject is retaken with the check's fix.

## Viral formats (docs/research/VIRAL-FORMATS.md)

Styles `object` (the product talks, with cartoon eyes and a mouth) and `asmr` (macro demos where the real sound is
the star). The drafter writes like people talk (contractions, uneven lines, about 2.6 words a second, no ad words),
gives every shot a contact detail and an imperfection, and sizes the ad by price (9-15 s impulse, 15-30 s demo).
Captions and the end card stay out of TikTok's UI (bottom 25%, top 15%); every ad is tagged AI-generated in its metadata.
