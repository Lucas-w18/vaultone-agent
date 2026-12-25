"""The words of the trade: every term with what it looks like and what it is for.

A model often knows a name only loosely ("Rembrandt" can paint you a painter), so the name picks and the description is what
gets sent. `find` goes from plain words to terms ("scary", "expensive", "like a memory"), `say` from a term to its description.
Each entry: name: (what you see, when to use it).
"""
from __future__ import annotations

import math
import re

LIGHT = {
    "high key": ("bright, even light with almost no shadows, pale background", "cheerful, clean, comedy, beauty, tech"),
    "low key": ("one small light, most of the frame in deep shadow", "tension, secrets, drama, luxury"),
    "rembrandt": ("key light high from one side, a small triangle of light on the cheek in shadow", "serious portrait, character, wisdom"),
    "butterfly": ("light straight in front and above the face, a small shadow under the nose, sculpted cheekbones", "glamour, beauty, fashion"),
    "split light": ("light exactly from the side, one half of the face bright and the other half black", "conflict, two-faced character, villain"),
    "loop light": ("light slightly above and beside the face, a short soft nose shadow", "natural flattering portrait, interview"),
    "broad light": ("the side of the face turned to the camera is the lit side, the face looks wider", "open, friendly, healthy"),
    "short light": ("the side of the face turned away from the camera is lit, the near side in shadow, the face looks slimmer", "depth, mood, drama portrait"),
    "chiaroscuro": ("strong pools of light against black, figures emerging from darkness", "painterly, religious, crime, epic"),
    "silhouette": ("a bright background behind a completely dark figure, only its outline readable", "mystery, ending, anonymous, iconic"),
    "rim light": ("a thin bright edge along hair and shoulders from a light behind, separating the figure from the dark", "hero, product reveal, premium"),
    "hard light": ("a small bare source, sharp-edged dark shadows, visible texture", "heat, stress, fashion, noon"),
    "soft light": ("a large source close by, shadows that fade gradually", "tender, beauty, calm, food"),
    "bounce light": ("light reflected from a wall or floor filling the shadows with its colour", "natural interiors, gentle realism"),
    "top light": ("light from directly above, eye sockets and chin in shadow", "interrogation, power, loneliness, card table"),
    "underlight": ("light from below the face, shadows thrown upwards", "horror, campfire story, unease"),
    "golden hour": ("low warm sun from the side, long shadows, glowing edges, slight haze", "love, hope, nostalgia, travel"),
    "blue hour": ("deep blue even light after sunset, first warm windows and street lamps", "longing, calm, city, waiting"),
    "day for night": ("a scene lit like moonlit night with a cool blue cast, dark sky, shapes still readable", "stylised night exteriors, old westerns"),
    "moonlight": ("cool pale light from high on one side, soft-edged shadows, the rest nearly black", "romance, sleep, danger outdoors"),
    "window light": ("soft daylight from one window at the side, falling off across the room", "honest, domestic, thinking, product at home"),
    "practical light": ("the lamps seen in the picture light the scene: a table lamp, a sign, a fridge", "believable night interiors, intimacy"),
    "firelight": ("low flickering orange light from a fire, moving shadows, dark surroundings", "stories, survival, warmth, ritual"),
    "venetian blinds": ("hard light through slats, parallel stripes of light and shadow across the face and wall", "noir, suspicion, office at dusk"),
    "dappled light": ("sun through leaves, moving spots of light and shade", "summer, childhood, garden, memory"),
    "volumetric light": ("visible shafts of light through dust, smoke or mist", "awe, church, forest, workshop, reveal"),
    "flat light": ("even grey light from everywhere, hardly any shadow", "boredom, documentary, bleak realism, catalogue"),
    "neon light": ("saturated pink and blue light from signs, reflections on wet surfaces and skin", "night city, youth, future, danger"),
    "teal and orange": ("warm skin against cool blue-green shadows", "action, blockbuster, clear separation"),
    "monochrome red": ("everything lit in one deep red, other colours gone", "rage, desire, alarm, darkroom"),
    "screen glow": ("a cold bluish light on the face from a phone or monitor, the room dark", "night work, loneliness, secrets, tech"),
    "passing light": ("bands of light sweeping across faces, as from cars or a train window", "travel, thought, chase, unease"),
    "strobe light": ("short hard flashes freezing single moments between darkness", "club, panic, music video"),
    "theatrical light": ("one hard round spotlight on a figure, a long shadow on a dark empty floor", "stage, confession, dream, fashion"),
    "overcast": ("a bright grey sky as one huge soft source, muted colours", "quiet drama, northern, honest faces"),
    "candlelight": ("small warm flames close to the faces, very dark room, golden skin", "period drama, dinner, prayer"),
    "direct flash": ("on-camera flash, bright foreground, hard shadow right behind, dark background", "party, paparazzi, raw, fashion"),
    "backlit haze": ("the sun behind the subject, bloom and lowered contrast, glowing hair", "memory, freedom, music, summer"),
}
SIZE = {
    "extreme wide shot": ("the place fills the frame, a person is a small figure in it", "scale, loneliness, where are we"),
    "wide shot": ("the whole body and the room around it", "action, relation to the place"),
    "full shot": ("one person from head to toe filling the height", "costume, dance, posture"),
    "cowboy shot": ("from mid-thigh up", "confidence, standoff, fashion"),
    "medium shot": ("from the waist up, hands visible", "talking and doing at once"),
    "medium close-up": ("from the chest up", "conversation, presenter, emotion with context"),
    "close-up": ("one face or one object fills the frame", "decision, feeling, product detail"),
    "extreme close-up": ("an eye, a fingertip, a thread: one detail fills the frame", "tension, texture, clue"),
    "insert": ("a close shot of an object that matters to the story", "clue, product, letter, clock"),
    "two shot": ("two people in one frame, the space between them readable", "relationship"),
    "over the shoulder": ("past one person's shoulder to the other's face", "dialogue, confrontation"),
}
ANGLE = {
    "eye level": ("the camera at the height of the eyes", "equal, honest"),
    "low angle": ("the camera below, looking up", "power, threat, hero, tall product"),
    "high angle": ("the camera above, looking down", "small, weak, overview"),
    "overhead": ("straight down from above", "pattern, food, fate, map"),
    "ground level": ("the camera almost on the floor", "feet, animals, speed, unusual scale"),
    "dutch angle": ("the horizon tilted", "something is wrong, madness, comic book"),
    "point of view": ("exactly what the character sees", "identification, game, fear"),
    "worm's eye": ("from the ground straight up", "trees, towers, awe"),
}
LENS = {
    "14mm ultra wide": ("huge space, strong perspective, edges stretched, near things big", "interiors, energy, distortion"),
    "24mm wide": ("the room stays part of the story, slight stretch near the edges", "documentary, following, place"),
    "35mm": ("natural view with context", "storytelling, two people in a room"),
    "50mm": ("close to how the eye sees, little distortion", "neutral, portraits with some room"),
    "85mm portrait": ("flattering face, background softly blurred", "beauty, interview, feeling"),
    "135mm telephoto": ("background pulled close and blurred, layers compressed", "watching from far, crowd, desire"),
    "macro": ("tiny things fill the frame, very thin sharp plane", "texture, insects, jewellery, food"),
    "anamorphic": ("very wide frame, oval background lights, horizontal flares", "epic, cinema feel, night city"),
    "fisheye": ("a round bulging view", "skate, music video, surveillance"),
    "tilt-shift": ("a narrow band sharp, the rest blurred so real places look like models", "miniature, city from above"),
    "split diopter": ("one near and one far thing both sharp, a soft seam between them", "tension between two people"),
    "shallow focus": ("only the subject sharp, the rest soft", "attention, intimacy, product"),
    "deep focus": ("everything sharp from near to far", "place, comedy, many things at once"),
    "rack focus": ("the sharp plane moves from one thing to another", "a discovery inside one shot"),
}
COMPOSITION = {
    "rule of thirds": ("the subject on a third line, the eyes on the upper third", "natural balance"),
    "symmetry": ("the subject exactly in the middle, both halves mirrored", "order, control, ceremony, storybook"),
    "negative space": ("a large empty area beside a small subject", "loneliness, luxury, room for words"),
    "leading lines": ("roads, rails or edges that run towards the subject", "depth, direction"),
    "frame within a frame": ("the subject seen through a door, window or gap", "watched, trapped, private"),
    "foreground layer": ("something soft and near at the edge of the frame, the subject behind it", "depth, peeking, being there"),
    "lead room": ("space in the direction someone looks or moves", "calm; take it away for tension"),
    "headroom": ("a little space above the head; a lot of it makes a person small", "weight, isolation"),
    "blocking": ("where people stand and move, and how their distance changes", "who has the power now"),
    "silhouette shape": ("a pose readable from its outline alone", "character design, animation, posters"),
}
COLOUR = {
    "complementary": ("two opposite colours, such as orange against blue", "energy, separation"),
    "analogous": ("neighbouring colours, such as yellow, orange and red", "harmony, one mood"),
    "monochrome palette": ("shades of one colour", "style, control, dream"),
    "accent colour": ("a muted picture with one strong colour on what matters", "guide the eye, product, symbol"),
    "bleach bypass": ("washed colour, hard contrast, silvery highlights", "war, grit, cold thriller"),
    "pastel": ("pale soft colours, low contrast", "sweet, storybook, beauty"),
    "earth tones": ("browns, ochre, olive, cream", "craft, autumn, natural products"),
    "crushed blacks": ("shadows pushed to pure black", "graphic, modern crime"),
    "lifted blacks": ("shadows turned to soft grey", "faded print, memory, indie"),
}
TEXTURE = {
    "35mm film": ("fine grain, soft highlights, natural colour", "cinema"),
    "16mm film": ("coarse grain, softer detail, lively colour", "indie, memory, documentary"),
    "super 8": ("heavy grain, warm faded colour, flicker, rounded corners", "home movie, childhood"),
    "tungsten film stock": ("film made for lamp light: warm lamps stay golden, daylight and night turn blue", "night city, interiors"),
    "halation": ("a red-orange glow around bright lights", "real film at night"),
    "bloom": ("bright areas glow softly into their surroundings", "dream, romance"),
    "vhs": ("smeared colour, scan lines, soft detail", "1980s, found footage"),
    "motion blur": ("moving things smear along their path", "speed, real camera"),
}
MOVE = {
    "dolly in": ("the camera itself moves closer, the background shifts", "realisation, importance"), "dolly out": ("the camera moves away", "ending, loss"),
    "dolly zoom": ("the camera moves back while the lens zooms in: the subject stays, the background stretches", "shock, vertigo"),
    "tracking shot": ("the camera travels with someone", "journey, energy"), "crane shot": ("the camera rises or sinks over the scene", "opening, ending, scale"),
    "arc shot": ("the camera circles the subject", "hero moment, love, product"), "whip pan": ("a very fast sideways turn that smears the picture", "surprise, comic timing, hidden cut"),
    "steadicam": ("a floating smooth walk through the space", "immersion, one long take"), "handheld": ("small natural shakes", "presence, stress, documentary"),
    "tilt": ("the camera stands still and looks up or down", "reveal of height"), "pan": ("the camera stands still and turns sideways", "survey, follow"),
    "snap zoom": ("a sudden fast zoom", "comedy, action, 1970s"), "bullet time": ("time stops while the camera moves around", "spectacle"),
}
EDIT = {
    "hard cut": ("straight from one shot to the next", "the normal cut"), "match cut": ("shape or movement in one shot continues in the next", "clever link between places or times"),
    "jump cut": ("the same view with a piece of time missing", "impatience, vlog, passing time"), "smash cut": ("from loud to silent or the other way at once", "shock, joke"),
    "cross-cutting": ("two places alternate, happening at the same time", "chase, suspense"), "l-cut": ("the picture changes, the old sound goes on", "smooth dialogue, memory"),
    "j-cut": ("the next scene is heard before it is seen", "pull the viewer forward"), "cutaway": ("a short look at something else", "hide a cut, show a reaction"),
    "montage": ("many short shots tell a long time", "training, falling in love, making of"), "dissolve": ("one picture melts into the next", "time passes, dream"),
    "cold open": ("the story starts before any title", "hook"), "loop": ("the last frame leads into the first", "short videos watched twice"),
    "speed ramp": ("time slows or speeds up inside one shot", "sport, product, impact"),
}
STORY = {
    "hook": ("the first second shows something unfinished or unexpected", "stop the scroll"), "inciting incident": ("the event that breaks the normal day", "start of the story"),
    "stakes": ("what will be lost if it fails", "make people care"), "turning point": ("a decision that can't be undone", "middle of the story"),
    "payoff": ("something shown early turns out to matter", "satisfaction"), "reversal": ("the opposite of what was expected happens", "twist, comedy"),
    "show don't tell": ("a feeling is visible in what someone does", "every scene"), "dramatic irony": ("the viewer knows what the character doesn't", "suspense, comedy"),
    "button": ("a last small moment after the ending", "smile, brand, share"), "before and after": ("the same view twice with one change", "product, transformation"),
    "macguffin": ("the thing everybody wants, whatever it is", "adventure"), "slow burn": ("tension that grows without release", "thriller, romance"),
}
SOUND = {
    "diegetic sound": ("sound that comes from inside the scene", "realism"), "score": ("music only the viewer hears", "emotion"), "foley": ("steps, cloth and handling recorded close", "touch, realism"),
    "room tone": ("the quiet hum of a place", "believable silence"), "ambience": ("the background sound of the place", "where are we"), "riser": ("a sound that climbs to a cut", "build-up"),
    "stinger": ("one short hit", "scare, logo, punchline"), "sound bridge": ("a sound that continues across a cut", "link scenes"), "ducking": ("music gets quieter under a voice", "clear speech"),
    "silence": ("everything stops", "the strongest moment"), "leitmotif": ("a short tune that belongs to one character", "memory, series"),
}
ANIMATION = {
    "squash and stretch": ("bodies flatten on impact and lengthen in speed while their volume stays", "life, weight, fun"), "anticipation": ("a small move back before the big one", "readable action"),
    "follow-through": ("hair, cloth and tails arrive after the body", "weight, nature"), "ease in and out": ("movement starts and ends gently", "nothing real moves at one speed"),
    "arcs": ("hands and heads travel in curves", "natural motion"), "secondary action": ("a small extra action beside the main one", "character"), "smear frame": ("one stretched drawing between two poses", "snappy speed"),
    "on twos": ("each drawing is held for two frames", "hand-drawn feel"), "parallax": ("near layers move faster than far ones", "depth in 2D"), "stagger": ("things arrive one after another, not together", "lists, titles, interfaces"),
    "overshoot": ("something passes its goal and settles back", "playful, springy"), "cel shading": ("3D with flat drawn-looking shadows", "games, anime"),
}
DESIGN = {
    "hierarchy": ("one thing is clearly the largest, then the next", "what to read first"), "grid": ("everything lines up on the same few lines", "order, trust"), "white space": ("empty room around what matters", "calm, expensive"),
    "contrast": ("a clear difference in size, weight or colour", "readable, exciting"), "kerning": ("the space between two letters set by eye", "large titles, logos"), "leading": ("the space between lines", "comfortable reading"),
    "serif": ("letters with small feet", "tradition, editorial, trust"), "grotesque": ("plain letters without feet", "modern, neutral, technical"), "duotone": ("a photo in two colours", "poster, unity of mixed photos"),
    "isometric": ("3D without perspective, all angles equal", "explainers, games, maps"), "swiss style": ("grid, one plain typeface, big size jumps, few colours", "posters, technology"), "brutalist": ("raw, oversized, few rules, hard edges", "fashion, culture, attention"),
}
THREE_D = {
    "blockout": ("the scene in plain shapes at true size, before any detail", "decide camera, scale and movement first"), "topology": ("how the surface is divided; even four-sided patches that follow the form", "models that bend or get edited"),
    "low poly": ("few flat faces, visible edges", "games, phones, a clean graphic style"), "bevel": ("edges slightly rounded so they catch a line of light", "makes hard objects look real"),
    "pbr material": ("colour, roughness and metal described separately, as real surfaces behave", "believable in any light"), "roughness": ("how blurred reflections are: 0 is a mirror, 1 is chalk", "the quickest way from plastic to real"),
    "normal map": ("fine bumps drawn into the surface without extra shape", "detail that costs nothing"), "subsurface scattering": ("light enters and glows inside", "skin, wax, leaves, milk"),
    "ambient occlusion": ("soft darkness where surfaces meet", "things sit on the ground instead of floating"), "hdri": ("a photo of a whole surrounding used as the light", "product shots, real reflections"),
    "rigging": ("a skeleton inside a model with controls", "anything that has to move"), "retopology": ("a clean light surface rebuilt over a dense one", "after a scan or AI model"),
    "level of detail": ("simpler versions for far away", "large scenes that stay fast"), "global illumination": ("light bouncing between surfaces and carrying their colour", "rooms that feel real"),
}
GAME = {
    "core loop": ("the few actions repeated all the time and why they feel good", "design this before anything else"), "game feel": ("instant response, small shakes, sounds and particles on every action", "makes simple games satisfying"),
    "coyote time": ("a jump still works a moment after leaving the edge", "fair platformers"), "hit stop": ("everything freezes for a blink on impact", "weight in fights"), "telegraphing": ("an enemy shows its attack before it lands", "fair difficulty"),
    "difficulty curve": ("harder in steps, with rests between", "keep people playing"), "greybox": ("a playable level in plain blocks", "test fun before art"), "parallax background": ("layers that scroll at different speeds", "depth in 2D"),
    "onboarding": ("the first minute teaches by doing, without text", "phones, web games"), "juice": ("bounce, sparks, sound and camera kick as reward", "arcade, casual"),
}
INTERFACE = {
    "affordance": ("a thing looks like what can be done with it", "buttons, handles, sliders"), "feedback": ("every touch answers within a tenth of a second", "trust, speed"), "recognition over recall": ("choices are shown, not remembered", "menus, pictures instead of terms"),
    "progressive disclosure": ("the common things first, the rest one tap deeper", "powerful but calm apps"), "hick's law": ("fewer choices at once are chosen faster", "home screens, onboarding"), "fitts's law": ("big and near targets are hit faster", "main button under the thumb"),
    "empty state": ("a screen without content that says what to do first", "new users"), "skeleton screen": ("grey shapes where content is about to appear", "feels faster than a spinner"), "micro-interaction": ("one small movement that confirms one action", "like, save, send"),
    "call to action": ("one clear next step in a few words", "every page has one"), "above the fold": ("what is seen before scrolling", "landing pages"), "dark mode": ("light text on near-black, softer colours", "evening, video, code"), "bento grid": ("cards of different sizes in one tidy grid", "feature pages"),
}
MUSIC = {
    "bpm": ("beats per minute: 60 to 80 calm, 90 to 110 walking, 120 to 130 dance, 140 and up driving", "match the speed of the cut"), "drop": ("everything stops, then the full beat returns", "reveal, product, sport"), "build-up": ("layers and speed increase towards a moment", "before a reveal"),
    "arpeggio": ("the notes of a chord played one after another", "movement, technology, wonder"), "pad": ("long soft held chords", "atmosphere under a voice"), "ostinato": ("a short pattern that never stops", "tension, thinking, investigation"), "lo-fi": ("soft drums, tape hiss, mellow keys", "study, cosy, vlog"),
    "major key": ("sounds open and bright", "happy, confident"), "minor key": ("sounds closed and dark", "sad, serious, mysterious"), "staccato": ("short separated notes", "sneaking, comedy, precision"), "legato": ("notes that flow into each other", "tender, flowing"), "four on the floor": ("a bass drum on every beat", "dance, fashion, energy"),
    "syncopation": ("accents between the beats", "groove, funk, playful"), "crescendo": ("slowly getting louder", "emotion rising"), "stems": ("drums, bass, voice and the rest as separate files", "mixing under a voice"),
}
COPY = {
    "pattern interrupt": ("a first line or image that does not fit what people expect", "stop the scroll"), "curiosity gap": ("say enough to make them need the rest", "first line, title"), "pain point": ("name the exact annoyance in the buyer's words", "problem and solution ads"),
    "social proof": ("real numbers, reviews or people who use it; never invented", "trust"), "objection handling": ("answer the reason not to buy before it is asked", "price, size, trust"), "value proposition": ("what you get and why this one, in one sentence", "top of a page"),
    "aida": ("attention, interest, desire, action, in that order", "classic ad, sales page"), "problem agitate solve": ("the problem, how bad it gets, the way out", "short ads"), "specificity": ("a number or detail instead of an adjective", "makes any claim believable"),
    "risk reversal": ("refund, trial or guarantee you really give", "expensive or unknown products"), "scarcity": ("a real limit in time or number", "launches; a false one costs trust"), "voice of customer": ("words taken from how buyers really talk", "headlines, hooks"),
}
HARNESS = {
    "harness": ("everything around a model that lets it act: tools, memory, rules, the loop", "the product itself, whatever model runs in it"), "agent loop": ("think, act, look at the result, repeat until done", "how any agent works"),
    "tool call": ("the model asks the harness to do one thing with exact arguments", "files, web, pictures, messages"), "context window": ("how much text a model can hold in mind at once", "long tasks forget when it is full"),
    "compaction": ("old conversation replaced by a summary", "long tasks that must not forget the goal"), "context engineering": ("choosing what the model sees at each step and what stays out", "better answers, lower cost, faster"),
    "system prompt": ("the standing instructions before any message", "role, rules, style"), "sub-agent": ("a second agent with a fresh mind for one part of the work", "research, checking, parallel work"), "orchestration": ("deciding which agent or model does what, when", "several specialists on one job"),
    "model routing": ("each task goes to the model that suits it: small and fast, or slow and strong", "the right model for the right use, cost, speed"), "guardrail": ("a limit in code the model can't talk its way past", "money, deleting, posting"), "permission gate": ("every action is judged before it runs: do, ask or never", "own rules, trust"),
    "human in the loop": ("a person approves the steps that matter", "spending, publishing"), "sandbox": ("a closed room where commands can't reach the rest of the computer", "safe commands"), "skill": ("instructions and scripts loaded only when a task needs them", "teach a system something new without weighing it down"),
    "mcp": ("a standard plug between agents and other programs", "connect apps, connectors"), "trajectory": ("the full record of what an agent did, step by step", "find out why a run failed"), "hallucination": ("the model states something untrue as fact", "check with sources and tests"),
    "grounding": ("answers tied to real files, pages or data", "against made-up facts"), "rag": ("search own documents first, answer from what was found", "knowledge bases, memory"), "structured output": ("the answer in a fixed form a program can read", "briefs, forms, automation"),
    "prompt cache": ("the unchanged start of a conversation is not read again", "speed and cost in long tasks"), "tokens per second": ("how fast a model writes; reading is counted separately", "speed"), "quantization": ("a model stored with less precise numbers, smaller and a little less sharp", "fit a big model on one card"),
    "vram": ("the graphics card's own memory; a model that doesn't fit crawls", "speed, what fits"), "lora": ("a small add-on that teaches a model one style, person or skill", "own style, same character"), "distillation": ("a small model trained to copy a big one", "speed"),
}
GROWTH = {
    "eval": ("a fixed set of tasks with checked answers that gives a score", "know whether a change helped"), "benchmark": ("a public eval that compares systems", "leaderboards"), "a/b test": ("old and new do the same tasks, only one thing differs", "decide by result, not by feeling"),
    "holdout": ("tasks the system never learned from", "is it really better or did it learn the test"), "ablation": ("take one part out and measure what is lost", "find what really matters, lean"), "regression": ("something that used to work and doesn't any more", "after changes, tests"),
    "recursive self-improvement": ("a system that changes its own instructions or code, measures, and keeps only what scores better", "evolution, rsi, growth"), "reflection": ("the system reads its own failures and writes down why", "learn from mistakes"), "prompt evolution": ("many versions of the instructions compete, the best produce the next", "gepa, growth, improve"),
    "flywheel": ("use makes data, data makes it better, better brings more use", "growth that feeds itself"), "feedback loop": ("results change the next action", "improve, learn"), "frontier": ("the best that exists right now", "up to date, scout"), "open weights": ("a model you can download and run yourself", "own it, offline"),
}
SYSTEM = {
    "single point of failure": ("one part whose breaking stops everything", "reliability"), "graceful degradation": ("when one part fails the rest works on with less", "reliability"), "idempotent": ("doing it twice has the same effect as once", "retries, payments, posts"), "retry with backoff": ("try again, waiting longer each time", "network errors"),
    "timeout": ("a limit after which waiting ends", "nothing hangs for ever"), "race condition": ("the result depends on who comes first", "bugs that come and go"), "lock": ("only one may use a thing at a time", "one graphics card, many agents"), "queue": ("work waits in line and none is lost", "renders, posts, background jobs"),
    "bottleneck": ("the slowest part, which sets the speed of all", "speed: fix this first"), "latency": ("how long until an answer begins", "feels fast"), "throughput": ("how much gets done per hour", "gpu busy all day"), "caching": ("keep a result instead of making it again", "speed"),
    "observability": ("logs and numbers that show what the system is doing and why", "find errors"), "modular": ("parts with clear edges that can be swapped", "change one thing without breaking the rest"), "single source of truth": ("each fact is stored in one place only", "no contradictions"),
    "event-driven": ("things happen when something occurs, not by looking all the time", "automation"), "pipeline": ("steps in a row, each feeding the next", "3d to picture to video, income"), "minimum viable product": ("the smallest version that proves the idea", "start here"), "technical debt": ("shortcuts that cost time later", "clean up, refactor"),
}
ALL = {"harness": HARNESS, "growth": GROWTH, "system": SYSTEM, "3d": THREE_D, "game": GAME, "interface": INTERFACE, "music": MUSIC, "copy": COPY, "light": LIGHT, "size": SIZE, "angle": ANGLE, "lens": LENS, "composition": COMPOSITION, "colour": COLOUR, "texture": TEXTURE, "move": MOVE,
       "edit": EDIT, "story": STORY, "sound": SOUND, "animation": ANIMATION, "design": DESIGN}
# plain words people use, and the words the entries use
PLAIN = {"scary": "horror fear unease threat", "creepy": "unease horror", "expensive": "luxury premium", "fancy": "luxury premium glamour", "sad": "loneliness longing loss", "happy": "cheerful fun hope",
         "cozy": "warmth intimacy tender", "cosy": "warmth intimacy tender", "cool": "style future city", "old": "memory period 1980s nostalgia", "retro": "1970s 1980s memory", "epic": "epic scale awe",
         "real": "realism documentary honest", "romantic": "romance love", "funny": "comedy comic joke", "fast": "energy speed action", "calm": "calm quiet", "dreamy": "dream romance memory", "dark": "tension secrets crime",
         "powerful": "power hero", "food": "food texture", "product": "product premium", "around": "circles circle", "forgets": "forget memory summary", "remember": "memory",
         "itself": "own changes improve evolution", "better": "improve scores", "stuck": "hangs timeout", "slow": "speed bottleneck latency", "breaks": "breaking reliability fails", "cheap": "cost",
         "blurry": "blurred soft", "zoom": "zoom", "floating": "ground meet", "boring": "hook stop", "clean": "white calm tidy", "beautiful": "beauty glamour", "shaky": "shakes", "plastic": "real rough",
         "smooth": "floating smooth gently", "above": "above overhead", "below": "below", "behind": "behind", "sun": "sun", "explain": "explainers", "check": "check checked", "job": "task", "jobs": "task"}


def say(term: str) -> str:
    """What a term looks like, for a prompt; the term itself when it isn't in the book."""
    t = " ".join(str(term or "").lower().replace("lighting", "light").split())
    for group in ALL.values():
        if hit := group.get(t) or group.get(t.removesuffix(" light")) or group.get(t + " light"):
            return hit[0]
    return str(term or "").strip()


def expand(text: str, *groups: str) -> str:
    """Text with every term of the trade followed by what it means: "Rembrandt light" -> "Rembrandt light (key light high ...)"."""
    names = {n: d for g in groups or ALL for n, (d, _) in ALL[g].items()}
    done = set()
    for n in sorted(names, key=len, reverse=True):
        m = re.search(rf"\b{re.escape(n)}(?: light(?:ing)?)?\b(?!\s*\()", text, re.I)
        if m and names[n] not in text and not any(n in x for x in done):
            done.add(n)
            text = text[:m.end()] + f" ({names[n]})" + text[m.end():]
    return text


def _words(text: str) -> set[str]:
    """Words without their endings, so "circles" meets "circling"."""
    return {re.sub(r"(ing|ies|es|ed|s|ly|er)$", "", w) if len(w) > 4 else w for w in re.findall(r"[a-z0-9]+", str(text).lower())}


STOP = _words("a an the and of to in with it is like for i my me make makes want look looks feel feels get gets go goes that this when how what thing things on "
              "at by camera person people system each video picture something someone")


def _rarity() -> dict[str, float]:
    count: dict[str, int] = {}
    for group in ALL.values():
        for name, (see, use) in group.items():
            for w in _words(f"{name} {see} {use}"):
                count[w] = count.get(w, 0) + 1
    return {w: math.log(300 / n) for w, n in count.items()}


def find(words: str, n: int = 8) -> list[tuple[str, str, str, str]]:
    """(group, term, what you see, when to use it) for plain words, best first. A rare word counts for more than a common one."""
    typed = re.findall(r"[a-z0-9]+", str(words).lower())
    said, rare, scored = _words(" ".join([*typed, *(PLAIN.get(w, "") for w in typed)])) - STOP, _rarity(), []
    for g, group in ALL.items():
        for name, (see, use) in group.items():
            has = lambda t: sum(rare[w] for w in said & _words(t))        # noqa: E731
            if score := 1.6 * has(name) + 1.3 * has(use) + has(see):
                scored.append((-round(score, 3), g, name, see, use))
    top = scored and max(-x[0] for x in scored)
    return [x[1:] for x in sorted(scored)[:n] if -x[0] >= 0.35 * top]


def menu(*groups: str) -> str:
    """The names a crew can choose from, a line per group."""
    return "\n".join(f"{g}: {', '.join(ALL[g])}" for g in groups or ALL)
