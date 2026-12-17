---
name: ad-review
description: "Review a finished make_ad video frame by frame for AI tells (living-photo shots, morphing, pasted or floating product, wrong scale, broken before/after, lip-sync, continuity) and decide: post it, re-make it, or change the scenes. Use after every make_ad, before an ad is posted or shown as ready."
---

# Reviewing an ad for AI tells

Gate every ad on this review before it's posted. One bad shot is enough to make a viewer scroll past it as AI.

## 1. Look at it the way a viewer does

1. Make a contact sheet at 2.5 frames a second:
   `python scripts/contact_sheet.py media/<name>-ad.mp4 media/<name>-review.jpg`
2. Look at it with `view_image`. Read it in order, one row per 4 seconds, one shot at a time.
3. Read the ad's `media/<name>-ad.json`:
   - `qa`: each check, try and verdict;
   - `unresolved`: faults the harness knew about and shipped anyway;
   - `lipsync`: one entry per talking shot. A confidence under 3 means the lips are off the words.
4. If Codex is installed and logged in, get a second opinion from GPT-6.3 Astra, which reads every frame in order:
   `python scripts/astra_review.py media/<name>-ad.mp4 media/<name>-astra.md`
   It costs about 20k tokens of the owner's ChatGPT allowance, so use it on finished ads, not on every take. On
   the live paw balm ad it found every flaw the owner saw and scored it 2/10. Weigh what it reports like any
   reviewer's notes: look at those frames yourself.
5. Look at `media/ad-work/<name>/product.png` with `view_image`. Every scene is drawn from it, so anything in it
   besides the product (a supplier's cat, a second dog, boots, hands) turns up in every shot. A product shown
   alone in the shape it has when worn is fine.

## 2. Check every shot for these tells

Movement:
- **Living photo:** nothing really happens for more than about 2 seconds, only a slight sway.
- **Slideshow:** a shot is a slow zoom on a still. In the JSON, `qa` has `"held_still": true` for it: every
  take morphed. Two or more of these and the ad reads as photos. Re-make with simpler actions (a hand resting
  then lifting, a dog turning its head), not with the same scenes.
- **Action that never happens:** the line or `moves:` says something happens and the frames show no change
  (the scraper rests, the ice is still there).
- **Morphing:** across frames, a hand, face, product or animal changes shape, merges with something, grows
  extra fingers or legs, or melts.

Product:
- **Not the real product:** another colour or shape than the product photo, or it changes between shots.
- **Pasted on:** a sharp outline, studio lighting in a dull scene, no shadow or contact, or floating above the
  surface.
- **Wrong scale:** bigger or smaller than it would be in a hand.
- **Stuck to the person:** held against the chest in a talking shot, or a second copy appears.

People and animals:
- **Not one whole body:** two breeds in one animal, an extra limb, or an arm or hand that belongs to
  someone else.
- **Lips off the words:** the mouth moves out of time, or keeps moving when nobody speaks.

Story and continuity:
- For a feeding demo, compare the last and first frames across each cut. Check the muzzle
  against the same bowl rim and the food level in each compartment. Follow the camera
  to the end of the move and count the ridges against the reference.
  If the muzzle hides the back of the bowl, compare the exposed front arc on both
  sides of the cut. Pick out two pieces of food and check their spacing against the
  rim. Check the earlier wide view too. Scrub any composite at full size for seams.
- **The before already shows the after:** the problem shot already shows the product, or the line claims
  a result ("Done") that the picture doesn't show.
- **Continuity break:** the place, light, weather or clothes jump between shots without a reason.
- **Reference angles:** compare the face and clothing across cuts. Check which cheek is lit
  as well as where the lamp sits. Look for a second subject or a panel seam copied from a
  reference sheet. Compare side details with a supplied view at the same angle. Reject
  invented features and hold any detail the source cannot verify.

Frame:
- **Opening blink:** decode frame zero and the next 11 frames of the final export in order.
  A sampled sheet can skip the opening. If the trim lands on a blink, compare a short lead
  from the original take. Delay speech, speech captions and cuts by the same frame count.
  Check the MP4 disclosure and enable the platform AI label when posting. Review each caption change and
  re-score the exported talking section with its mixed audio.
- **Boxed or garbled:** white or black bands, a frame within the frame, or garbled text inside the scene.

### Comparing generated presenters across shots

For synthetic single-presenter stills, use a clear approved frame or cast portrait.
From the checkout in a separate environment with opencv-python-headless, run
`python -m harness.builtin_skills.ad-review.scripts.cast_review --models MODELS cast.png take1.png take2.png`.
Supply local OpenCV Zoo weights in MODELS, [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
(`face_detection_yunet_2023mar.onnx`, MIT) and [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface)
(`face_recognition_sface_2021dec.onnx`, Apache-2.0). Keep license notices with any copies.
CPU only. No downloads or saved face features.

Inspect the ranked images and every skip. Multiple detected faces or no face
prevent comparison. Exit 1 means no usable score or a weak top score (cosine
below 0.363), exit 2 signals an input or setup error. Even exit 0 requires
visual review. A different presenter can score well. Check hair, wardrobe,
light, pose and the product separately. Never approve a take on score alone.

### Checking a small feature

For one uncut vertical take, run `python scripts/detail.py VIDEO X Y WIDTH HEIGHT` in the
motion-meter environment with NumPy and OpenCV. Select a textured rectangle around a bow,
button or other feature in the first frame scaled to 360 by 640. Coordinates start at zero
in the upper left. Inspect the first weak frame and worst frame against the original.
The first frame is frame zero. A view change or motion blur can reduce similarity below
0.5 on a usable take. A high score can miss a shape change outside the selected rectangle.
This is a review aid. Always inspect contact, geometry, lighting and framing separately.

## 3. Decide

- **Post:** no tells, or one so small a viewer wouldn't see it at phone size.
- **Re-make:** a tell in one shot that a different take could fix (a morph, a bad take). Run make_ad again
  with the same lines and scenes. Takes vary, and the next one is often clean.
- **Change the scenes:** the same tell twice, or a tell the shot itself asks for (a scrape across glass, a
  transformation on camera, two animals in one shot, the product in a talking person's hand). Rewrite that
  shot following the ugc-ad-shots skill, then re-make.
- **Hold:** after two re-makes still fail, don't post. Note the product and the tell for the owner.

Write the verdict to `media/<name>-review.md`, one line per shot: the shot, what you saw, and the tell's
name from the list above. Then the decision. Show the owner the contact sheet with it.
