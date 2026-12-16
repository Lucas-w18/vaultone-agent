"""A product page link -> its photos, name, price and description, so an ad can start from a store link.

Reads, in order: the page's schema.org Product data (JSON-LD, which most stores publish: Shopify, Amazon,
AliExpress, Alibaba, WooCommerce), its Open Graph tags, Alibaba's gallery data, then large product-looking
images. Fetched with the same public-address checks as web_fetch.
"""
from __future__ import annotations

import html as _html
import json
import re
from urllib.parse import urljoin

IMG = re.compile(r"\.(?:jpe?g|png|webp)(?:[?#]|$)", re.I)


def _ld_products(text: str) -> list[dict]:
    out = []
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', text, re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop(0)
            if isinstance(d, dict):
                t = d.get("@type")
                if t == "Product" or (isinstance(t, list) and "Product" in t):
                    out.append(d)
                stack += [v for k, v in d.items() if k in ("@graph", "mainEntity", "itemListElement")]
            elif isinstance(d, list):
                stack += d
    return out


def _meta(text: str, name: str) -> str:
    m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']+)', text, re.I) \
        or re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\']{re.escape(name)}["\']',
                     text, re.I)
    return _html.unescape(m.group(1)).strip() if m else ""


def _imgs(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return _imgs(v.get("url") or v.get("contentUrl") or "")
    if isinstance(v, list):
        return [u for x in v for u in _imgs(x)]
    return []


def read(text: str, url: str) -> dict:
    """{title, price, description, images} from a product page's HTML."""
    title = price = desc = ""
    images: list[str] = []
    for p in _ld_products(text):
        title = title or str(p.get("name") or "")
        desc = desc or str(p.get("description") or "")
        images += _imgs(p.get("image"))
        offers = p.get("offers")
        offers = offers[0] if isinstance(offers, list) and offers else offers
        if isinstance(offers, dict) and not price:
            amount = offers.get("price") or offers.get("lowPrice")
            if amount:
                price = f"{offers.get('priceCurrency', '')} {amount}".strip().replace("USD ", "$")
    title = title or _meta(text, "og:title")
    desc = desc or _meta(text, "og:description") or _meta(text, "description")
    price = price or _meta(text, "product:price:amount")
    images += [_meta(text, "og:image"), _meta(text, "twitter:image")]
    m = re.search(r'"mediaItems"\s*:\s*(\[.*?\])\s*,\s*"', text, re.S)          # Alibaba's gallery
    if m:
        images += re.findall(r'"big"\s*:\s*"([^"]+)"', m.group(1))
    if len([i for i in images if i]) < 2:      # last resort: big images on store CDNs
        images += re.findall(r'(?:https?:)?//[^"\'\s<>]*(?:alicdn\.com/kf|cdn\.shopify\.com/s/files|'
                             r'm\.media-amazon\.com/images/I)/[^"\'\s<>]+', text)
    seen, clean = set(), []
    for u in images:
        u = urljoin(url, _html.unescape(u.strip())) if u else ""
        u = re.sub(r"_\d+x\d+\.(?:jpg|png|webp)$", "", u)                    # Alibaba thumbnails -> full size
        if u.startswith("http") and IMG.search(u) and u not in seen:
            seen.add(u)
            clean.append(u)
    title = re.sub(r"\s*-\s*Buy .*$|\s*[|-]\s*(?:Amazon\.com|Alibaba\.com|AliExpress).*$", "", _html.unescape(title))
    return {"title": title.strip()[:120], "price": price, "description": re.sub(r"\s+", " ", desc).strip()[:500],
            "images": clean}


def fetch(url: str, max_photos: int = 3) -> dict:
    """read() of a live page, plus the first max_photos photos that download as real images (bytes)."""
    import httpx

    from . import web
    with httpx.Client(timeout=30, headers={"User-Agent": web.UA}, follow_redirects=False) as h:
        r = web._get(h, url)
        if r.status_code >= 400:
            raise ValueError(f"{url[:80]}: the page answered HTTP {r.status_code}")
        info = read(r.text, str(r.url))
        photos = []
        for u in info["images"]:
            if len(photos) >= max_photos:
                break
            try:
                p = web._get(h, u)
            except Exception:  # noqa: BLE001 - a dead image link: try the next one
                continue
            if p.status_code < 400 and p.headers.get("content-type", "").startswith("image/") and len(p.content) > 8000:
                photos.append(p.content)
    if not photos:
        raise ValueError(f"{url[:80]}: no product photos found on that page; paste a direct image link instead")
    return {**info, "photos": photos}
