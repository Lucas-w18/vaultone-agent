---
name: ad-review
description: "Review a finished make_ad video frame by frame for AI tells (living-photo shots, morphing, pasted or floating product, wrong scale, broken before/after, lip-sync, continuity) and decide: post it, re-make it, or change the scenes. Use after every make_ad, before an ad is posted or shown as ready."
---

# Reviewing an ad for AI tells

Gate every ad on this review before it's posted. One bad shot is enough to make a viewer scroll past it as AI.

## 1. Look at it the way a viewer does

1. Make a contact sheet at 2.5 frames a second:
   `python scripts/contact_sheet.py media/<name>-ad.mp4 media/<name>-review.jpg`
2. Look at it with `view_image`: whole, then area "top", "middle" and "bottom", which are shown enlarged. Read it in order, one row per 4 seconds, one shot at a time.
3. Read the ad's `media/<name>-ad.json`:
   - `qa`: each check, try and verdict;
   - `unresolved`: faults the harness knew about and shipped anyway;
   - `claims`: spoken claims the product details contradict or never mention (real flowers, leather, waterproof). Fix the line or confirm it before posting;
   - `lipsync`: one entry per talking shot. A confidence under 3 means the lips are off the words.
4. If Codex is installed and logged in, get a second opinion from GPT-6.3 Astra, which reads every frame in order:
   `python scripts/astra_review.py media/<name>-ad.mp4 media/<name>-astra.md`
   It costs about 20k tokens of the owner's ChatGPT allowance, so use it on finished ads, not on every take. On
   the live paw balm ad it found every flaw the owner saw and scored it 2/10. Weigh what it reports like any
   reviewer's notes: look at those frames yourself.
   Each Astra review is also kept, with its frames, in the home's `reviews/<ad>.jsonl`. That's the training
   set for a local judge. Keep your own verdict there too:
   `python -c "from harness import reviews, instructions as i; reviews.record(i.vaultone_home(), 'media/<name>-ad.mp4', 'eye', open('media/<name>-review.md').read())"`
   (kind `ab` for an A/B result, with `vs=` and `winner=`).
   To recover evidence for judge development, use a copy of the raw report
   and its matching sample directory. From the checkout run
   `python -m scripts.review_evidence REPORT.md FRAMES_DIR`. Save stdout
   separately from the archive and verified labels. Check flagged lines by
   hand. Spans refer to one-based sample numbers, inclusive. A quotation may
   compare a defect to an earlier frame. Keep the range in the frame column.
   Verify each candidate against the pictures before using it as a label.
5. Compare the original supplier photo with `clean1.png`, `product.png` and each `sceneN.png` in
   `media/ad-work/<name>/` where available. Use `view_image`. Mark the first image where the shape,
   count or a visible part changes. Check the requested count against the brief. A supplier may show
   several colours of one item. A garment shown alone in its worn shape is fine.
   After a cutout repair, check that the extra subject is gone and trace any new hand to its owner.
   If the same pet pose or stray limb repeats across rooms, inspect the reference before requesting
   another take. Flag any mismatch between the listing and the photo separately.

### Which product did the scene model see?

If a cutout failed, `product.png` can show the rejected repair. Run
`python scripts/scene_refs.py JOB_DIR COMFY_INPUT_DIR` with the original
ad-work job folder and the local ComfyUI input folder. For each saved
scene, inspect the first file listed (the primary product) and any
additional product views. Compare the requested variant, quantity,
fasteners and other small parts. Count a matching set together only
when the brief calls for the whole set.

At full size, follow the outline across any spot a finger covered in
the source. A cutout can remove the finger and take part of the product
with it. On sets, check each item's trim against the original before
trusting the text cleanup. Hold a missing part even if the count is right.

Exit 1 means the primary file differs from `product.png`. Exit 2 means
some comparisons were unavailable, for example after a separate finishing
pass or when the PNG lacks workflow data. Trace those by hand. Exit 0
means the primary files match. The workflow records names, so a file
replaced since the draw cannot prove what the model saw. Check the
pictures even on a match.

## 2. Check every shot for these tells

Movement:
- **Living photo:** nothing really happens for more than about 2 seconds, only a slight sway.
- **Slideshow:** a shot is a slow zoom on a still. In the JSON, `qa` has `"held_still": true` for it: every
  take morphed. Two or more of these and the ad reads as photos. Re-make with simpler actions (a hand resting
  then lifting, a dog turning its head), not with the same scenes.
- **Action that never happens:** the line or `moves:` says something happens and the frames show no change
  (the scraper rests, the ice is still there).
- **Presenter replaces the demo:** for each `presenter_instead` in `qa`, find
  the instruction in the final captions. Check the whole line for the tool,
  the target and the action. Record how many frames show contact. If the
  speaker only points, hold the demo even if sync passes and no stills remain.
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
  someone else. In a wide shot, trace each hand on the product back to
  a shoulder. Check the first frame after the cut and both edges throughout
  the take. A wrist entering a close-up can make sense on its own. In a wide
  shot with one seated presenter, check whether that same wrist could reach
  from their seat. If a caption hides the arm, check how much of the product
  a viewer can still recognize before accepting the edit.
- **Lips off the words:** the mouth moves out of time, or keeps moving when nobody speaks.

Story and continuity:
- **Repeated product move:** put the start and end of every product
  shot side by side. Trace a table corner and the bow against the
  background. A bear that turns while the table stays put can look
  motorized. Check whether the cut brings back the same starting
  pose after a close-up, even if the edit never repeats a frame.
  On a detail shot, follow one petal and a fold of ribbon. Mark the
  first point where the texture smears or the print changes. Inspect
  the next wide shot for a jump in size or a new support.
- **Repeated presenter take:** mark every return to the speaker, including lines
  that replaced failed cutaways. Compare the start, middle and end of adjacent
  takes. Follow the shoulders against a fixed landmark and watch when the
  smile starts. A tighter crop can hide the feet and still repeat the walk.
  Check the actual pictures even if a local judge clears the return.
  Treat coordinates, a missing verdict or a decision that contradicts
  its explanation as a request for manual review.
  If the speaker resets, try a stationary close-up for one line. Keep the
  other take fixed. Check the cut at speed and score both lines again on the
  export. Hold an edit with a repeated gesture or a mouth off the words.
- When covering a failed line with a moving cutaway, check the last
  frame of the subject's previous appearance against its new position.
  A matching background can hide a reset. Follow moving paws or hands
  through the fastest action. Compare the last frame before the reveal
  with the first after it, including the doorway from both sides.
- For a feeding demo, compare the last and first frames across each cut. Check the muzzle
  against the same bowl rim and the food level in each compartment. Follow the camera
  to the end of the move and count the ridges against the reference.
  If the muzzle hides the back of the bowl, compare the exposed front arc on both
  sides of the cut. Pick out two pieces of food and check their spacing against the
  rim. Check the earlier wide view too. Scrub any composite at full size for seams.
- **The before already shows the after:** the problem shot already shows the product.
- **Check the promised result.** Quote the spoken or captioned claim. Find the
  affected patch by a seam or fold and count what's there before the action.
  Follow the tool across that patch. Check it again when the claim appears
  and in the last clear frame before the cut. If "all gone" leaves even one
  tuft visible, flag a contradiction and record the frame range. If the hand
  or a cut hides the result, mark it unverified. Hold either case until the
  demo shows the result or the claim is removed from speech and captions.
  For “one swipe”, score the visible result and the continuous action
  separately. Pause just before the cut and point to each patch the tool
  actually reached. In a mitt demo the next shot showed clean fabric for
  all 17 claim frames, yet the mitt never reached the larger tuft.
  A generated clean patch cannot verify product performance.
- **Trace what the tool collects.** Watch the leading edge and the source
  together. If fur appears on a raised mitt while the same clump remains
  on the fabric, flag an unexplained duplicate. If one tuft moves and a
  second stays put, record partial contact and hold any "all gone" claim.
- **Check contact sound.** Mark the first frame where the tool touches
  the target. Skip the effect if contact is hidden. Compare the same
  shot with and without a cleared sound at matched loudness. Shuffle
  the labels, write down the words and rate realism before revealing
  the mixes. Check the onset against the marked frame on the export.
  Judge the visible result separately.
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
- **Problem unclear on mute:** shuffle one-second openings with the same headline.
  Mute them and name what you can see before checking the shot labels. For pet hair,
  point to a loose tuft and the fabric beneath it. A line about a cat is no proof.
  Check the crop and text throughout. Score removal separately on the same patch.
- **Headline hides the subject:** scrub from the first visible letter through the last frame of the hook.
  Check the outline too. Follow the face, pet, product and the hands demonstrating it. Pick one position
  that stays clear throughout. If the lower line crosses a pet, try the space between chin and pet.
  If no space lasts, shorten the headline or reframe the shot and check again.
- **Boxed or garbled:** white or black bands, a frame within the frame, or garbled text inside the scene.

### Checking a shared location before animation

Compare the product and presenter against the original references at
every cut. Pick two fixed landmarks such as a hook rail and wall picture.
For a reverse angle, check the door panel and window shape from both
sides. Mark where a subject or product should be absent. Reject a shot
that copies the room when the action should have moved outside, or puts
the product on the wrong subject.

For a candid ad with one product photo and a presenter, run from the checkout
`python scripts/continuity.py AD.json PRODUCT.png CAST.png LOCATION.png OUT --description "short product description" --seed 42`.
Use the prepared product, cast cutout and the same presenter before
background removal (the job's `-who.png` in ComfyUI inputs). This requires
an enabled Ideogram model and running local ComfyUI. Use a new private
output directory. The top row of `comparison.png` uses the cutout except
on macro and POV shots. The bottom uses the intact portrait everywhere.
Both use the same product, prompts and shot seeds. These are first draws.
Review the actual empty-hand edit and moving clips separately.

To test an empty room separately, supply its photo as LOCATION.png and
append `--interiors 1 2 5` with the indoor shot numbers starting at one.
The bottom row keeps the usual cast rules and adds the room only to
those shots. Other frames are copies of the controls. Check the door
window, panels and reversed handle position against the outside view.
Look for the presenter replacing the intended subject, especially when
the shot calls for the animal alone.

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

### Checking a product cutout

Trace the visible product on the source photo before looking at the model
masks. Use filled white on black, 8-bit grayscale PNGs at the original
crop size. In the motion-meter environment run
`python scripts/mask_edges.py trace.png mask-a.png mask-b.png`.
The tool thresholds at 128 and pools nearest outer-edge distances in both
directions, in source pixels. It counts enclosed holes separately. IoU
measures overlap including those holes. Check the worst area by eye,
especially clipped edges, printed details and gaps between the feet.
Small differences can come from the trace itself.

Compare each composite with the generated still at full size. Look for
the old outline behind the new one, changes to objects crossing in front,
and any gap or hard line in the contact shadow. Check whether the window
lights the product from the same side as the room. Hold a pasted-looking
shot even when the mask follows the outline closely.

To separate lighting from contact, keep the photo, placement, mask and
anything in front fixed. Match the product light first. Then change only
the shadow beneath it. Compare the printed detail and lowest edge with
the photo at full size. Check the surface between the feet and under each
foot separately. A softer shadow can hide a seam and still make the lit
side too dark. Check for window highlights on the product itself.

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
