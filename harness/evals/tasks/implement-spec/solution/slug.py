import re
import unicodedata


def slugify(text: str, max_len: int = 40) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if len(s) > max_len:
        cut = s.rfind("-", 0, max_len + 1)
        s = s[:cut] if cut > 0 else s[:max_len]
        s = s.strip("-")
    return s or "item"
