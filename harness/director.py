"""Shot controls for the phone studio: what each button adds to the prompt.

Every option was rendered with Ideogram and Qwen before it was offered (scripts/director_sheet.py). The buttons'
pictures in gateway/static/shots.jpg come from those renders, 96 x 128 each and in this order. Say what the camera sees
and name no equipment: a softbox in the text put one in the picture. There is no tilted angle, because the product
looked as if it was falling over.
"""
from __future__ import annotations

from .prompting import MOVES

PHOTO = {
    "angle": {
        "eye level": "Seen straight on, the camera at the same height as the product.",
        "low": "Seen from below: the camera is almost on the surface, looking up at the product, which stands tall "
               "against the background.",
        "high": "Seen from above at about 45 degrees, looking down into the scene.",
        "top down": "Seen from directly overhead, the camera pointing straight down, everything laid out flat on the "
                    "surface.",
    },
    "distance": {
        "detail": "An extreme close-up: one part of the product fills the whole frame, its surface texture in sharp focus.",
        "close": "A close-up: the product fills about two thirds of the frame.",
        "medium": "Seen from a few steps back: the whole table or shelf is in view with the things on it, the product about a "
                  "quarter of the frame's height.",
        "wide": "A wide shot of the whole room or place, the product small in it but easy to spot.",
    },
    "light": {
        "window": "Soft daylight from a window on the left, gentle shadows to the right.",
        "golden hour": "Low warm evening sun from the side, long shadows, a bright rim along one edge of the product.",
        "overcast": "Flat grey daylight, almost no shadows, muted colours.",
        "studio": "A clean product photo on a plain seamless light grey backdrop: soft even light from the left, one gentle "
                  "shadow, nothing else in the frame.",
        "hard flash": "Direct on-camera flash: a bright product, a hard black shadow right behind it, a dark background.",
        "night lamp": "Night, one warm lamp close by, the rest of the room falling into darkness.",
        "neon": "Night, pink neon light from one side and blue from the other, reflected on the product.",
    },
    "mood": {
        "lived-in": "A real, used place: a few crumbs, creases and everyday things nearby.",
        "minimal": "Almost empty: one plain surface, one plain wall, nothing else in the frame.",
        "cosy": "Blankets, wood and warm colours, a calm evening at home.",
        "fresh": "Bright and airy, white surfaces, green plants, a clean morning.",
        "dramatic": "Dark surroundings, strong contrast, the product standing out from the shadow.",
    },
}
KEEP = "Keep the product's shape, colour, markings and proportions exactly the same as in image 1."
CLIP = {"move": {k: v.format(s="the product") for k, v in MOVES.items() if k not in ("talk", "pov")}}


def options(kind: str) -> dict[str, dict[str, str]]:
    return {"photo": PHOTO, "clip": CLIP}.get(kind, {})


def picks(kind: str, chosen) -> dict[str, str]:
    """The known choices among those sent; ValueError for one that doesn't exist."""
    if not isinstance(chosen or {}, dict):
        raise ValueError("shot must be an object")
    out = {}
    for group, name in (chosen or {}).items():
        if not name:
            continue
        if not isinstance(name, str) or name not in options(kind).get(group, {}):
            raise ValueError(f"unknown {group}: {name}")
        out[group] = name
    return out


def direct(kind: str, prompt: str, chosen: dict[str, str]) -> str:
    """The prompt with the chosen angle, light and so on written out."""
    said = [options(kind)[g][chosen[g]] for g in options(kind) if g in chosen]
    if not said:
        return prompt
    return " ".join([prompt.rstrip(". ") + ".", *said, *([KEEP] if kind == "photo" else [])])
