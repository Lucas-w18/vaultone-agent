---
name: ad-edit
description: "Direct and cut a short product demo. Use for shot lists, choosing takes, timing reveals to narration, or deciding whether a recut can support a claim."
---

# Cut a demo the viewer can check

Use `ugc-ad-shots` for scene writing. Keep the following notes beside the
timeline, outside generation prompts. For each line, fill in one row.

| Words or caption | What the viewer must see | Landmark to follow | First and last usable frames | Keep, recut or hold and why |
| --- | --- | --- | --- | --- |
| “It's all gone” | Both tufts gone from the same patch | Right seam of green jumper | Demo 160–220, claim 187–203 | Hold. Left tuft remains. |

Use zero-based export frames and record the frame rate. When you only have a
plan, leave frame numbers pending. The examples below come from earlier ad
reviews. Load `load_skill("ugc-ad-shots", file="evidence.md")` for comparisons.

## Direct the viewer's attention

- [ ] Mute the opening. Name the problem and point to visible evidence
  outside the headline. If only the narrator explains it, try starting on the affected surface.
  Check text and crop throughout the hook. One reviewer spotted
  fur in three of three one-second detail openings and none of three presenter
  openings. The detail cropped one tuft, so use a wider view for the demo.
- [ ] Work backward from the result. Choose a camera angle that shows the
  target before contact and again once the hand clears. Give the viewer a
  fixed reference. For a feeder, use two pieces of food against the front
  rim when the dog's nose hides the back. In one cut the visible area went
  from almost full to almost empty as the nose entered. Match the portion
  in both views before spending another take on the dog's movement.

## Choose the cut

- [ ] Mark the start of each line that names a feature. Compare the first
  readable view with that cue at playback speed. In a 24 fps rose bear edit,
  equal cuts showed ears nine frames early, the bow six late and the whole
  bear 33 late. Cutting at frames 81, 138 and 183 matched all three cues.
  Leave the full silhouette visible under the call to action.
- [ ] If two adjacent shots serve the same purpose, try holding one moving
  take across the join. Compare the background and product size either side
  of the old cut, then watch the far edge through the new ending. A single
  130-frame arc removed a lamp jump at frame 295 in the bear quiz. A longer
  feeder pan grew extra ridges. Reject that pan even though the join improved.

## Decide what the footage supports

- [ ] Watch once at phone size with sound, then scrub the entire claim with
  sound off. Count what remains on the original patch. A hidden patch leaves
  the result unverified. A visible remainder contradicts complete removal.
  A cut between two states cannot establish a continuous “one swipe” action.
- [ ] Record the claim interval, observation and smallest useful fix. In the
  mitt example above, none of three takes showed a clean patch in any of the
  17 claim frames at 24 fps. The push moved one tuft and the brush sound
  landed on contact. Hold the claim. Get footage showing the transfer or
  remove the promise from speech, captions and any edit that implies it.
- [ ] Run `ad-review` on the new export. Record improvements separately from
  remaining faults. A clearer opening or better timing cannot clear a failed
  demo. Leave publication to the owner's decision.
