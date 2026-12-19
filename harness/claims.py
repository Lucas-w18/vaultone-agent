"""Spoken claims the product details don't back (TASKS R3).

The rose bear ad's scenes described foam roses while the voice said real flowers. A buyer who gets foam feels
lied to, and platforms pull ads for it. Before the voice is made, compare what the lines claim about material
and build with what the product details say (title, description, scenes) and flag each claim that the details
contradict, or that they never mention."""
from __future__ import annotations

import re

# (what it is, a claim in the script, a detail that contradicts it)
CLAIMS = [
    ("real flowers", r"\b(real|fresh|natural|live|preserved|genuine)\s+(roses?|flowers?|petals?|blooms?)\b",
     r"\b(foam|artificial|fake|faux|synthetic|silk|plastic|pe)\b"),
    ("leather", r"\b(genuine|real|full[- ]grain|top[- ]grain)?\s*leather\b",
     r"\b(faux|pu|vegan|synthetic|imitation|artificial)\s*leather\b|\bpu\b|\bleatherette\b"),
    ("solid wood", r"\b(solid|real|natural)\s+wood\b|\bwooden\b|\bhardwood\b",
     r"\b(mdf|plastic|particle ?board|faux wood|wood[- ]grain|wood[- ]effect|wood[- ]look)\b"),
    ("precious metal", r"\b(solid|real|pure)\s+(gold|silver)\b|\b(10|14|18|24)k\b|\bsterling\b",
     r"\b(plated|gold[- ]tone|silver[- ]tone|alloy|stainless|brass|copper|zinc)\b"),
    ("natural fibre", r"\b(100\s*%\s*)?(cotton|wool|cashmere|linen|merino)\b",
     r"\b(polyester|acrylic|nylon|spandex|synthetic|microfiber|microfibre)\b"),
    ("waterproof", r"\bwaterproof\b", r"\bwater[- ]resistant\b|\bsplash[- ]proof\b|\bnot waterproof\b"),
    ("handmade", r"\bhand[- ]?made\b|\bhandcrafted\b", r"\b(machine[- ]made|mass[- ]produced)\b"),
]


def check(spoken: list[str], details: list[str]) -> list[str]:
    """One plain sentence per claim that the details contradict or never mention."""
    said = " ".join(s for s in spoken if s).lower()
    known = " ".join(d for d in details if d).lower()
    out = []
    for what, claim, against in CLAIMS:
        m = re.search(claim, said)
        if not m:
            continue
        phrase = m.group(0).strip()
        bad = re.search(against, known)
        if bad:
            out.append(f'The voice says "{phrase}" but the product details say "{bad.group(0)}". '
                       f"Change the line or check the product.")
        elif known.strip() and not re.search(claim, known):
            out.append(f'The voice says "{phrase}" ({what}), which the product details never mention. '
                       f"Keep it only if it's true.")
    return out
