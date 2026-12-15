"""Shots -> prompts for the open video models, written the way they are trained
to read them (LTX-2.5 prompt guide and docs, Wan 2.2 practice, Dec 2026):

- one flowing present-tense paragraph, the ACTION first, joined with "then",
  ending in an end state (short clips with no end state drift or loop);
- image-to-video: the still already fixes who, where, wardrobe and light, so the
  prompt describes only what changes (re-describing the still makes the model
  redraw instead of animate, and faces drift);
- the camera move said relative to the subject, and where it settles;
- the distilled models run at guidance 1, so NEGATIVE PROMPTS DO NOTHING: every
  rule is a positive end state ("sharp focus on the cup", not "no blur");
- quality words ("realistic", "8K", "masterpiece") do nothing; real camera
  language and a genre do ("documentary-style handheld footage");
- talking: the exact words in quotes, "natural lip-sync to the audio", micro
  motions pinned to words (blink, eyebrow raise, a nod), a still camera, and a
  beat of stillness before the first word for the sync to lock onto.

A shot is written "camera: first frame | moves: beats in order | show: the
point that must be visible" (docs/VIDEO-PROMPTS.md).
"""
from __future__ import annotations

import re

# Camera moves as the model reads them: what the camera does relative to the subject, and where it ends.
# No "slow motion"/"slowly": Wan turns those into slow motion.
MOVES = {
    "push in": "The camera pushes in steadily toward {s} and settles close.",
    "crash zoom": "The camera snaps into a fast zoom onto {s}, then holds.",
    "pull back": "The camera pulls back from {s}, revealing the whole scene, and settles wide.",
    "orbit": "The camera arcs halfway around {s}, keeping it centred, and settles on its side.",
    "handheld": "A handheld camera stays close on {s}, with a slight natural sway; {s} stays in frame.",
    "dolly": "The camera tracks sideways alongside {s} with clear parallax, then stops.",
    "tilt up": "The camera tilts up from the ground and settles on {s}.",
    "fpv": "The camera glides fast toward {s} like a small drone, then slows and holds.",
    "macro": "The camera holds an extreme close-up, almost still, sharp focus on the detail.",
    "pov": "First-person view through the person's eyes: only their own hands and forearms are in frame.",
    "static": "The camera stays locked off; only {s} moves.",
    "talk": "The camera holds a steady medium close-up at eye level, like a phone propped up at arm's length.",
    # the hook moves from the viral galleries that a real camera can still do: a bullet-time rig, a drone dive
    "freeze": ("Time freezes mid-action: {s} and everything in the air hang perfectly still while the camera "
               "sweeps in a smooth arc around the frozen moment, then motion resumes."),
    "dive": "The camera dives from high above straight down toward {s} in one unbroken move and lands close on it.",
}
# A look = how the stills are drawn, how the motion prompt ends, and what QA holds them to.
# Real camera words only: the models ignore "realistic", "8K" and "masterpiece".
REAL_BAR = ("Also fail it if it looks AI-made at a glance: waxy or poreless skin, painted rosy cheeks, glossy plastic "
            "surfaces, a too-perfect studio look, garbled lettering.\nIt must pass as {what}. Nothing is excused as "
            "staging, a prop or artistic choice: if it could not happen in real life, it is a problem. Small "
            "imperfections that also happen in real {media} are fine.\n")
# how the voice sounds recorded: a phone a metre away outdoors, a quiet room, or clean studio
PHONE_MIC = "highpass=f=110,lowpass=f=11000,aecho=0.85:0.55:11|23|37:0.10|0.06|0.035,equalizer=f=2800:t=q:w=1.2:g=2.5"
ROOM_MIC = "highpass=f=80,aecho=0.9:0.6:15|31:0.06|0.03"
LOOKS = {
    "ugc": {
        "about": "a customer's own phone video: natural, a little imperfect, not an advert",
        "still": ("Shot on a phone by a real customer: one natural light source, even and a little imperfect, "
                  "true-to-life muted colours, deep focus with the background sharp and recognisable, fine sensor "
                  "noise, real matte texture on fur, skin and fabric, skin with pores and its own colour (no blush, "
                  "no rosy cheeks, no makeup unless described), no extra shine or gloss, no retouching, not a "
                  "studio or advertising photo, no bystanders unless described."),
        "motion": ("Candid everyday footage at real-time speed, natural daylight from one direction, "
                   "true-to-life colour, sharp focus."),
        "qa": REAL_BAR.format(what="a real customer's photo", media="photos"),
        "mic": PHONE_MIC,
        "real": True},
    "documentary": {
        "about": "observational documentary: a real place and real people, available light",
        "still": ("A frame from an observational documentary: available light only, true-to-life colour, the "
                  "people unposed and busy with what they are doing, real skin and clothing texture, a lived-in "
                  "place, natural film-like grain, not staged, no retouching."),
        "motion": ("Observational documentary footage at real-time speed, a camera that reacts to the action, "
                   "available light, natural grain, true-to-life colour."),
        "qa": REAL_BAR.format(what="a real documentary frame", media="footage"),
        "mic": PHONE_MIC,
        "real": True},
    "cinematic": {
        "about": "a film scene: deliberate composition, motivated light, colour grade",
        "still": ("A frame from a feature film shot on a cinema camera with a 35mm lens: deliberate composition, "
                  "motivated light from a real source in the scene with soft contrast, a subtle colour grade, real "
                  "skin texture, gentle film grain, the subject in sharp focus with a naturally softer background."),
        "motion": ("Feature-film footage on a cinema camera at real-time speed: smooth controlled camera "
                   "movement, motivated light, subtle colour grade, gentle film grain, sharp focus on the subject."),
        "qa": REAL_BAR.format(what="a frame from a real film shoot", media="film frames"),
        "mic": ROOM_MIC,
        "real": True},
    "studio": {
        "about": "a clean product commercial: studio light, seamless backdrop, the product the hero",
        "still": ("A product commercial photo in a studio: a seamless backdrop in one soft colour, a large soft "
                  "key light with a gentle rim light, crisp true-to-life materials and colour, clean reflections, "
                  "the product the clear hero in sharp focus, nothing else on the set unless described."),
        "motion": ("Commercial studio footage at real-time speed: precise smooth camera movement, soft key light "
                   "and rim light, clean seamless backdrop, crisp material detail, sharp focus on the product."),
        "qa": REAL_BAR.format(what="a real studio product shoot", media="studio photos").replace(
            ", a too-perfect studio look", ""),
        "mic": "",
        "real": True},
    "film": {
        "about": "nostalgic 16mm film: warm, grainy, home-movie or 90s commercial",
        "still": ("A frame from 16mm colour film: warm slightly faded colours, visible grain, soft halation "
                  "around bright highlights, natural light, real textures, a candid moment."),
        "motion": ("16mm film footage at real-time speed: warm faded colour, visible grain, soft halation, a "
                   "slight gate weave, natural light."),
        "qa": REAL_BAR.format(what="a real 16mm film frame", media="film"),
        "mic": ROOM_MIC,
        "real": True},
    "animated": {
        "about": "a 3D animated short: stylised characters, soft bright light, a family-film look",
        "still": ("A frame from a modern 3D animated feature film: stylised characters with expressive faces, "
                  "soft global illumination, rich but gentle colours, clean shapes and detailed materials."),
        "motion": ("3D animated film footage: expressive character animation with clear poses, smooth camera "
                   "movement, soft global illumination, rich colour."),
        "qa": ("It is meant to be a stylised 3D animated film frame, so a cartoon look is fine; anatomy, "
               "objects and physics must still make sense for the character.\n"),
        "mic": "",
        "real": False},
    # Animation looks name the material and the motion timing: without them the models drift to plastic CGI.
    # One style per prompt (mixing clay, chrome and cartoon fails), written once here and reused for every shot.
    "claymation": {
        "about": "handmade claymation: plasticine characters, a tiny cardboard-and-felt set, stepped stop-motion",
        "still": ("A frame from a handmade claymation stop-motion film: characters and objects sculpted from "
                  "plasticine with visible thumbprints and tool marks, a miniature set built from cardboard, felt "
                  "and paper, warm soft studio lights, a macro lens with a shallow focus, slightly uneven handmade "
                  "surfaces, no text."),
        "motion": ("Claymation stop-motion footage shot on twos with a stepped 12 fps feel: the clay figures move in "
                   "small deliberate steps, thumbprint texture shifts slightly from frame to frame, a miniature set "
                   "under warm lights, a locked-off tabletop camera."),
        "qa": ("It is meant to be a handmade claymation frame, so clay and miniature textures are fine; anatomy, "
               "objects and physics must still make sense for the character.\n"),
        "mic": "",
        "real": False},
    # styles named by their material, the way the viral restyle galleries name them (Knitted, Vinyl Toy, Paper...):
    # the material, its light and how it moves is what the model can draw; "cartoon" alone is not
    "toy": {
        "about": "a vinyl toy world: rounded glossy collectible figures, a candy-coloured miniature set",
        "still": ("A photo of a miniature world made of rounded vinyl collectible toys: soft glossy figures with "
                  "simple faces and chunky proportions, a pastel candy-coloured set, soft studio light with gentle "
                  "reflections, a macro lens with shallow focus, no text."),
        "motion": ("Toy-world animation: the rounded vinyl figures move with bouncy squash and stretch, glossy "
                   "highlights slide across their surfaces, a miniature set under soft studio light."),
        "qa": ("It is meant to be a stylised vinyl-toy world, so toy proportions and gloss are fine; objects and "
               "physics must still make sense in that world.\n"),
        "mic": "", "real": False},
    "knitted": {
        "about": "a knitted world: characters and sets made of wool yarn, felt and stitches",
        "still": ("A photo of a handmade world knitted from wool: characters, props and set made of chunky yarn "
                  "with visible stitches, fuzzy fibres and felt details, warm cosy light, a macro lens with shallow "
                  "focus, no text."),
        "motion": ("Knitted stop-motion footage: yarn characters move in small soft steps, fibres catch the warm "
                   "light, the stitched set stays still and cosy."),
        "qa": ("It is meant to be a knitted handmade world, so yarn and felt textures are fine; objects and "
               "physics must still make sense in that world.\n"),
        "mic": "", "real": False},
    "papercraft": {
        "about": "papercraft: layered paper cut-outs, folded paper figures, a pop-up-book world",
        "still": ("A photo of a layered papercraft scene: characters and props cut and folded from coloured card, "
                  "visible paper grain and cut edges, layers at different depths casting soft shadows on each "
                  "other, warm directional light, no text."),
        "motion": ("Paper cut-out animation: flat paper layers slide and fold, figures hinge at the joints, the "
                   "layers shift with parallax and cast soft moving shadows."),
        "qa": ("It is meant to be a papercraft world, so flat cut paper is fine; objects and physics must still "
               "make sense in that world.\n"),
        "mic": "", "real": False},
    "painted": {
        "about": "a living painting: gouache brushwork, visible strokes, storybook colour",
        "still": ("A frame from an animated film painted in gouache: visible brushstrokes and paper texture, flat "
                  "matte colour with soft painted shading, simple expressive shapes, a warm storybook palette, no "
                  "text."),
        "motion": ("Painted animation: brushstroke texture stays on the surfaces while they move, soft painted light, "
                   "a gentle camera move across the painted scene."),
        "qa": ("It is meant to be a painted animation frame, so brushwork is fine; anatomy, objects and physics "
               "must still make sense.\n"),
        "mic": "", "real": False},
    "editorial": {
        "about": "a bold editorial product shot: colour-block sets, hard sunlight shadows, surreal props",
        "still": ("An editorial product photo for a fashion magazine: a bold colour-blocked set in one or two "
                  "saturated colours, hard direct sunlight with crisp long shadows, one surprising prop (ice cubes, "
                  "a paint puddle, fruit, a tilted plinth) placed with intent, the product the hero, crisp true "
                  "materials, no text."),
        "motion": ("Editorial commercial footage: a precise controlled camera move, hard light and crisp shadows, "
                   "the product the hero of the frame."),
        "qa": ("It is meant to be a styled editorial set, so the bold colours and staged props are fine; the "
               "product and the physics of what touches it must be real.\n"),
        "mic": "", "real": True},
    "anime": {
        "about": "hand-drawn 2D anime: clean line art, flat cel shading, painted backgrounds",
        "still": ("A frame from a hand-drawn 2D anime film: clean cel-shaded line art, flat colour shading with a "
                  "soft shadow tone, a painted watercolour background, expressive large eyes, soft rim light, a "
                  "gentle harmonious colour palette, no text."),
        "motion": ("Hand-drawn 2D anime footage in limited-animation timing: clean line art holds its shape, "
                   "hair and clothes sway in simple shapes, a painted background with a gentle parallax pan, "
                   "soft rim light."),
        "qa": ("It is meant to be a 2D anime frame, so a drawn look is fine; anatomy, objects and physics must "
               "still make sense for the character.\n"),
        "mic": "",
        "real": False},
    "infographic": {
        "about": "clean animated infographic: flat 2D shapes, icons, simple diagrams that move",
        "still": ("A frame from a clean flat 2D motion-graphics explainer: simple geometric shapes and icons, a "
                  "bold limited colour palette on a plain background, crisp vector edges, generous empty space, "
                  "the product drawn as a simple clean illustration, no words or numbers."),
        "motion": ("Smooth flat 2D motion-graphics animation: shapes slide, scale and pop into place with eased "
                   "timing, icons draw themselves on, clean vector look, plain background."),
        "qa": ("It is meant to be a flat 2D infographic animation, so a drawn, simplified look is fine; shapes "
               "must stay clean and the product must stay recognisable.\n"),
        "mic": "",
        "real": False},
}
LOOK = LOOKS["ugc"]["motion"]
# effects the video models draw as goo, ooze or magic glow
EFFECTS = re.compile(r"\b(melt|glow|ooz|drip|bubbl|steam|spark|dissolv|liquef|smok)\w*", re.I)
REAL_PHYSICS = (" Real physics only: nothing oozes, drips or flows out of the product, nothing glows, and every "
                "surface keeps its real solid texture.")
FLUIDS = re.compile(r"\b(steam|smoke|water|rain|snow|hair|fabric|fur|liquid)s?\b", re.I)
# Who a shot is about: a closed list missed "a knitted wool dachshund" (test M drew a different dog every shot,
# with no character sheet), so breeds, kin, jobs and other animals are named too.
PETS = ("dog|puppy|cat|kitten|dachshund|labrador|retriever|terrier|poodle|spaniel|beagle|corgi|pug|bulldog|"
        "husky|collie|shepherd|chihuahua|greyhound|whippet|schnauzer|rabbit|bunny|hamster|parrot|horse|pony")
WHO = re.compile(r"\b(?:a|an|the|same)\s+(?:[\w'-]+\s+){0,4}?(woman|man|girl|boy|person|guy|lady|mom|dad|mother|"
                 r"father|grandma|grandpa|grandmother|grandfather|teen|teenager|student|chef|nurse|worker|"
                 r"mechanic|baker|runner|hiker|kid|child|toddler|baby|" + PETS + r")s?\b", re.I)
THING = re.compile(r"\b(?:a|an|the)\s+([a-z][\w'-]*(?:\s+[a-z][\w'-]*){0,3}?)\s+(?:pressed|standing|lying|resting|"
                   r"held|sits|stands|on|in|with|against|at|by|under|over|next)\b", re.I)
PRONOUN = re.compile(r"^(he|she|it|they)\b", re.I)
SHE = {"woman", "girl", "lady", "mom", "mother", "grandma", "grandmother"}
HE = {"man", "boy", "guy", "dad", "father", "grandpa", "grandfather"}


# Realistic looks drawn as a caption of a real photo, not a list of rules (bench 2026-12-12: the rule-heavy prompt
# through Ideogram's magic-prompt writer made posed, glossy stock photos; a plain caption with the writer off made
# real snapshots: clutter, uneven light, ordinary faces). (opener, talking-shot opener, how the photo feels)
CANDID = {
    "ugc": ("Phone photo, taken by a friend standing nearby:", "Front-camera selfie photo, the phone at arm's length:",
            "An ordinary snapshot: slightly uneven exposure, a little grain, everyday clutter, nobody posing."),
    "documentary": ("Candid photo from a documentary shoot, available light:", "Candid documentary photo, the person "
                    "talking to the camera:", "Unstaged, a little grain, a lived-in place, nobody posing."),
    "cinematic": ("A still frame from an independent film shot on location with available light:",
                  "A still frame from an independent film, the person talking to the camera:",
                  "Light from real sources in the scene, soft natural contrast, slight grain, nobody posing."),
    "film": ("A frame of 16mm colour film:", "A frame of 16mm colour film, the person talking to the camera:",
             "Faded warm colour, visible grain, a candid moment."),
}
CANDID_CAMERA = {"macro": "Close phone photo:", "pov": "Phone photo through the person's own eyes, their "
                 "hands in frame:", "dive": "Photo from high above, looking straight down:",
                 "tilt up": "Low photo from near the ground:"}


def candid(look: str, key: str, frame: str, show: str, product: str, talk: bool) -> str:
    """The still of a realistic shot, written as the caption of a real photo."""
    opener, talker, feel = CANDID[look]
    head = talker if talk else CANDID_CAMERA.get(key, opener)
    if key in CANDID_CAMERA and look != "ugc" and not talk:
        head = CANDID_CAMERA[key].replace("Phone photo", "Photo").replace("phone photo", "photo")
    who = "looking into the lens mid-sentence, the product held loosely at chest height." if talk else (
        # mouth closed: a face toward the lens with a moving mouth and no lip-sync was J2's shot 4
        "They look at what they are doing, not at the camera, mouth closed." if subject(frame)[0] != "the subject" else
        # a close-up of the product at work with nobody holding it: in J2 the video slid and lifted it on its own
        "The hand holding and moving the product is in the frame, gripping it." if key in ("macro", "static", "pov")
        and re.search(r"\b(held|holds?|holding|push|presses|pressed|scrap|swipe|wipe|rub|brush|pull)", frame + " " + show,
                      re.I) else "")
    thing = f"The product is {product.rstrip('. ')}." if product else ""
    return " ".join(x for x in (head, _sentences(frame), _sentences(show), thing, who, feel) if x)


def subject(frame: str) -> tuple[str, str]:
    """("the woman", "she") from the still's description; ("the subject", "it") if nobody is named."""
    m = WHO.search(frame or "")
    if not m:
        return "the subject", "it"
    noun = m.group(1).lower()
    return "the " + noun, "she" if noun in SHE else "he" if noun in HE else "it" if noun in PETS.split("|") else "they"


def named(frame: str) -> str:
    """Who or what the shot is about, as the video model should be told: "the woman", "the heated scraper"."""
    who, _ = subject(frame)
    if who != "the subject":
        return who
    m = THING.search(frame or "")
    return "the " + m.group(1).lower() if m else who


def _sentences(text: str) -> str:
    t = " ".join((text or "").split()).strip()
    return (t[0].upper() + t[1:]).rstrip(". ") + "." if t else ""


# Any person in a real look: named skin beats the airbrushed default (research round 1), whatever the light.
SKIN = " Any person has real skin: visible pores, slight redness and uneven tone, fine lines, a few stray hairs."
for _k in ("documentary", "cinematic", "film", "studio", "editorial"):
    if "pores" not in LOOKS[_k]["still"]:
        LOOKS[_k]["still"] = LOOKS[_k]["still"].rstrip() + SKIN


def look(name: str) -> dict:
    return LOOKS.get((name or "ugc").lower(), LOOKS["ugc"])


# One grade over the whole cut, as a colourist would: mixed AI shots read as one shoot, and each look gets the
# finish its medium has (phone sharpening, film grain and halation, none on animation). ffmpeg filters.
GRADES = {
    "ugc": "unsharp=5:5:0.35,eq=saturation=1.04,noise=alls=5:allf=t",
    "documentary": "eq=contrast=1.03:saturation=0.94,noise=alls=5:allf=t",
    "cinematic": ("colorbalance=rs=-0.03:bs=0.03:rh=0.03:bh=-0.03,eq=contrast=1.05:saturation=0.95,"
                  "vignette=PI/5,noise=alls=4:allf=t"),
    "film": ("curves=all='0/0.05 0.5/0.5 1/0.95',colorbalance=rm=0.03:bm=-0.03,eq=saturation=0.9,"
             "vignette=PI/4,noise=alls=11:allf=t"),
    "studio": "eq=contrast=1.02,noise=alls=2:allf=t",
    "editorial": "eq=contrast=1.04:saturation=1.06,noise=alls=2:allf=t",
}


def grade(name: str) -> str:
    """The look's finishing grade; real looks without their own get a light grain, styled looks nothing."""
    name = (name or "ugc").lower()
    return GRADES.get(name, "noise=alls=4:allf=t" if look(name)["real"] else "")


SOUND = "the quiet natural ambience of the place"


def motion(frame: str, action: str, show: str, move: str, style: str = "ugc", sound: str = "") -> str:
    """Image-to-video prompt for an ordinary shot: action first with its end state, camera, look."""
    who = named(frame)
    # the still is not described again, so a bare "It slides..." would leave the model guessing what "it" is
    act = _sentences(PRONOUN.sub(who, (action or "").strip(), count=1)) or f"{who.capitalize()} moves naturally."
    gentle = " The motion of " + ", ".join(sorted({m.lower() for m in FLUIDS.findall(act)})) + " stays gentle and natural." \
        if FLUIDS.search(act) else ""
    gentle += REAL_PHYSICS if EFFECTS.search(act + " " + (show or "")) else ""
    end = f" The shot ends on this, clearly in view: {show.rstrip('. ')}." if show else ""
    cam = MOVES.get(move, MOVES["static"]).format(s=who)
    # LTX makes the sound with the picture: name real sources, and keep music and voices out (they come later)
    # physics said every time, positively (a distilled model ignores negatives): weight, contact, gravity
    if look(style)["real"] and subject(frame)[0] != "the subject" and not re.search(r"\b(says|speaks|talks|shouts|laughs)\b", act, re.I):
        # the voice is laid over this shot later, unsynced: a mouth that moves reads as broken lip-sync (J2)
        gentle += f" {who.capitalize()} is not speaking: lips stay together, no mouth movement, eyes off the camera."
    if look(style)["real"] and move != "freeze":        # bullet time hangs things in the air on purpose
        # the user saw ice streaming out of the scraper, floating things and cars losing parts
        gentle += (" Objects keep their weight and shape, stay in contact where they touch, and fall with gravity."
                   " Every car and object stays whole, every part in its place. The product only touches and"
                   " pushes; what it scrapes or wipes off falls straight down.")
    hear = f" Sound: {(sound or SOUND).rstrip('. ')}, close and natural; no music, no voices."
    return f"{act}{gentle}{end} {cam} {look(style)['motion']}{hear}"


def settle(frame: str, style: str = "ugc", sound: str = "") -> str:
    """Image-to-video prompt for a short cutaway: the subject stays put with only small real movements, the phone
    handheld. Bench 2026-12-13 (4 stills x 2 seeds, 2.2 s): all 8 read as phone footage by eye; the scripted
    actions (a full-body shake, trotting up to the lens, a hand reaching in) broke in half of theirs."""
    who = named(frame)
    hear = f" Sound: {(sound or SOUND).rstrip('. ')}, close and natural; no music, no voices."
    return (f"Real phone video. {who[0].upper() + who[1:]} stays where it is, with only small real movements: a "
            f"breath, a blink, a slight turn or shift of weight. The phone is handheld and drifts slightly, with a "
            f"little natural shake. {look(style)['motion']}{hear}")


def beat(action: str, frame: str, style: str = "ugc", sound: str = "") -> str:
    """Image-to-video prompt for a short cutaway that does something: the first beat of its action, slowly and
    calmly, the phone handheld. Bench 2026-12-14 (A/B 11's stills, 2 s, 2 seeds; by eye): calm first beats were
    6 of 6 real footage; the same beat at full speed broke both times on a whole-body shake; settle() barely moved
    (the mitt, 90th-percentile flow 1.4 px/frame against 1.9-4.6), and an ad of such shots read as photos."""
    first = re.split(r",? then |;|\. ", action.strip().rstrip("."), maxsplit=1)[0].strip()
    if not re.match(r"(a|an|the|she|he|it|they|her|his|its|one|two)\b", first, re.I):
        first = f"{named(frame)} {first}"
    hear = f" Sound: {(sound or SOUND).rstrip('. ')}, close and natural; no music, no voices."
    return (f"Real phone video. {first[0].upper() + first[1:]}, slowly and calmly. The phone is handheld and drifts "
            f"slightly, with a little natural shake. {look(style)['motion']}{hear}")


def quiet(frame: str, style: str = "ugc") -> str:
    """A talking shot whose lips would not follow the words: the same person, mouth closed, the voice over it."""
    who, he = subject(frame)
    if who == "the subject":
        who, he = "the person", "they"
    return (f"{who.capitalize()} looks into the lens with a small knowing smile, lips closed, saying nothing. "
            f"{he.capitalize()} blinks naturally and gives one small nod, hands low and relaxed. "
            f"{MOVES['talk']} {look(style)['motion']}")


def talking(frame: str, line: str, voice: str = "", style: str = "ugc") -> str:
    """Image-to-video prompt for a talking shot: the words in quotes, lips on the audio,
    micro motions pinned to words, a still camera. The scripted action is left out:
    talking is the action (any turn or demo wins over the lips)."""
    who, he = subject(frame)
    if who == "the subject":
        who, he = "the person", "they"
    words = re.findall(r"[A-Za-z']+", line)
    big = max(words, key=len) if words else ""                   # the eyebrows go up on the strongest word
    tail = " ".join(line.split()[-3:]).strip(" .,!?")
    lead = f"{who.capitalize()} looks straight into the lens, takes a small breath, then speaks clearly to camera"
    accent = next((x.strip() for x in (voice or "").split(",") if "accent" in x.lower()), "")
    how = f" in {'an' if accent[:1].lower() in 'aeiou' else 'a'} {accent}" if accent else ""
    q = line.strip()
    say = f' with natural lip-sync to the audio, saying: "{q if q[-1:] in ".!?" else q + "."}"'
    micro = (f" {he.capitalize()} blinks naturally" + (f", raises {'her' if he == 'she' else 'his' if he == 'he' else 'their'}"
             f" eyebrows on \"{big}\"" if big else "") + (f" and gives a small nod on \"{tail}\"" if tail else "") +
             ", hands low and relaxed, face toward the lens the whole time.")
    return f"{lead}{how}{say}{micro} {MOVES['talk']} {look(style)['motion']}"
