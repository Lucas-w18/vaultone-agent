# Viral formats, editing grammar and conversion specs (Dec 2026)

Searched 2026-12-12. Read first: `AI-VIDEO-METHODS.md`, `docs/VIDEO-PROMPTS.md`; nothing already there is repeated.

**Evidence labels.** `[official]` = TikTok/Meta/Google own help pages. `[measured-vendor]` = a number from a vendor or agency
with no method shown (treat as direction only). `[practice]` = repeated how-to advice, no data. `[opinion]` = mine,
an engineering choice to be A/B tested. Honest summary: **almost nothing here is a controlled test.** The only
platform-owned numbers are in section 4 and 5. The search found no usable data on risers, record scratches, BPM, comment
bait, stroke widths, or "what if" scale shots. Those specs are marked `[opinion]`.

## Ranked top 10 (impact / effort)

| # | Item | Touches | Effort | Why |
|---|---|---|---|---|
| 1 | Script realism rules: contractions, fillers, <=2.8 words/s, word budget per length | drafter prompt | tiny | Script, not visuals, is the main "AI tell" |
| 2 | Native-look defaults and "artifacts of reality" in every prompt, banned polish words | drafter, looks, QA | tiny | TikTok asks for DIY/native look; polish loses |
| 3 | Caption safe zone: avoid bottom 25 % and top 15 % | captions | tiny | Official: keep key content in UI safe zone |
| 4 | AI disclosure + provenance output (label flag, C2PA-keep, log) | assemble, publish | small | Required on TikTok ads; Meta auto-labels |
| 5 | Talking-object structure (face in 0.5 s, 4 beats, <50 words, 8-15 s) | new structure, drafter | small | The one 2026 AI format that is natively a product ad |
| 6 | Length and cut-rate budgets per structure (9-15 s impulse, 15-30 s demo) | drafter, `want` | small | Fewer shots = fewer AI failures |
| 7 | Loop ending: last frame returns to first, end card as overlay | assemble, drafter | medium | Replays; practice advice only |
| 8 | Sound beats: 0.3 s silence before reveal, one impact on payoff, riser into hook-move | sound | medium | Sound-on is the design target (TikTok-Kantar) |
| 9 | Variant batches: 3-5 creatives that differ a lot, refresh every 7-10 days | make_ad | small | Official testing advice |
| 10 | "Satisfying cut/ASMR demo" structure with diegetic-only audio and oversized-scale hook | structure, sound | medium | Top organic AI format; only fits some products |

---

## 1. Viral AI formats and fit for product ads

### 1.1 Talking object / product as character  (rank 5)
- Finding: Creators give an everyday object a face and an unhinged voice; DTC brands use the product itself as the
  speaker. Reported 1-in-6 hit rate for one creator, and a "4x vs branded video" claim traced to a third party. Both
  `[measured-vendor]`, unverified. Structure and timing below are `[practice]`.
- Spec (`talkobj` structure):
  - 0-0.5 s: the object (our product, in its real setting) turns to camera and the face is visible at peak expression.
  - 0.5-10 s: monologue, sarcastic or tired complaint about the problem the product solves.
  - 10-13 s: escalation (faster, more panicked), 13-15 s: button line that ends with the product benefit, then end card.
  - Total 8-15 s, script under 50 words: 1 setup line, 2 complaint sentences, 1 escalation, 1 tag line. At 2.8 words/s
    that is 18 s max, so cap at 40 words for 15 s.
  - Voice: character voice with personality (tired, sassy), not neutral narration. Needs a voice-description field per
    structure in the TTS call. Burned-in captions required.
  - Keep the product label legible: Higgsfield advises a fully visible product on a clean ground and no small text,
    because tiny labels distort when a model animates them.
- Risk: faces on products are a new lip-sync case (non-human mouth). The harness `talk` move uses SyncNet, which expects
  a human mouth; run the QA gate as "mouth moves with audio envelope" instead. `[opinion]`
- Touches: new structure in drafter, voice description, a `look` variant (`phone realism, product has eyes and mouth`), qa.py.
- Sources: https://www.opus.pro/blog/ai-talking-object-videos , https://higgsfield.ai/blog/How-to-make-your-product-go-viral-with-sora-2 (404 at fetch time; found via search), https://www.perfectcorp.com/consumer/blog/generative-AI/ai-talking-objects

### 1.2 AI ASMR cut / slice / pour  (rank 10)
- Finding: Fast-growing organic niche: oversized blade through kinetic sand or soap, marble cascades, ice crush, giant
  fruit slice. Top-down or close, slow motion, 5 s seamless loops, no talking, no vocal music, usually no captions.
  `[practice]`, one vendor blog with a cost table ($2-5 per Reel).
- Fit: good for organic and top-of-funnel for physical, tactile products (kitchen tools, soap, candles, cleaning).
  Poor for anything that needs claims. TikTok's own sound study found voice-over ads got 71 % higher recognition than
  ASMR-audio ads `[official-commissioned]`, so for a conversion ad keep a one-line VO or caption over the ASMR clip.
- Spec (`asmr` structure, 3 shots of 4-5 s, or 1 shot looped):
  - camera: `macro` or top-down `static`; subject oversized relative to hands; action ends in a clean end state.
  - sound: three layers, main trigger (cut, crack, pour), quiet ambient bed, optional click; trigger within the first
    0.5 s; peaks aligned to the visual impact; light reverb; **no music, no voice** in the organic cut.
  - Loop: trim 2-3 frames each end; first and last frame match subject position, light and motion phase.
  - The product appears in the last 1.5 s (held or set down), then the end card.
- Touches: structure, camera spec, sound (diegetic-only mix mode that skips the music bed), assemble.
- Sources: https://lovino.ai/blog/ai-asmr-videos-trending-2026 , https://virlo.ai/tiktok-formats/asmr , https://www.opus.pro/blog/viral-ai-video-styles-2026 , https://ads.tiktok.com/business/id/blog/kantar-report-how-brands-are-making-noise-and-driving-impact-with-sound-on-tiktok

### 1.3 Impossible scale / "what if" and giant product  (hook move)
- Finding: Higgsfield sells a "Giant Product" ad preset and a "what if" counterfactual style (a photoreal absurd premise
  treated as normal, documentary camera, a stated time and place). No performance data. `[practice]`
- Spec: add hook type `scale`: shot 1 shows the product at wrong scale in a real room (as tall as the person, or the
  person hand-sized on the product) in `documentary` or `ugc` look, 1.5-2 s, then cut to the normal-scale demo. A
  physical anchor in frame (door, hand, mug) keeps scale readable. Gravity and contact still required.
- Touches: drafter hook list, a still prompt line, qa "scale reads at a glance".
- Sources: https://higgsfield.ai/blog/6oQMuymwonLq0rmgXfPLPK , https://www.opus.pro/blog/viral-ai-video-styles-2026

### 1.4 Object POV and UGC review  (already covered)
POV and UGC are present. New detail only: UGC scripts use short reactions ("obsessed.") as captions, props enter the
frame from below in POV, a handheld wobble is the trust cue. `[practice]` https://www.opus.pro/blog/editing-aesthetics-dominating-short-form-2026

### 1.5 Green-screen explain and split-screen  (not now)
- Finding: presenter in the left or right third, the visual swapped every 4-6 s. `[practice]`. Needs a presenter matte
  and a proof image per swap; the proof is often not available from a single supplier photo, so it invites fake claims.
- Spec if built: shot 1.5 on `talk`, side third; swap card every 4-6 s using only generated product stills; no
  invented statistics. Touches: assemble compositor. Effort high. `[opinion]` skip.

### 1.6 Not suited to product ads
Brainrot stack (2-3 layers, cut every 0.6-0.8 s), vox/video essay (map every 8-10 s), audio-reactive loops, AI music
video, lo-fi loops, deliberate "AI slop". They are organic-reach styles; none show a product being used. `[opinion]`
Source: https://www.opus.pro/blog/viral-ai-video-styles-2026

### 1.7 Mini-drama micro-series, street interview, tier list, day-in-the-life
No concrete 2026 data found in this pass (one query each would be needed). The existing `story/skit` structure covers
the first; the others need character continuity beyond a single ad. Not recommended until measured.

---

## 2. Viral animation styles and how creators produce them

- Already in the harness: claymation, anime, toy, knitted, papercraft, painted, 3D animated. Section adds only new
  production detail. All `[practice]` from one vendor list.
- **Claymation**: image model makes stop-motion frames (visible thumbprints, soft studio light), then image-to-video with
  a 24 fps stutter feel. Ours uses 12 fps stepped; 12 fps is rougher and reads more handmade. Keep 12 fps. `[opinion]`
- **Ghibli-like scenes** (generic: painted backgrounds, watercolour texture, gentle wind, pastel palette). Everyday
  scenes plus slow ambient motion. Our `anime` look is cel-shaded; add a `watercolor` sibling to `painted` only if
  `painted` is gouache-flat. Low priority.
- **Pixar-like portraits**: expressive eyes, subsurface scattering, warm rim light. Already in `animated`. Do not name
  studios in prompts.
- **Anime hybrid** (live action plus a cel-shaded character, matched light, slight motion blur to bind): a possible
  `hybrid` look for hooks only. Effort high, skip.
- **Collectible/toy POV** (consistent character design across frames, unexpected scenario): our `toy` look + character
  sheet already do this; the trend note is to put the figure in a real room shot as POV.
- Cadence: top creators ship 4-7 a day, run 10 prompt variants per concept, save 2-3 reference frames per character,
  test one style daily for two weeks before judging. `[measured-vendor]` -> supports rank 9 (batches).
- Source: https://www.opus.pro/blog/viral-ai-video-styles-2026

---

## 3. Editing grammar with numbers

Platform-owned numbers first, then engineering defaults. The pipeline's existing 2-3 s cut rate and 1-3 word captions stay.

### 3.1 First frame and hook window
- `[official]` Put the content proposition in the first 3 s; prioritise the hook in the first 6 s (suspense, surprise,
  emotion); TikTok's Creative Codes deck says 90 % of ad recall impact lands in 6 s.
- Spec: QA check on shot 1: a person or the product is in motion at frame 0 (no fade-in, no black frame, no title card);
  hook text on screen by 0.2 s; product visible by 3.0 s. Talking-object: face by 0.5 s.
- Touches: qa (first-frame check), assemble (no fade-in on shot 1), drafter.
- Sources: https://ads.tiktok.com/help/article/creative-best-practices?lang=en , https://ads.tiktok.com/business/library/Creative_Codes_ENG.pdf

### 3.2 Cut length by format  `[practice]` except where noted
| Format | Cut length | Source of number |
|---|---|---|
| Our default product ad | 2-3 s | already set |
| UGC talk | 1.5-3 s with one 12 % punch-in | existing |
| Talking-object | 1 take 8-15 s, one punch-in at escalation (10 s) | opus |
| ASMR | 4-5 s single shot, looped | lovino |
| Brainrot (avoid) | 0.6-0.8 s | opus |
| Greenscreen explain | visual swap every 4-6 s | opus |
| Vox | map or chart every 8-10 s | opus |
Rule `[opinion]`: no shot under 1.2 s (generated clips cannot resolve a product in less), none over 4 s except ASMR.

### 3.3 Captions
- `[official]` TikTok: keep text and key content inside the safe zone; "5-10 words per second when using text" is in the
  TikTok best-practices page (read as: keep on-screen text brief, it is a reading speed ceiling, not a target).
- `[practice]` (opus): bold or semi-bold sans (Montserrat/Arial class), white with black stroke, **avoid bottom 25 % and
  top 15 %** of the frame, centre to upper-middle safest, word-by-word highlight, chunks of 3-7 words shown 2-3 s
  (min 1 s, max 6 s), about 3-4 words/s reading rate. Sources disagree: another vendor says bottom 30 % is "standard" and
  one claims bottom-third placement performs 10-15 % worse. Contradiction left open.
- Spec for 1080x1920 `[opinion]` derived from the above:
  - text box inside y = 288 px (15 %) to y = 1440 px (75 %); default caption baseline at y = 1100 (57 %), hook overlay at
    y = 600-700.
  - font weight 800 (ExtraBold), size 84-96 px, white fill, black stroke 6-8 px at 1080 wide, soft shadow 0 6 px at 40 % black.
  - the existing 1-3 word chunks stay; max 22 characters per line; gold on one keyword (existing); pop-in 0.08 s scale
    0.9 to 1.0 (existing).
  - emoji: no source gives a rule. Allow at most one emoji per ad, only in the hook text, never over the product. `[opinion]`
  - Check the current `captions()` y position against the 25 % rule; the end card price line must sit above y = 1440.
- Touches: captions, end card layout.
- Sources: https://www.opus.pro/blog/tiktok-caption-subtitle-best-practices , https://ads.tiktok.com/help/article/creative-best-practices?lang=en

### 3.4 Zoom, shake, flash, speed ramps  `[opinion]` (no numeric sources found)
- Punch-in 12 % already; keep at 8-12 %. A camera shake impulse on an impact beat: 6-10 px, 4 frames, decaying. White
  flash cut: 2 frames at 60 % white on a hook-move to scene cut only, at most twice per ad.
- Speed ramp: 100 % -> 40 % over 0.25 s on the payoff action then back, only on stills-to-video clips that were
  generated at 24 fps and can be retimed (never on talking shots, which would break lip-sync).
- Do not stack: one of {punch-in, shake, flash, ramp} per cut.
- Touches: assemble (new ffmpeg filters). Priority low. Source: none; test in A/B.

### 3.5 Loop ending  (rank 7)  `[practice]`
- Match last frame to first (subject position, light, motion phase); end mid-action so the viewer re-sees the opening;
  a half-second title card breaks the loop; audio should also loop (music tail cross-fades to its start).
- Spec: `loop=True` option. Draft so shot N ends where shot 1 begins (same prop in the same hand). Put the price and
  title as a translucent lower-third over the last 2 s instead of a separate end card; keep the music bed ending on the
  downbeat then fade 0.3 s. Provide a 1.5 s crossfade variant for ASMR clips.
- No platform data confirms a lift; one blog's "40 % higher watch time" is uncited. Ship as an A/B arm, not a default.
- Sources: https://vimeo.com/blog/post/does-looping-video-increase-views , https://crayo.ai/blog/how-to-make-looping-content-for-tiktok

### 3.6 On-screen progress cues
No source gave numbers. Spec `[opinion]`: for `3 reasons`, a "1/3, 2/3, 3/3" counter at the top safe line (y = 300 px)
and an end-of-video promise in the hook ("3 reasons, #3 is the one"). A thin 6 px progress bar at y = 1450 is a possible
retention cue; skip unless tested. Touches: captions overlay.

### 3.7 Sound design  (rank 8)
- `[official-commissioned]` TikTok-Kantar: 73 % of respondents said they would stop and look at ads with audio; music
  appears in 63 % of ads, voice-over in 39 %. Sound-on is the design target, captions are the muted backup. No data on
  risers, scratches, silence, or BPM exists in what I found.
- Spec `[opinion]`, relative to the existing -14 LUFS mix:
  - whoosh on cuts stays at about -22 dB under voice (existing); impact hit on the payoff shot at -12 dB for 0.25 s,
    one per ad; riser 1.0 s before a hook-move scene change (-20 dB, pink noise sweep 400 Hz to 6 kHz).
  - silence beat: 0.25-0.35 s with the music ducked to -30 dB (not digital silence: keep room tone) right before the
    reveal line. Max twice.
  - record-scratch: skip; it reads as a dated meme, no data.
  - music: 100-120 BPM for demo/story, 120-135 for hook-heavy trend cuts; cuts on beats +-2 frames. Choose from the
    existing bed library by BPM tag. No source; test.
  - trending vs original: agency advice (anecdotal) says trending audio for awareness, original sound for mid/low
    funnel. We have no licensed trending audio, so original beds.
- Touches: sound mixer, music selection.
- Sources: https://ads.tiktok.com/business/id/blog/kantar-report-how-brands-are-making-noise-and-driving-impact-with-sound-on-tiktok , https://ads.tiktok.com/business/creativecenter/quicktok/online/Power_Creative_Elements/pc/en

### 3.8 Voice pacing  (rank 1)
- `[practice]` sources disagree: 130-150 wpm (one TikTok ad guide) up to 165-200 wpm (high-energy promo). Defensible
  range 150-180 wpm = 2.5-3.0 words/s. My arithmetic: 15 s = 38-45 words, 30 s = 75-90 words; write 10-15 % fewer words
  to leave pauses.
- Spec: drafter word budget = floor(duration_s x 2.6) for a spoken ad; hook line under 9 words (existing); TTS rate
  0.95-1.05; trim any pause over 0.35 s between sentences except the designed silence beat.
- Sources: https://typecast.ai/learn/words-per-minute-voice-over-script-length/ , https://syllaby.io/blog/voiceover-pacing-silence-trimming-retention-editing/

---

## 4. Retention and conversion

- **Native style** `[official]`: TikTok asks for DIY, less polished creative that fits with UGC, people and narrative,
  transitions/stickers/graphics for view time, a clear CTA that says what to do. https://ads.tiktok.com/help/article/creative-best-practices?lang=en
- **Length** `[official]`: TikTok states no ideal length. `[practice]` vendor guides: 9-15 s for direct-response native
  ads, 15-30 s for demos and stories. Spec: default 12-15 s for impulse products under about $50, 20-30 s for
  explainers. Drafter picks from price band. https://creatify.ai/blog/tiktok-ads-complete-guide-to-creating-high-performing-creatives-in-2026
- **Spark vs in-feed** `[official, 2020-21, self-reported]`: Spark Ads completion +30 %, engagement +142 %, CVR +43 %,
  CPM -4 %; creator Spark Ads beat non-creator Spark Ads on CTR and VTR. Third-party Q1 2026 aggregates: Spark CTR 2.4 %
  vs 1.0 % in-feed (`[measured-vendor]`, inconsistent across blogs). Takeaway for us: a creator-style, organic-looking
  post can be run as a Spark Ad; the harness output should be delivered as a post-ready file with a caption, not only an
  ad creative. Touches: publish step. https://ads.tiktok.com/business/creativecenter/quicktok/online/Spark-Ads-Creative-Playbook/pc/en
- **Creative testing** `[official]`: 3-5 ad groups, 3-5 creatives per group, big differences between them; refresh when
  delivery declines, add to the existing group. Vendors say 7-10 day fatigue. (rank 9) Spec: `make_ad(variants=N)`
  varies structure + look + hook type together, not one word. https://ads.tiktok.com/help/article/creative-best-practices?lang=en
- **CTA** `[practice]`: "Shop Now" for impulse buys, "Learn More" can pull more clicks on higher-priced items (over
  about $50). On-screen CTA overlay lifts of "18 %" and "152 %" are untraceable vendor claims, do not use as targets.
  Spec: end card CTA text keyed on price: under $50 "Shop now" + price; above, "See how it works". One CTA only; the
  spoken CTA is the last 4-6 words before the end card. https://coinis.com/how-to/high-converting-tiktok-ad-cta
- **Comment bait**: nothing authoritative found. Existing rule (no "comment YES") stays. Allowed-by-practice: end on an
  honest either-or question about use ("Which one would you use first?"), pinned as the caption not the video.
  `[opinion]`; check TikTok Community Guidelines before use.
- **Share signal**: one source says DM shares are the most weighted Reels signal (Buffer, second-hand). Build the
  payoff line to be forwarded ("send this to someone who..."). `[practice]`
- **Hook-rate benchmarks**: one vendor table (3 s hook rate 14.2 % cinematic, 18.5 % studio, 38.4 % raw UGC; ROAS 1.4,
  2.1, 4.8) with no source, sample or period: `[measured-vendor]`, unverified. Use only as a reason to default to
  `ugc`, and to measure our own hook rate. https://dev.to/genra_ai/the-ai-video-ad-trap-why-perfect-videos-have-terrible-ctr-in-2026-1il7
- **Landing match**: a cinematic ad leading to a plain store can lose the click. Spec: end card palette and font follow
  the ad look; keep `studio` and `cinematic` for products with a branded page. `[practice]`

---

## 5. "AI slop" avoidance and platform AI rules

### 5.1 What gets skipped
- `[measured-vendor]` Animoto 2026: about 83 % of respondents say they have watched a video they suspected was AI,
  most often citing robotic gestures. NIQ: uncanny faces distract from the message. Counter-evidence: System1 and
  Jellyfish found some AI ads test above average, and Marketing Week argues AI ads win in testing. So the penalty
  is for the uncanny, not for AI as such. https://www.marketingweek.com/dismiss-ai-ads-winning-creative-effectiveness/ ,
  https://www.techradar.com/ai-platforms-assistants/ai-video-commercials-are-starting-to-spread-but-people-wont-trust-uncanny-valley-endorsements
- `[practice]` The tell is often the script: perfect grammar, no contractions, zero filler words. https://admakeai.com/blog/what-is-ai-ugc-ad.md
- `[practice]` Over-smooth "AI sheen" from words like cinematic, 4K, masterpiece; no contact between product and room
  (no condensation ring, no dust); dead faces without micro-expression or hesitation.

### 5.2 Spec (rank 1 and 2)
- Drafter rules: contractions required; at most one filler per talking shot ("honestly", "okay so"); one specific,
  slightly off-brand detail per line (a number, a place, a brand-less comparison); no "game-changer", "elevate",
  "unlock", "seamless"; no three-item lists in a single sentence unless `3 reasons`. Lines vary in length (4 to 14 words).
- Prompt rules: ban polish words in motion prompts; require one imperfection and one contact effect per shot (rings,
  crumbs, creases, steam); room tone and a sound source in every shot (existing `sound:`).
- QA additions: reject a take whose face has no blink in 3 s; reject a shot where the product does not touch anything.
  Reuse the existing vision gate with two more questions.
- A real-footage opener (hybrid hook) is advised by vendors but needs a real recording; not available (see methods doc).
- Touches: drafter prompt, `prompting.motion()`, qa.py.

### 5.3 Platform AI labels  (rank 4)  `[official]` unless marked
- TikTok ads policy: AI-generated or significantly edited media is allowed with disclosure, via TikTok's AIGC label or
  your own disclaimer, caption, watermark or sticker. TikTok also reads C2PA Content Credentials and may auto-label.
  Blogs say disclosure became a hard condition on 21 July 2026 and that undisclosed ads are rejected; I could not
  confirm the date on a TikTok page `[unverified]`. https://ads.tiktok.com/help/article/tiktok-ads-policy-misleading-and-false-content , https://support.tiktok.com/en/using-tiktok/creating-videos/ai-generated-content
- Meta: "AI info" label on ads made or significantly edited with its tools; photoreal AI people can carry it beside
  "Sponsored". Meta also detects third-party AI ads via industry signals such as C2PA. Label is separate from paid
  partnership disclosure. https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/
- Google/YouTube: declare AI use for non-Google tools; labels under Shorts for realistic synthetic content `[vendor
  summary, billo]`. https://billo.app/blog/ai-labeling/
- Cost of a label `[measured-vendor]`: a Copenhagen Business School study (second-hand) reported a large drop in emotional
  engagement for AI-labelled posts. Plan for the label; do not try to hide it.
- Spec: (1) never strip C2PA / metadata during the final mux; keep ffmpeg `-map_metadata 0` and write
  `comment=AI-generated` (2) the publish step sets TikTok's AI-generated toggle by default for every output with
  generated people or product shots (3) write `provenance.json` per ad: models, prompts, source supplier photo hash,
  date (4) never present a generated person as a real customer or give a fake review/star rating; that is a
  misleading-content violation independent of AI labels. Touches: assemble (mux flags), publish, a logged manifest.

---

## 6. What to build first, in order
1. Drafter prompt block: script realism (5.2) + word budget (3.8) + native-look rules. Files: drafter in `harness/ads.py`.
2. Caption safe zone constants (3.3) and end card position; one test that no text box crosses y < 288 or y > 1440.
3. Provenance + AI-label flag in output (5.3).
4. `talkobj` structure + character-voice field (1.1).
5. Per-price length and CTA rules (4).
6. `loop` option and sound beat set (3.5, 3.7) as A/B arms.
7. `variants=N` big-difference batches (4).
8. `asmr` structure with diegetic-only mix (1.2) and `scale` hook (1.3).
Everything marked `[opinion]` should ship behind a flag and be judged on our own hook rate (3 s views / impressions)
and CTR, since public numbers here are weak.

## Source list (all fetched or surfaced 2026-12-12)
- https://ads.tiktok.com/help/article/creative-best-practices?lang=en  [official]
- https://ads.tiktok.com/business/library/Creative_Codes_ENG.pdf  [official]
- https://ads.tiktok.com/business/id/blog/kantar-report-how-brands-are-making-noise-and-driving-impact-with-sound-on-tiktok  [official]
- https://ads.tiktok.com/business/creativecenter/quicktok/online/Spark-Ads-Creative-Playbook/pc/en  [official]
- https://ads.tiktok.com/help/article/tiktok-ads-policy-misleading-and-false-content  [official]
- https://about.fb.com/news/2025/02/gen-ai-transparency-metas-ads-products/  [official]
- https://billo.app/blog/ai-labeling/ , https://www.opus.pro/blog/viral-ai-video-styles-2026 , https://www.opus.pro/blog/ai-talking-object-videos ,
  https://www.opus.pro/blog/editing-aesthetics-dominating-short-form-2026 , https://www.opus.pro/blog/tiktok-caption-subtitle-best-practices ,
  https://lovino.ai/blog/ai-asmr-videos-trending-2026 , https://dev.to/genra_ai/the-ai-video-ad-trap-why-perfect-videos-have-terrible-ctr-in-2026-1il7  [vendor]
