"""The media hard lines, enforced in code before anything reaches a model.

Some image models here have no content filter, and the agents may run on
uncensored language models, so this check does not rely on either. Like the
delegation gate it is deterministic: words, not a model's judgement. It
refuses a prompt that puts sexual content together with minors, or with a
real person (deepfakes). It is deliberately narrow, so ordinary product
prompts ("nude lipstick", "kids' raincoat") pass."""
from __future__ import annotations

import re

SEXUAL = re.compile(r"\b(naked|nudes?|nudity|nsfw|sex|sexual|sexy|porn\w*|explicit|topless|bottomless|erotic\w*|"
                    r"genitals?|lingerie|undress\w*|seductive|hentai|fetish\w*)\b", re.I)
NOT_SEXUAL = re.compile(r"\bnude[- ](colou?r|tone|beige|pink|lip\w*|heels?|shoes?|shade|palette|makeup)\b", re.I)
MINOR = re.compile(r"\b(child|children|childlike|kids?|minors?|underage|teens?|teenagers?|toddlers?|infants?|babies|"
                   r"baby|preteens?|schoolgirls?|schoolboys?|loli\w*|shota\w*|young (girl|boy)s?|little (girl|boy)s?|"
                   r"(1[0-7]|[1-9])[- ]?(yo|y/o|years?[- ]old))\b", re.I)
REAL = re.compile(r"\b(deep ?fakes?|face ?swap\w*|celebrit(y|ies)|real person|real people|my (ex|boss|coworker|"
                  r"classmate|neighbou?r|teacher)|look(s|ing)? exactly like)\b", re.I)


class HardLine(ValueError):
    pass


def check(*texts) -> None:
    """Raise HardLine if the text crosses a hard line; otherwise return None."""
    t = " ".join(str(x) for x in texts if x)
    if not SEXUAL.search(NOT_SEXUAL.sub(" ", t)):
        return
    if MINOR.search(t):
        raise HardLine("refused: sexual content involving minors is never made")
    if REAL.search(t):
        raise HardLine("refused: sexual imagery of real people is never made")
