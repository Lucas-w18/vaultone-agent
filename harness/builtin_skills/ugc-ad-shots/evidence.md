# Why the rules are what they are

Each lesson below came from a side-by-side test or a frame-by-frame review of a finished ad.
Generations vary a lot from run to run. One good or bad ad proves nothing, so judge a failure that recurs.

## What reads as real

- **Low-rate cutaways (2026-12-16).** With every other frame hidden in three
  24 fps shots, bidirectional DIS interpolation beat simple repeats on all 72
  missing frames by mean absolute pixel error. The bow stayed attached and
  the muzzle stayed inside the bowl. The fast feeder close-up softened the
  small bumps. Check the inserted frames at full size and prefer native takes.
  The 12 fps motion meter can miss every inserted frame in a 24 fps export.

- **Check the visible part of a container (2026-12-16).** A dog's nose hid the
  back of a feeder bowl at entry. In the exposed front arc, pixels with red
  more than 12 levels above blue dropped from 97.7% to 10.1% across the cut.
  Tracking the partly filled bowl into both preceding views gave 10.2% then
  10.1%, with the same two pieces near the front. This color check works for
  brown food on this purple mat. The enlarged detail was soft. Capture a close
  view of the same portion and check sharpness as well as the amount.

- **Feeder continuity (2026-12-15).** Cutting from the dog at the ridges back to the
  bowl repeated the action. A wide bowl shot followed by a close view at the same rim
  kept the nose moving toward the trail. The bowl still lost food as the dog entered.
  In a separate comparison, continuing the same take for all 157 frames instead of
  cutting back to the bowl after 78 reduced mean absolute grayscale difference across
  frames 280 and 281 from 61.77 to 10.66 (270 by 480, rows 165 through 429).
  Subject motion averaged 6.41 pixels, yet the pan revealed extra ridges and the
  mat grew longer. Check its far edge even when the cut looks smooth.

- Keep a product close continuous when two wide shots would reset the camera. In the rose bear
  quiz, splitting the final 130 frames into two 65-frame moves made the lamp jump and the
  bear shrink at frame 295. The mean absolute pixel difference in the upper 65 rows at
  270 pixels wide was 51.87 across that cut and 2.12 over the same frames in one arc.
  Subject motion stayed visible at 2.04 pixels in the continuous close. Check the earlier
  transition too. This comparison measures one cut, not the realism of the whole ad.

- For a feature countdown, time the cut to the line that names the feature. With the same five
  rose bear takes, music, narration and captions, equal cuts placed ears 9 frames early, bow 6
  late and the whole bear 33 late. Line cues matched all three rounded speech starts at 24 fps.
  This measures alignment to the script. It says nothing about conversion. Check the closing
  silhouette too. A final ear detail hid the bear through the CTA, so the next cut ended wide.
- An image-to-3D orbit can reveal defects that are invisible from the front. One bear grew a
  dark loop on its back and lost the red petal color. Verify against photos before using unseen
  views as references for more shots.

- **Inspect the first displayed frame (2026-12-15).** The standard trim opened mid-blink on
  both the rose bear and paw balm presenters. Restoring four original frames at 24 fps with
  matching voice and caption delay gave two open-eyed starts. Both still blinked when the
  hook appeared. Final intro SyncNet confidence went from 9.993 to 8.683 and 9.957 to 10.105.
  Check the first half-second frame by frame before choosing a trim.

- **Review the whole product through the move.** The seated couple in the rose bear ending looked
  staged to the owner. A single tabletop take kept the bear grounded. From the same still and seed,
  the stronger push clipped the bear in 69 of 121 frames versus zero for the wider arc. A third
  take kept the silhouette in frame but invented hands. Inspect the edges and contact shadow as well
  as the motion score. Use the opt-in recut tool for a voiceover when the people distract.

- **The talking-to-camera shots are the most convincing part.** A handheld selfie of one person, in one
  place, saying the line in sync (LTX-2.5 speaking the voice track, SyncNet confidence 7-10) is the closest
  ads got to real. The two the owner called "really close" were exactly that.
- **A still image brought to life for 3-4 seconds is the strongest AI tell.** If nothing really happens, the
  shot reads as a living photo: the dog never shakes, the hand rests on the scraper and no ice comes off.
  Rules that suppress motion to avoid morphing produce exactly this.
- **Plain captions, not rule lists, make real-looking stills.** A long list of rules gave glossy stock
  photos. A plain caption of a real phone photo gave real snapshots.

## What the models ruin

- **Transformations:** ice clearing, fur lifting off, liquid pouring. The video model turns them into goo.
  Show the before in one shot and the after in the next; the cut sells the change.
- **A product sliding across a surface:** it floats, slides off, or sprays things.
- **A product held in a talking shot:** it drifts, doubles, or sticks to the chest. Hands stay low and empty
  while the person talks.
- **Two people or animals in one shot:** they merge. Mixed animals (a labrador's front on another dog's back)
  also come from supplier photos that are themselves AI composites.
- **Text, prices and signs in a scene:** they come out garbled.

## Continuity mistakes a viewer catches at once

In nine generated scraper and glove ads, SFace ranked the original fourth
scene first for all eight visible presenters against the first scene.
Whole-frame color matching found six. The ninth fourth scene showed only
a hand. The best remaining face scored 0.255 and belonged to another ad.
A genuine pairing in a dim car scored just 0.299. Use a weak score to
request a closer look and check the skipped frames before recasting.

In a rose bear still comparison, replacing one cast photo with front and three-quarter
portraits on one sheet gave no clear face improvement. Both kept the grey hoodie and a
single frame in all four matched scenes. The bedside lamp stayed on the requested side
in four singles and three pairs. In several frames the brighter cheek was opposite the
lamp. Check the light on the subject separately from the position of the fixture.

- The "before" shot already shows the product (the wet dog already wearing the coat).
- The line says "Done" while the picture still shows ice.
- The product changes colour between shots (grey coat in one shot, navy in the next).
- The close-up hand belongs to someone else (a man's hairy arm on a woman's ad).
- The place jumps (a different car park in shot 3).

## Pace (A-roll, on since 2026-12-13)

- In real creator ads the presenter carries the ad on camera, cut with jump cuts, and the product cutaways
  last 1-2 seconds. A 4-second cutaway leaves time for every flaw to show.
- A/B 2026-12-13 (gloves, raincoat, A-roll on): the raincoat ad read livelier, with the presenter on camera through
  most lines. But whatever the talking still holds repeats in every presenter cut: her crumpled coat read as a black
  dog four times. The presenter's A-roll is now drawn with empty hands.
- Long presenter takes miss the lips: a 5 s line failed SyncNet three times (conf under 1), while 2.5-2.9 s takes
  synced at 8-9. Each presenter take now covers only the words they're seen saying.
- A/B 3 (2026-12-13): with short takes and empty hands, 4 of 5 presenter takes synced first try, and both ads
  cut between a talking face and 1.4-1.8 s of product. The new tell: the presenter said "Look at the reflective
  piping" with no coat in shot. A line that points at the product (look, see, this, these, here) stays on the
  cutaway.
- Not fixed by pace: the dog changed breed between shots, a held glove grew a "3" tag, and the end card's cat
  looked wrong. Those are continuity problems in the stills.

## Movement in cutaways (2026-12-13)

- Ask a cutaway for small real movements: a breath, a blink, a head turn, the phone handheld. On a bench of 4
  stills x 2 seeds, all 8 such takes read as phone footage. Scripted actions (a full-body shake, trotting up to
  the lens, a hand reaching in) broke in half of theirs.
- The slideshow look came from the clip check, not the video model. With the supplier photo and the selling
  point in the question, it failed all 8 good takes, and each failed shot shipped as a zoom on its still. Check
  clips for morphs only; the still has already been checked for the product and the selling point.

## The product reference (2026-12-14)

- Every scene is drawn from the product cut-out, so its flaws repeat in every shot. The gloves supplier photo had
  a cat beside the mitt, and all 5 gloves ads had sticker cats. The raincoat's supplier dog was two dogs in one,
  and every still copied it until the coat was shown alone.

## Product stays one object (2026-12-14, A/B 9-11)
- A held product in a talking take morphs and only lip-sync is scored there (A/B 9: flat mitt became a
  five-fingered glove as she raised it). Talking shots are made off an empty-handed still (EMPTY_TALK);
  the product shows in cutaways, where `qa.one_object` asks if it stays the same object (13/14 vs eye).
- When every cut-out fails, a try with nothing extra beats the supplier's pixels with a cat in them.
- A garment shown alone left no animal to copy (A/B 10: retriever, labrador and mixed dog in one ad).
  Putting it back on one animal of the kind the ad names (DRESS) gave one yellow labrador throughout (A/B 11).
- Still open: a hand reaching in from off-frame next to the seated presenter (gloves end shot).

## Hands on animals, and failed shots (2026-12-14, the live paw balm ad)
- Every still and take of "a hand swipes the balm stick across the dog's paw pad" failed: a fused hand on a
  three-legged dog, a stick melting into liquid, a disembodied hand. Three of four cutaways went out as photos
  (one the bare stick on white), and the ad read as a montage.
- Since then, a cutaway that fails every take is said by the presenter on camera (PRESENTER_ON_FAIL).
- The shop agent had been making ads with code two days old; make_ad now reloads the video code.

## Rose bear, 2026-12-15

In a matched tabletop test the push lost the ribbon and the wider arc toppled the bear.
The grinder stayed in frame on the wider arc but its metal head changed. Watch where the
shadow joins the object and whether small features stay attached, even if the frame edges
are clear. For a short reveal, cut from the whole object to details of the same reference.

After the empty-hand edit, the selfie arm remained and two hands appeared in the lap. Asking for
a tighter portrait in that edit left a floating bear. Cropping the edited still around the detected
face before animation removed the extra arm in both matched seeds. Neither attempt prevented a hand
entering late. Check the whole clip and the actual first frame after trimming, which can land on a blink.

The presenter had two hands in his lap plus a selfie arm. SyncNet passed the faulty take at 8.20.
Review the actual final talking frame for anatomy. A close head-and-shoulders edit of a different hook
hid the duplicate hands in all four opening samples at 2.5 fps. Cutting to the bears on a table at
1.5 seconds removed the hovering bear. The same hook measured 9.46 wide and 9.31 recut, both at zero offset.
The source shots still change the scale of the bears and the presenter's clothes. Check those across cuts.
