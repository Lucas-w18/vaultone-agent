---
name: ad-review
description: "Review a finished video frame by frame for AI tells (living-photo shots, morphing, pasted or floating product, wrong size, lip-sync, continuity) and for whether anybody would watch it, and decide: post it, film a shot again, or change the plan. Use on every finished film or ad before it is posted or shown as ready."
---

# Reviewing a finished video

One bad shot is enough for a viewer to scroll past it as AI. The lowest mark is the score: a fine picture does not make up for a dull story.

## 1. Look

1. `python scripts/contact_sheet.py VIDEO SHEET.jpg` draws 2.5 frames a second. Look with `view_image`: whole, then area "top", "middle", "bottom". Say what is there before you judge it.
2. Watch it once as a stranger without sound: is it clear in the first second what this is, and why to stay?
3. Read the `.json` beside the video, where there is one: `unresolved` (faults it went out with), `claims` (said, but not backed by the product's details), `lipsync` (under 3: the lips are off).
4. Second opinion: `python scripts/astra_review.py VIDEO NOTES.md --local` asks the model on this PC, for free. It finds broken pictures and is too kind to stories, so it can stop a video, never approve one.
   Without `--local` it asks the owner's paid model, about 20k tokens: once, for a finished video. Look at the frames it names yourself.

## 2. What gives it away

Movement
- **Living photo:** nothing really happens for 2 seconds. **Slideshow:** a slow zoom on a still.
- **Action that never happens:** the words say it, the frames show no change.
- **Morphing:** a hand, face, product or animal changes shape, melts, or grows a part. A second copy of somebody.

Product
- **Not the real one:** another colour or shape than its photo, or different between shots.
- **Wrong size:** measure it against a head or a hand in the same picture, in every shot.
- **Pasted on:** a sharp outline, light from another side, no shadow, floating.

People and animals
- **Not one whole body:** follow each hand back to a shoulder.
- **Lips off the words**, or moving when nobody speaks.
- **Skin** like plastic, or blotched.

Story
- **Continuity:** place, light, weather, clothes or the order of days jump without a reason. The same pose or take comes back.
- **The product could be taken out** and the story would still work.
- **An untrue claim:** it promises what the picture does not show or the details do not say.

Edit
- Words or things over a face, over the product, or cut off by the edge or the phone's own buttons.
- A thing that pops up has nothing to do with the line spoken at that moment. Garbled lettering. A frame in the frame.

In doubt about a cut, a demo, a set of several items, a cut-out, a repeated presenter or a small part: `references/closer-checks.md`.

## 3. Decide

- **Post:** nothing a viewer would see on a phone.
- **Film it again:** one shot, a bad take. Another seed, the same words.
- **Change the plan:** the same fault twice, or one the shot asks for itself. Simpler action, other camera.
- **Hold:** two tries more and it still fails. Tell the owner which shot and why.

Write it to NOTES.md: one line per shot with what you saw and the name of the fault, then the decision.
Keep your verdict: `python -c "from harness import reviews, instructions as i; reviews.record(i.vaultone_home(), 'VIDEO', 'eye', open('NOTES.md').read())"`
