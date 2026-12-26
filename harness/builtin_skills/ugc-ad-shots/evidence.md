# Why the rules are what they are

Each lesson below came from a side-by-side test or a frame-by-frame review of a finished ad.
Generations vary a lot from run to run. One good or bad ad proves nothing, so judge a failure that recurs.

## What reads as real

- **Mitt sound (2026-12-17).** A synthesized cloth brush started as the
  mitt met the right tuft at frame 30 of the 61-frame push. With the
  mix labels hidden, one AI reviewer rated sound realism 6/10 with the
  brush and 5/10 without. Loudness differed by 0.03 LUFS. All six words
  were clear in both, though the reviewer knew the line. The left tuft
  remained. Keep the hold even when the contact sounds convincing.

- **Muted mitt opening (2026-12-17).** One reviewer familiar with the footage
  saw loose fur on green fabric in 3/3 shuffled close-ups and 0/3 presenter
  openings with the same headline. Each lasted one second. The close-ups
  shared a starting scene. The crop clipped the left clump but the right
  tuft stayed clear of text in all 72 frames. Show the problem up close.
  None of these takes established complete removal.

- **Headline placement (2026-12-17).** Across six raincoat and mitt openings
  from rounds 10 through 12, the upper headline touched a detected face box
  in 324 of 402 frames with visible text. A middle position hit 268. Lower
  cleared every face but covered the dog in all 87 visible frames of the
  round 12 raincoat hook. Moving just that headline to the shirt between
  chin and dog kept both clear. The same middle position crossed faces in
  the other five openings. Choose once per shot after checking the full hook.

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
  At the same seed, Pixal3D made the pair brown and the single crop grey. Increasing texture
  guidance from 1 to 3 left the single bear grey. Its painted mesh and base color texture
  both had less than 2% median saturation, even though the masked input was vivid red.
  Compare both exports with the photo using `scripts/mesh_color.py` before relighting.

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

Check the character description in every pass, including the low-denoise
finishing prompt. In three mug scenes for each of four invented adults,
the sample description stayed in both still prompts even after changing
the portrait. A blind reviewer matched only the three sample shots. With
the supplied description in both prompts, two independent revisions each
matched all 12. The same seeds and portraits were used throughout.
All nine missed shots scored above 0.363 against the intended portrait
with SFace. One presenter lost the beard in all three scenes while keeping
the navy shirt. Check the actual features even when the score looks safe.

In five paired raincoat stills, using one presenter photo with the room
intact kept both the hook rail and wall picture in 3/3 indoor views
versus 0/3 with the cutout. It also kept both outdoor shots indoors
and put the dog's coat on the woman in the piping detail. Opening to
closing face similarity was nearly identical (SFace cosine 0.7216 with
the cutout and 0.7223 with the room). Both dressed the wet dog before
the reveal. Check the original garment too. It already had a belly
strap, but the cutout version changed thin piping into a broad stripe.
Keep the cast cutout. Check the wearer and the intended location before
counting matching landmarks.

Adding an empty doorway only on the three interiors preserved both
landmarks in 3/3 versus 0/3 with the cast cutout alone. The presenter
disappeared on return and wet gravel replaced the wood floor in the
opener. Both versions dressed the wet dog before the reveal. The
reference and the prompt both included the coat. Check the floor,
subject size and cast at every cut. A correct reverse angle on the
reveal still left a different door and an added stripe in the detail.

Check which features are absent from the reference. A rose-covered bear had
no bead eyes or stitched nose. With six matched prompts and seeds, the plain
model invented a face in six shots and a product LoRA did so in four. Both
kept the black bow every time. The LoRA got the floral face in both cafe
views but made plain plush in both bedroom views. Inspect the training set
for other colors, duplicate subjects and packaging before adding more steps.

Describe what covers the product. Calling the same bear a seated sculpture
of small roses covering its face and paws and describing the printed bow
raised the original 800-step adapter's floral faces from 2/6 to 6/6.
With that description in three new settings the adapter kept the face in
6/6 vs 0/6 plain. Its ribbon lettering was still invented. Compare the
print at full resolution before animating. On the original wording, four
shorter training runs all missed the face at 100, 200 and 300 steps.
Eighteen crops of two front views still teach only those two views.

Compare a trained product against the actual reference workflow too.
In two three-shot sequences the reference and trained versions both
kept the floral face and black bow in all six stills. The plain model
given the same trigger invented facial features in all six. Only the
photo reference kept the full ribbon phrase legible in five views.
One paw obscured it in the sixth. Both direct LoRA generation and a
light LoRA pass over the reference stills lost the phrase in all six.
Check the wording on both sides of each cut. A close-up also changed
the size of the roses even when the lettering survived.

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

- **Time both voices and check the verb (2026-12-25).** With one seven-word and one
  eight-word opening in each of 12 categories, only 1 of 24 fit two seconds in both
  Kokoro voices at normal speed. One local rewrite per line brought that to 20.
  All 24 fit in af_heart. Four ran 5 to 91 ms over in am_michael, counting the full
  voice output before the gap between lines. Six rewrites went beyond the shot,
  including five that fit. Lifting a slice reveals a sunken center. It cannot show
  the slice sinking on cue. Closing a sleep bag cannot show a child settling.
  Check what actually changes on camera before recording. No listening scores.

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

## Repeated presenter takes (2026-12-17)

In a blinded review of eight ordered samples per window, both local
judges missed all three resets with an explicit JSON example. The
presenter repeated her approach, the clothed dog returned to its
starting pose and the wet dog jumped back to the mat across a
cutaway. One judge also held a continuous approach while describing
it as continuous. Compare the last and first positions by eye even
when both judges clear the return.

The raincoat presenter walked toward the phone and smiled twice in a row.
Cropping the two returns to 1.20x and 1.50x left the same reset at frame
183. Both reviews flagged it as major. On another raincoat edit the crop
cut off part of the dog. The captions were already on these exports and
moved with the crop.

In two matched portrait trials, requesting a tilt increased the maximum
eye-line angle from 10.5 to 29.3 degrees. Requesting a shrug still gave
a tilt and raised hands. Both variations passed lip sync on that line.
On the raincoat line "Every. Single. Walk." neither the usual direction
nor a shrug passed in three tries each. The original wide shot scored
0.68 on the export. She smiled with her mouth closed over the words.

Replacing only the first walk with a stationary close-up gave distinct
framing, but the hands rose at the end and jumped down on the wide cut.
The nod and tilt edits both scored 5/10. Watch the last half second of
each take and check the next line even if the first one syncs.

## Covering a repeated smile (2026-12-17)

In round 11, replacing the second approach with a wet dog shaking
over "Every. Single. Walk." raised realism from 5 to 6/10 on the same
audio. Subject motion rose from 3.09 to 5.10 px per sample at 12 fps.
The presenter still smiles at frame 182. At 183 the dog is back by the
mat, farther away than when it left view at 131. The front paw narrows
to a point around 199. At 230 the bare dog has settled by the glass
door. At 231 it wears the coat outside a solid white door. Hold both
edits. Check position across intervening shots and inspect the fastest
frames even when the last pose looks clean.

## Dropping a failed cutaway (2026-12-17)

In a four-shot voiceover, the second shot failed three motion checks.
The three passing clips had only 0.885 seconds left after their cuts.
They could not cover 5.80 seconds. Both edits kept the moving last take
and showed zero frozen seconds and zero padded frames. Both scored 5/10.
Check the available video before dropping a shot. Also watch the floor
under a seated subject. The dog slid toward the camera in the last shot
even though the motion check passed.

## Movement in cutaways (2026-12-13)

- Ask a cutaway for small real movements: a breath, a blink, a head turn, the phone handheld. On a bench of 4
  stills x 2 seeds, all 8 such takes read as phone footage. Scripted actions (a full-body shake, trotting up to
  the lens, a hand reaching in) broke in half of theirs.
- The slideshow look came from the clip check, not the video model. With the supplier photo and the selling
  point in the question, it failed all 8 good takes, and each failed shot shipped as a zoom on its still. Check
  clips for morphs only; the still has already been checked for the product and the selling point.

## The product reference (2026-12-14)

- **Trace the input after a failed cutout (2026-12-20).** In 27 archived jobs
  with cutout checks, the saved product image matched the current pixels of
  the primary file named in 79 of 114 scene workflows. All 35 differences
  came from eight jobs where every cutout failed. Seventeen scenes used the
  base photo and 18 used the first cutout. One rejected repair put boots on
  the dog's front paws. The input to all five scenes showed bare paws.
  Check the file named by the scene before blaming a repair for a new detail.

- **Check the silhouette and both members of a set (2026-12-20).** A thumb
  covering a balm stick left a 23-pixel notch in the side of the tube on
  a 1024-pixel cutout. A local comparison caught it after a contact-sheet
  review missed it. On a pair of rose bears, the smaller bear lost its
  black bow in the text cleanup, before the mask. The large bow survived.
  Check the raw photo at full size wherever a hand touches the product
  and inspect each bow even when both bears are present.

- **Check the source before calling a substitution (2026-12-20).** The dog toy advertised as a
  ball already had a cup-shaped body, clear lid and rope loop in the supplier photo. It showed
  both orange and blue versions and a running dog. All three survived the first cutout.
  The dog's pose repeated in all three stills, with 81, 76 and 73 matching SIFT points
  from the source dog. On a second job the checker flagged the dog and extra toy, then
  accepted a repair that kept both and added a blue glove. The gloved arm appeared in
  both demo stills. Check each repair against the original fault before using it as a reference.

- **Separate lighting from contact (2026-12-17).** With the same cutout
  and cup mask, matching the room tint reduced lower petal color error
  against the generated bear from 23.92 to 6.97 bedside and 22.24 to
  6.25 in a cafe. All 1,810 sampled white ribbon pixels stayed unchanged.
  Changing only the shadow reduced the cafe's 95th-percentile vertical
  gray step between the paws from 11 to 3 on a 0–255 scale. By the bed
  it darkened the wood under the right paw from 45.50 to 27.84 against
  45.50 in the original. The ears still lacked the window highlights.
  Hold both. Inspect the lit side as well as the center of the shadow.

- **Cutouts and contact (2026-12-17).** In two front views on a bedside
  table and a cafe counter, replacing the generated bear with the supplier
  pixels kept the bow folds but copied the same bright lighting into both
  rooms. The cafe cup stayed in front with a hand mask. A hard dark strip
  remained under the bear. Hold both composites. On a complete bear the
  95th-percentile outline error against a hand trace was 2.83 px for
  BiRefNet and 2.00 px for box-prompted SAM 2.1 Tiny. On another photo
  clipped on both sides it was 3.00 and 52.24 px. SAM included background
  and punched holes in the ribbon. Inspect clipped inputs separately.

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
- Round 11 gloves (reviewed 2026-12-17). The seated presenter reached the
  yellow tab from behind. A second forearm came from the lower right and
  was already touching the mesh in the first frame. A call to action over
  the bottom 520 of 1920 rows hid it in all 67 frames but also hid most of
  the mitt. Subject motion fell from 0.84 to 0.43 px per 12 fps sample.
  Hold both cuts. Check the source before adding text. For a retake, show
  the result alone or keep the single working arm visible to the shoulder.

## Cutting on contact (2026-12-18, mitt)

Two edits shared the first 27 frames and the same audio. The mitt
reached the right tuft just before “it's all gone.” In the single
take the left tuft remained in all 17 claim frames. Cutting to a
generated shot of the hand pulling back showed clean fabric at both
sites in all 17. The seam, cat and light matched, but the framing
jumped and the larger tuft vanished without contact. Separate blinded
visual reviews scored both demos 4/10. Hold both. Check the last
frame before a reveal for every contact the words promise. A clean
second shot cannot substantiate “one swipe.”

## Check the claimed result (2026-12-17, round 12 gloves)

"One swipe and it's all gone." The dense tuft on the left and the thin one
by the right seam of the green jumper stayed visible in all 61 frames
(160 through 220, zero-based at 24 fps). The cat moved. The mitt never
reached either tuft. Both were still there for all 17 frames of "it's all
gone" and at the cut. Hold the ad. Compare the same patch before and after
the claimed action, even when the rest of the shot moves.

## Check the hand side of the mitt (2026-12-17)

A loaded end reference can make a convincing final close-up even when
the stroke fails. In three paired takes per model, neither LTX-2.5 nor
Kandinsky 6 Lite showed both tuft positions clean in any of 51 claim
frames per model. In the third Lite take, hair appeared by the strap
on the hand side as the pad lifted. In the first LTX take, the right
tuft stayed behind while the mitt rose with hair on it. Check which
face touches the garment and where each tuft goes. Require a clear
view of both original positions during the claim. A close-up that
hides either position leaves the result unverified.

## Trace both tufts (2026-12-17, round 12 gloves)

Two new continuous takes from the same green jumper still showed why a
close-up of a loaded mitt is weak evidence. At frame 198 the raised mitt
already carried fur while the dense tuft was still on the jumper. By the
end the mitt blocked the patch. A flat push reached the wispy right tuft
around frame 190 and moved it toward the left one. Both were on the
jumper at frame 220. Across the original, lift and push, subject motion
was 0.85, 6.89 and 3.38 px per sample at 12 fps. Each showed a clear
result in 0 of 17 frames during "it's all gone" (187-203 at 24 fps).
Hold all three. Check each tuft from first contact to the final reveal.

## Hands on animals, and failed shots (2026-12-14, the live paw balm ad)
- Every still and take of "a hand swipes the balm stick across the dog's paw pad" failed: a fused hand on a
  three-legged dog, a stick melting into liquid, a disembodied hand. Three of four cutaways went out as photos
  (one the bare stick on white), and the ad read as a montage.
- Since then, a cutaway that fails every take is said by the presenter on camera (PRESENTER_ON_FAIL).
- The shop agent had been making ads with code two days old; make_ad now reloads the video code.

In the remake reviewed on 2026-12-18, the same script and scene directions
scored 4/10 for realism against the original 2/10. Held stills fell from
309 of 442 frames to zero. The closing hand fused to a leg disappeared,
but the opening stick floated beside a rigid paw. During "Twist up, swipe
on all four paws before you head out" (frames 258–322 at 24 fps), the
original showed a tube on white and the remake showed an empty-handed
presenter. Neither showed contact in any of the 65 frames. The cast,
scene stills and audio changed too. Hold both. Recheck the action after
any presenter substitution, even when the new take passes lip sync.

## Rose bear opening trims (2026-12-19)

Check how much of a take every possible trim must include. Across ten
moving openings, 692 of 733 frames were unavoidable at the original
cut lengths. Seven had only four to seven spare frames, two had one,
and the picnic edit needed the rest of its take later.

Both visual selection and local tracking kept frame zero in all ten.
After removing translation, scale and rotation, all 41 later windows
lost petal correlation with the still and increased muzzle landmark
drift. A turn can lower both measures of fidelity even on a rigid toy.
Inspect the angle before calling a morph. In the bedroom arc the far
ear disappears into profile. In the overhead move the muzzle projects
over the bow. Neither change can be cut out by sliding the window.
When the unwanted turn lies inside every window, try another take.

## Rose bear camera moves (2026-12-18)

Of 38 scored 15-second edits, 30 scored at least seven for phone
realism. All 30 used the same bow detail, as did two weaker edits.
The same ear and bow takes appeared together in 24 of the 30. Look
at where the close-up starts and ends before ruling out detail shots.

The other six came from one batch. Four used three five-second shots
with a macro move in the middle. The other two returned to parts of
the same picnic takes. Cutting away and resuming later still brought
back the same rising camera and flattening head. Three edits shared
one ending and scored five each. The still brief called for a perfume
campaign on a dark plinth. The animation asked for a sweeping light
and a sideways slide. The bear appeared to turn on its own. Two of
these edits used identical takes with and without narration. Count
shared footage before treating multiple scores as independent trials.

Check which tool made the shot. These were spot edits from prepared
takes. The editorial caption style in a spot changes lettering. The
lighting was already in the still. For a separate make_ad job look at
the studio and editorial looks, which deliberately request commercial
lighting, and at the camera prefix. Without a prefix the third shot
defaults to macro when another shot follows. None of these make_ad
settings was the source of the spot camera directions.

Two matched edits kept the stills, seeds, captions, timing and audio.
The revised directions asked for a small wrist movement at one distance
instead of a macro tilt toward the bow. They also asked for a short
sidestep and a level pullback in the wides. Together these changes kept
space above the head in 15 of 15 middle samples at three per second
in both scenes, up from three in the studio and five in the cafe.
The studio score rose from five to six, but the bear rotated into
profile and the light pulsed. The cafe score fell from 6.5 to six.
Steam drifted across the bear instead of rising from the cup. Hold
both. Check the side edges, bow and light through the whole move.
Test a clearer detail between unchanged wide shots before adopting it.

## Rose bear, 2026-12-15

In a matched tabletop test the push lost the ribbon and the wider arc toppled the bear.
The grinder stayed in frame on the wider arc but its metal head changed. Watch where the
shadow joins the object and whether small features stay attached, even if the frame edges
are clear. For a short reveal, cut from the whole object to details of the same reference.

After the empty-hand edit, the selfie arm remained and two hands appeared in the lap. Asking for
a tighter portrait in that edit left a floating bear. Cropping the edited still around the detected
face before animation removed the extra arm in both matched seeds. Neither attempt prevented a hand
entering late. Check the whole clip and the actual first frame after trimming, which can land on a blink.

Check both sides of a ribbon and the gap between the feet after adding mask points.
On a clipped bear, four ribbon and four background points removed most stray background
(30,527 excess pixels down to 81), but gaps ran along the ribbon to the bottom edge.
SAM 2.1 Tiny overlap rose from 87.98% to 96.97% while p95 edge error rose from 52 to
84 pixels. BiRefNet reached 99.11% with 3 pixels p95 and no holes. The same points
cut holes in the complete bear's ear. Review both crops before accepting a mask.

The presenter had two hands in his lap plus a selfie arm. SyncNet passed the faulty take at 8.20.
Review the actual final talking frame for anatomy. A close head-and-shoulders edit of a different hook
hid the duplicate hands in all four opening samples at 2.5 fps. Cutting to the bears on a table at
1.5 seconds removed the hovering bear. The same hook measured 9.46 wide and 9.31 recut, both at zero offset.
The source shots still change the scale of the bears and the presenter's clothes. Check those across cuts.

## Talking shots, Kandinsky 6 Lite against LTX-2.5 (2026-12-18)

One male presenter still, one 16-word line, three seeds each. LTX on the given voice scored
SyncNet 9.60, 8.91 and 10.22. Lite scored 5.00, 7.10 and 6.49 with its own speech, and 6.46,
6.42 and 6.56 lip-syncing the same given voice. Lite took about 223 s a take against 105.
It spoke every word, but as a different speaker each seed, so an ad cut from several takes
would change voice. One seed moved the camera despite a steady-shot prompt, and some takes
looked away or ended looking down. Its faces were calmer than LTX, which grimaced on some
words. Keep LTX for talking shots. All nine takes passed the sync gate, so it does not catch
grimaces, wandering eyes or a moving camera. Check those by eye.

Blinded follow-up (2026-12-19). Astra saw 20 frames per clip at 4 fps,
without audio. Scores in seed order, out of 10, for the same presenter and line.

| Model and speech | Take 1 | Take 2 | Take 3 | Mean |
| --- | ---: | ---: | ---: | ---: |
| LTX, supplied | 7 | 8 | 8 | 7.67 |
| Lite, supplied | 7 | 8 | 8.5 | 7.83 |
| Lite, generated | 8 | 8.5 | 8 | 8.17 |

The supplied-voice advantage was 1/6 point, entirely from take 3.
It missed the one-point threshold for a second presenter. Keep LTX.
The native speech score measures pictures only and cannot establish voice continuity.

Check headroom even on a high score. Both first Lite takes pulled back
and pushed in. The generated-speech take scored 8 yet cropped the hair.
At 360x640, headroom varied by 156 pixels there and 84 with supplied
speech, versus 7-13 in the other seven clips. On this dark-haired
presenter against a pale wall, measure down to the first row with at
least 12 gray values below 75 in the center third. Changing the cutoff
to 55 or 95 kept the same two outliers. This checks framing only.

## Rose bear speech cues (2026-12-19)

Check the frame at the spoken noun. A moving, sharp close-up of the face
scored 7.5 for realism but hid the paws at 4.83 seconds. Another cut
showed the bow at 7.73 seconds while the voice named the ears. Inspect
both outlines when the line gives a count. In five matched edits per
method, per-take local tags and Codex shot selection both averaged
6.8 versus 4.9 originally. Only one local and three Codex-selected
edits improved to 7+ with all details on cue and no visual hold.

## Muse must be allowed to think

With thinking off Muse reasons inside its answer until the tokens run out. The live clip check came back unreadable
29 times in 29 and unreadable counts as a pass. With low reasoning all 29 were readable in 19 s instead of 44.
For scripts, examples from other occasions worked better than rule lists, and one long list of drafts fell into a
single sentence shape. The lines became specific to the occasion, but some still invented facts. Read every line
for claims before spending a voice or a render on it.

## When view counts teach nothing

A run of posts with 0 views is about reach, not about the hook. Check that a post opens while logged out before
changing any script. With a handful of views each, the "best" post is luck, so don't copy it. If only ads that
scored 7 to 8 are ever posted, their scores are too alike to test against views: a simulation needed 80 to 160
posts even when each point doubled the views. Two clearly different hooks on the same product need 21 to 47 posts
each to show a doubling. Compare them at the same age, for example 48 hours after posting.

## Writing to the picture

Listen to the middle lines without the hooks. Could you tell which gift
occasion each one belongs to? In five rose bear edits, reserving separate
views for the red curls and black bow before writing put both details on
cue and the whole bear at the finish in 5/5, up from 2/5 together. But
four scripts repeated “makes him look so ready” and three shared both
sentences. Speech fell from 6.9 to 6.4/10. None reached 8 for both speech
and realism. In the same comparison a long-distance version suggested
writing down the first thing the pair would do together. It scored 8.5
for speech and 8 for realism. Check the spoken idea as well as the object
in frame before spending another render on the same lines.

## What a two-second question promises (2026-12-25)

Check the final verb against the last action the shot specifies. A hand clips
a strap to a handle and tugs it. “See that strap stay put?” asks viewers to
see a successful result the shot never specifies. Both reviewers caught it,
even though the writer had correctly described the tug before writing.
On 24 new briefs, naming the action and endpoint and budgeting words from
the slower voice raised supported two-second fits from 3 to 23 in both voices.
All 24 rewrites were questions. The strap claim ruled out adoption before
listening, so delivery and curiosity remain unscored.
