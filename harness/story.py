"""Stories people watch to the end and send on. Written ending first, then read line by line by a bored viewer, and written again where that viewer would leave.

Where the rules come from (read 2026-12-23): Berger & Milkman 2012, about 7,000 articles: awe, amusement, surprise and anger are passed on, sadness is not. Jenny Hoyos on
the Creator Science podcast: hook and hint in three seconds, clear without sound, "but" and "so" between the beats, about 34 seconds, stop right after the payoff. The
MrBeast production memo: show it, don't announce it, every beat bigger than the last. Instagram (Mosseri, January 2025): watch time, likes and sends rank a reel.
Knight, Rocklage & Bart 2024 (Science Advances, about
30,000 films, series, novels and fundraising pages): more and bigger reversals go with better ratings and up to 39 % more funding. Ling et al. 2021 (400 TikToks, a small sample): close-up and medium shots
and words on the picture go with virality, after the number of followers. None of these is an experiment with short films: what we post decides. Our own part: the first stories that kept these rules by the letter still had a dull middle, so scroll() asks at every line what the viewer waits for."""
from __future__ import annotations

import json
import re

from . import reel

CRAFT = """- Second 0: something is already happening in the picture and it is strange, funny or about to go wrong. Somebody without sound understands it.
- Line 1 is a claim, a warning or a rule about the VIEWER's own life or home, 9 words at most, that makes them think "wait, what?". It never gives the ending away.
- Line 2 or 3 puts something at stake or sets a clock: what happens if it fails, how long there is, what must not be seen. From then on the viewer waits for exactly that.
- Each thing happens because of the one before it, or against it. If two could be joined with "and then", one of them goes.
- Good and bad change places: safe, then in danger, then worse, then saved. At least four such turns in thirty seconds, each bigger than the last, and each one visible: the viewer would gasp or breathe out with
  the sound off.
- One moment looks like the worst thing that could happen and is the kindest: cut away before it is clear, let a sound finish it, and show the truth a breath later.
- The first picture is close: a face, or something odd in a mouth or a hand, already moving. The place comes second.
- A payoff every 5 to 7 seconds: a small answer, a laugh, a surprise to look at. Each small answer opens the next question. Never open a third question while two are open.
- Bigger every time: three steps, and the third one goes too far. The most astonishing picture of the film comes at about two thirds, in silence.
- The last turn is a fact that was true from the start. It explains something the viewer has already seen and took for something else.
- The feeling at the end is awe, laughter, relief or being caught, warm and wide awake. A sad ending is saved and not sent: turn it.
- The last line comes at once after the turn, is worth quoting, tells the viewer to look at their own life again, and leads back into line 1. Then it stops.
- People send it to say "this is you", "look at your fridge tonight" or "you will not guess the end". Know which one before writing."""

# Muse kept every rule above and wrote nonsense with a "But" or "So" glued to each line (12-23): an example shows what rules can't.
EXAMPLE = """An example of the craft, for the way it is told only. Never use its subject, character, place or lines:
"Never open your fridge at three a.m." (a tiny man jerks awake on the butter) / "Otto has one second to hit the light." (he runs for a lever) / "One second late, and you'd see him." (he stands stiff between
the eggs, pretending to be one) / "In nine years, nobody ever has." (he wipes his forehead, proud) / "But last night, somebody opened it eleven times." (his smile dies) / "So he ran. Ten times. And on the
eleventh, he fell." / silence (a child's enormous face looks in) / "She didn't scream. She wasn't even hungry." / "All night, she'd been trying to leave him this." (a tiny scarf on the butter) / "So next
time you're hungry at three a.m... knock first."
Why it holds: one little man, one job, one rule anybody understands at once. You know what he fears before the trouble starts. The ending explains the eleven openings you had already seen. Each line is
something a person would say aloud, and makes sense after the one before it."""

IDEAS = """You invent short vertical stories that strangers watch to the end and send to a friend. {idea}It is made as: {medium}.
Invent six different ones. Work backwards: first the last fact, then what must be seen early so that it turns the story round.
{craft}
Simple beats clever: a child of eight can retell the whole story in one sentence after one viewing, and nothing in it needs explaining. One character, one job or wish, one rule of its small world.
Everyday life, one place, at most two characters, one want. Nobody cruel, nobody hurt for fun, no real people, no brands. It has to be shown, not told.
Then judge each like a tired person on a sofa with a thumb on the screen, 0 to 10, hard; most ideas are a 4: stop (would the first second stop me), wait (do I need the end), send (is
there one person I would send it to, and with which words).
JSON only: {{"ideas": [{{"ending": "the last fact", "hook": "9 words at most", "first_second": "what is happening in the picture", "at_stake": "what must not happen", "steps": "three steps, each bigger",
"seen_early": "what the viewer sees and misreads", "retold": "the whole story as a child of eight would retell it", "story": "3 sentences", "send_words": "what the sender writes with it", "stop": 0, "wait": 0, "send": 0}}]}}"""

TELL = """Tell this story aloud to a friend at the kitchen table, in 90 words at most. Plain words, whole sentences, the way people really talk; the friend knows nothing about it and must follow every step.
Start with the strangest thing in it. One character wants one thing; it nearly works, gets worse, then the truth comes out and changes what the friend had thought. Stop at that sentence.
{idea}

The idea:
{premise}

{example}

Only the story as you say it. No title, no notes."""

WRITE = """You write short vertical films that strangers watch to the end and send to a friend. Write this one, {seconds} seconds, made as: {medium}. {idea}

The idea:
{premise}

The story as it was told aloud. Keep its order, its meaning and its plain way of speaking:
{told}

How these films work:
{craft}

"say" is a narrator telling a friend, whole spoken sentences, 3 to 11 words, present or past but one of them throughout. No stage directions, no moral, no explaining what the picture shows; "see" says that:
one picture with a place, who, what moves, how close. A new picture for every line. One line with an empty "say": the silence. {words} spoken words in all.

JSON only: {{"title": "short", "logline": "one sentence, ending included", "hooks": ["the hook", "a second one for the same story", "a third"], "stake": "what the viewer fears or waits for, and from which line on",
 "lines": [{{"say": "the words, or empty", "see": "the picture"}}], "why": "the words somebody sends it with"}}"""

VIEWER = """You are on the sofa, tired, thumb on the screen, and have seen ten thousand of these. This short film starts to play. You see one line at a time and don't know what comes.
Be honest and hard: most films lose you by the third line.

{lines}

For every line: what are you waiting for right now ("nothing" when it is nothing), what did you just get (a laugh, an answer, a surprise, "nothing"), and how likely you are still watching at its end, 0 to 100;
it can only fall, or stay when the line earned it.
Then: did you guess the ending, and at which line (0 for never)? Would you send it to one certain person?
JSON only: {{"lines": [{{"n": 1, "waiting_for": "...", "got": "...", "stay": 0}}], "guessed_at": 0, "send": "to whom and with which words, or empty", "fix": ["the two or three changes that would have kept you, each with its line number"]}}"""


def _json(text: str) -> dict:
    return json.loads(re.search(r"\{.*\}", text, re.S)[0])


def premises(ask, idea: str, medium: str, many: int = 2) -> list[str]:
    """The best ideas, best first: always at least one."""
    about = f"All six are about: {idea.strip()} " if idea.strip() else ""
    try:
        ideas = [x for x in _json(ask(IDEAS.format(idea=about, medium=medium, craft=CRAFT)))["ideas"] if isinstance(x, dict) and x.get("ending") and x.get("story")]
        ideas.sort(reverse=True, key=lambda x: min(float(x.get(k) or 0) for k in ("stop", "wait", "send")) * 10 + sum(float(x.get(k) or 0) for k in ("stop", "wait", "send")))      # one weak leg and it falls
    except (ValueError, TypeError, KeyError):
        ideas = []
    return ["\n".join(f"{k.replace('_', ' ')}: {' '.join(str(x[k]).split())[:400]}" for k in ("retold", "hook", "first_second", "story", "at_stake", "steps", "seen_early", "ending", "send_words") if x.get(k)) for x in ideas[:many]] or ["Invent it yourself, ending first."]


def weak(d: dict) -> list[str]:
    """What can be counted before anybody reads it."""
    out, said = reel.weak(d), [x["say"] for x in d["lines"] if x["say"]]
    if not any(re.search(r"\b(but|until|except|only|still|instead|not|never|n't|nobody)\b|n't\b", x, re.I) for x in said[1:]):
        out.append("Nothing turns: no line goes against the one before it.")
    if sum(bool(re.match(r"(but|so)\b", x, re.I)) for x in said) > max(3, len(said) // 3):
        out.append("Too many lines begin with But or So. The turn has to be in what happens; say most lines without the word.")
    if re.search(r"\b(alone|died|dead|cried|crying|grief|funeral|never came back)\b", " ".join(said[-2:]), re.I):
        out.append("It ends sad. Sad films are not sent on: let the last fact turn it to relief, awe or a laugh.")
    return out


def watched(d: dict, ask, times: int = 3) -> dict:
    """The middle one of three viewers: one alone gave the same story 20 and then 45 (12-24)."""
    seen = sorted((v for v in (scroll(d, ask) for _ in range(times)) if v), key=lambda v: v["end"])
    return seen[len(seen) // 2] if seen else {}


def scroll(d: dict, ask) -> dict:
    """The film read by somebody who wants to scroll on: {"stay": [per line], "drop": the line that loses most, "end": how many are left, "fix": [...]}; {} when there was no answer."""
    lines = "\n".join(f"{i}. PICTURE: {x['see']} | VOICE: {x['say'] or '(silence)'}" for i, x in enumerate(d["lines"], 1))
    try:
        v = _json(ask(VIEWER.format(lines=lines)))
        stay = [max(0.0, min(100.0, float(x["stay"]))) for x in v["lines"]][:len(d["lines"])]
    except (ValueError, TypeError, KeyError):
        return {}
    if len(stay) < len(d["lines"]):
        return {}
    falls = [a - b for a, b in zip([100.0, *stay], stay, strict=False)]
    idle = [i for i, x in enumerate(v["lines"][:-1], 1) if str(x.get("waiting_for") or "nothing").strip(" .").lower() in ("nothing", "none", "")]
    return {"stay": stay, "drop": falls.index(max(falls)) + 1, "end": stay[-1], "idle": idle, "guessed": int((re.findall(r"-?\d+", str(v.get("guessed_at"))) or [0])[0]), "send": " ".join(str(v.get("send") or "").split())[:200],
            "fix": [" ".join(str(x).split())[:240] for x in v.get("fix") or [] if str(x).strip()][:3]}


def write(ask, idea: str, medium: str = "film", seconds: int = 32, rounds: int = 2) -> dict:
    """The finished story, with what the viewer said of it in "scroll". A new version counts only when the viewer stays longer and the editor finds no more than before."""
    drafts = []
    for p in premises(ask, idea, medium):                 # two ideas written out: a good idea on paper is often the worse film
        q = WRITE.format(seconds=seconds, words=round(seconds * 2.3), medium=medium, idea=f"What it is about: {idea.strip()}" if idea.strip() else "", premise=p, craft=CRAFT,
                         told=ask(TELL.format(idea=f"It is about: {idea.strip()}" if idea.strip() else "", premise=p, example=EXAMPLE)).strip()[:1500])
        try:
            d = reel.script(ask(q))
        except ValueError:
            continue
        d["scroll"] = watched(d, ask)
        drafts.append((d["scroll"].get("end", -1), -len(drafts), d, q))
    if not drafts:
        raise ValueError("no story came back")
    *_, best, q = max(drafts, key=lambda x: x[:2])
    for _ in range(rounds):
        seen, points = best["scroll"], weak(best)
        if seen:
            points += seen["fix"] + [f"At line {i} the viewer waits for nothing." for i in seen["idle"][:2]]
            points += [f"The viewer leaves at line {seen['drop']}. Something has to happen there that they did not expect."] if seen["end"] < 80 else []
            points += [f"The ending was guessed at line {seen['guessed']}: hide it better in plain sight."] if 0 < seen["guessed"] < len(best["lines"]) - 2 else []
        if not points:
            break
        old = json.dumps({k: v for k, v in best.items() if k != "scroll"}, ensure_ascii=False)
        try:
            new = reel.script(ask(f"{q}\n\nYou wrote this:\n{old}\n\nIt was read to somebody who wanted to scroll on. Put this right, and keep what worked:\n- " + "\n- ".join(points[:7])))
        except ValueError:
            continue
        new["scroll"] = watched(new, ask)
        if new["scroll"] and (not seen or new["scroll"]["end"] > seen["end"]) and len(weak(new)) <= len(weak(best)):
            best = new
    return best


def filmed(d: dict) -> str:
    """The story as what the film crew is asked for: the words are fixed, the pictures are theirs to stage."""
    return (f"{d['title']}. {d['logline']} The story is finished: one shot for each line, in this order, and \"say\" is the narrator's line word for word (empty where it is silent). "
            f"The first shot is in the middle of the action from its first frame. What the viewer waits for: {d['stake']}\n"
            + "\n".join(f"{i}. SAY: {x['say'] or '(silence)'} | SEE: {x['see']}" for i, x in enumerate(d["lines"], 1)))
