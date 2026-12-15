# AI video ad methods: what pros do, what the harness does (Dec 2026)

Sources were mostly vendor guides and blogs; treat the claims as practice, not benchmarks.

## Photoreal actors and UGC
- [x] Describe a shot, not "photorealistic": camera, person, setting, action, expression, light, imperfection
  (getimg.ai, Luma). Harness: `SCENE_RULES`, `CAMERA_SPEC`, `LOOKS[*]["still"]`.
- [x] Name real skin (pores, redness, unevenness) to beat the airbrushed default. Harness: ugc `still`; `PRESENTER`
  now adds natural asymmetry, flyaway hairs, uneven skin tone, a lived-in room.
- [x] Phone realism: handheld, 9:16, imperfect framing, sensor grain. Harness: ugc look, `talk` move.
- [x] Still first, then image-to-video; one character reference reused every shot. Harness: character sheet + `SAME`.
- [x] Check every clip for plastic skin, warped hands, gibberish text, identity drift at the seams. Harness: `qa.py`.
- [x] Specific casting and setting (age, build, one imperfection, objects in the room), varied per ad. Harness: `DRAFT`.
- [ ] Hybrid real-creator hook: needs a real recording; `voice_ref` covers the voice only.
- Sources: https://getimg.ai/blog/generate-ugc-style-ads-with-ai , https://www.rocketshiphq.com/ai-ads-that-dont-look-like-ai/ ,
  https://lumalabs.ai/news/ugc-style-ai-video-prompts , https://higgsfield.ai/academy/how-to-use/how-to-make-ultra-realistic-ai-ads ,
  https://www.atlascloud.ai/blog/guides/how-to-make-ai-ugc-ads

## Prompting image-to-video (LTX-2.5, Wan 2.2)
- [x] One flowing present-tense paragraph, action first; describe only what changes. Harness: `prompting.motion()`.
- [x] Camera move relative to the subject and where it settles; keep motion simple and plausible. `MOVES`.
- [x] Name the real sound sources; dialogue in quotes; write pauses and beats in. `sound:`, `talking()`, `LEAD`.
- [x] One light logic per shot, no crowded frames. `DRAFT`: "no crowds, nothing in the air".
- [x] Keep on-screen text out of the model; add it in post. Captions are burned in with ffmpeg.
- Sources: https://ltx.io/blog/ltx-2-5-prompt-guide , https://docs.ltx.io/open-source-model/usage-guides/prompting-guide ,
  https://ltx.io/blog/lighting-prompt-guide

## Hooks and structure
- [x] Hook resolves inside 3 s (the algorithm decides near 1.5 s); a concrete situation, not marketing words. `DRAFT`:
  under 9 words, movement in frame one.
- [x] Structure: hook, problem or demo, proof (before/after), one CTA. `DRAFT`.
- [x] Hook types incl. result-first and bold claim; no "comment YES". `HOOK_TYPES`.
- [x] Muted viewers: the hook is also on screen as text, one strong overlay. `captions()` Hook style.
- [x] Hook variants share the body. `make_ad(hooks=...)`.
- [ ] A hook shorter than the even split of shots: `plan()` cuts on pauses so talking shots start on whole words;
  shortening the first shot would cut mid-sentence. The drafter is told to write a short hook line instead.
- Sources: https://www.opus.pro/blog/tiktok-hooks-that-go-viral-2026 , https://www.gethookd.ai/learn/5-best-hooks-for-tiktok-ads-in-2026-types-examples-tips/ ,
  https://tlinky.com/3-second-hook/ , https://www.stackmatix.com/blog/tiktok-ad-creative-best-practices-2026

## Editing and retention
- [x] New shot every 2-3 s (guides say 1-2 s for talking-head edits); talk shots at most half. `DRAFT`, `want` in `make_ad`.
- [x] Jump-cut punch-in on a talking shot to stress a phrase. `ads.punch()` crops 12% from the middle of talking
  shots of 3 s or more; the clip is never retimed, so lip-sync holds.
- [x] Captions: 1-3 words, a keyword in the accent colour, a small pop-in. `ads.hot()`, `captions()`.
- [x] Whoosh on cuts, synthesised with ffmpeg (pink noise, no assets), low in the mix. `WHOOSH*` in `assemble()`.
- [x] -14 LUFS, room tone, music ducked under the voice. Unchanged.
- [ ] Zoom punch-ins on non-talking shots: they already move with the camera; a crop on top fights it.
- [ ] Pop / click sound effects and trending audio: no source found and no assets are allowed.
- Sources: https://descript.com/blog/article/edit-short-form-video , https://www.opus.pro/blog/video-editing-tips ,
  https://www.capcut.com/resource/short-form-videos-for-advertisement , https://captions.ai/blog/video-editing-tips-for-beginners-2026-guide

## Animation styles
- [x] Name the material and the motion timing, one style per prompt, a reusable style block. Looks `claymation`
  (plasticine, thumbprints, stepped 12 fps feel, tabletop camera) and `anime` (cel shading, limited animation,
  painted background); `animated` stays the Pixar-like 3D look.
- [ ] Kinetic typography: image models garble words; the words stay in the captions.
- [ ] Negative prompts to push away photorealism: the distilled models run at guidance 1, so the look is said positively.
- Sources: https://lumalabs.ai/news/3d-claymation-ai-prompts , https://www.magnific.com/blog/seedance-2-5-animation-prompts/ ,
  https://www.opus.pro/blog/claymation-ai , https://invideo.io/faq/how-do-you-write-ai-video-prompts-for-a-studio-ghibli/

## Round 2: open-model techniques (2026-12-12)
Searched for what people running LTX-2.x, Wan 2.2, Qwen-Image-Edit 2511 and ComfyUI do about morphing, hands and
product drift. Node availability was read from our ComfyUI's `/object_info` (read-only). Honest note: most search hits
were docs and model cards; I found no controlled A/B on morphing, so expected gains below are estimates, not measurements.

### Done
- [x] **Repair a rejected still by editing it, not redrawing it.** Qwen-Image-Edit 2511 was released with fixes for
  image drift and better identity/product consistency, so an edit keeps what it is not told to change. Take 2 of a still
  that QA rejected is now `workflows.scene()` on the flawed still (picture 1) plus the real product photo (picture 2)
  with the QA "fix" sentence (`ads.REPAIR`); take 3 (never judged) stays a fresh draw as a hedge, and falls back to
  that when Qwen-Edit is missing. Targets: product drawn wrong (54), hands/holding (31), person changes (19), since the
  right parts of the frame survive. Expected gain: fewer second-take redraws that fix one flaw and break another.
  No new model. Sources: https://docs.comfy.org/tutorials/image/qwen/qwen-image-edit-2511 ,
  https://www.alibabacloud.com/blog/qwen-image-edit-2511-improve-consistency_602762 , https://huggingface.co/Qwen/Qwen-Image-Edit-2511

### Already in place (found again)
- [x] Re-conditioning on the start image at strength 1.0 in the LTX upscale pass (community reports a blurrier result
  without it): `ltx()` "again". First-frame `LTXVPreprocess` image compression: upstream also re-compresses the
  conditioning image. Source: https://github.com/dgrauet/ltx-2-mlx/issues/188
- [x] Refine-details IC-LoRA exists in `workflows.refine()` (not in the ad path: it smoothed skin at native size).

### Recommended, not done
- [ ] **First + last frame (keyframe) conditioning on LTX.** `LTXVAddGuide` (frame_idx 0 and -1, then `LTXVCropGuides`
  before the upscaler and decode) is installed; ComfyUI ships a LTX-2.3 FLF template and Kijai notes `LTXVAddGuide`
  gives the model more freedom than the rigid in-place node. For a static closing product shot, guiding the last frame
  with the same still at 0.3-0.6 should stop the product melting over 5 s. Not done: the guides sit in the latent and
  the AV concat/separate, masks and two-pass crop must be validated on a render, and ComfyUI was busy. No download.
  Expected: fewer morph fails (40) on the hero and end-card shots, estimate 20-30 percent. Sources:
  https://docs.comfy.org/tutorials/video/ltx/ltx-2-3 , https://huggingface.co/Kijai/LTX2.3_comfy/discussions/17 ,
  https://www.runcomfy.com/comfyui-workflows/ltx-2-3-first-last-frame-in-comfyui-keyframe-to-smooth-video
- [ ] **LTX Ingredients IC-LoRA** (`ltx-2.5-22b-ic-lora-ingredients-0.9`, already installed, about 1.3 GB, Lightricks
  licence, the LTX community licence free under $10M a year): conditions video on one composite reference sheet (props as
  product-style renders, characters as close-up plus turnaround), the best fit for product and person consistency
  across clips. The card reportedly recommends a single non-two-stage 30-step recipe, not the distilled 8+3 step graph,
  so it needs its own workflow and a VRAM test (a third-party page claims 24 GB, unverified). Expected: the largest
  gain for product/person drift in clips. Sources: https://ltx.io/model/capabilities/ingredients ,
  https://docs.ltx.io/open-source-model/integration-tools/ic-lo-ra-adapters ,
  https://huggingface.co/Lightricks/LTX-2.3-22b-IC-LoRA-Ingredients
- [ ] **Face distortion is a first-pass resolution problem**: the first pass runs at half size, a small face covers about
  one latent cell. Fix options: first pass at 0.75 size for shots with a face in a wide frame (costs about 2x the
  first pass), or the community "LTX-Best-Face-ID" LoRA (size and licence not checked). Source:
  https://github.com/dgrauet/ltx-2-mlx/issues/188 , https://note.com/ai_driven/n/nd2cb6372ef00
- [ ] **Pose/depth/union IC-LoRAs** (Lightricks; about 0.3-1.3 GB each, LTX licence): drive a clip from a reference
  motion, which fixes missing or wrong actions (22) but needs a reference video per shot, which the pipeline has not.
  Source: https://docs.ltx.video/open-source-model/usage-guides/ic-lo-ra , https://huggingface.co/yrrhall/LTX-2-19b-IC-LoRA-Union-Control
- [ ] **Hand/face detailer on stills** (Impact-Pack style FaceDetailer/hand detector): not installed; the Qwen-Edit
  repair covers hands by prompt instead. A detector plus inpaint is a custom-node install (GPL-3.0 for Impact Pack).
  `SAM3_Detect` is present and could mask hands for an inpaint pass if the Qwen repair proves too weak.
- [ ] **Product paste-back (SAM mask of the real product composited over the still):** pasting a cut-out reads as
  flat (wrong perspective and light, a held product is rotated); not tried. Product LoRA per SKU: training time per
  product, not worth it for dropshipping volume.
- [ ] STG (`LTXVApplySTG`) for temporal coherence: needs cfg above 1 guidance passes, which the distilled model is not
  tuned for; test before use.
