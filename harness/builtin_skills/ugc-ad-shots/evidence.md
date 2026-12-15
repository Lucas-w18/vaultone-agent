# Why the rules are what they are

Each lesson below came from a side-by-side test or a frame-by-frame review of a finished ad.
Generations vary a lot from run to run. One good or bad ad proves nothing, so judge a failure that recurs.

## What reads as real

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
