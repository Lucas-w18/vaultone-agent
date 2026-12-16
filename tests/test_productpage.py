"""A pasted store or supplier link gives the ad its photos and product details."""
from harness import productpage
from harness.gateway import studio

PAGE = """<html><head><meta property="og:title" content="Rose Bear - Buy Product on Alibaba.com">
<script type="application/ld+json">[{"@context": "https://schema.org/", "@type": "Product", "name": "Rose Bear Gift Box",
 "description": "A 25 cm bear made of preserved roses.", "image": ["https://img.example.com/a.jpg",
 {"@type": "ImageObject", "url": "/b.png"}], "offers": {"@type": "Offer", "price": "24.99", "priceCurrency": "USD"}}]
</script></head><body>"mediaItems":[{"imageUrl":{"big":"https://sc04.alicdn.com/kf/Hc.jpg"}}], "x":1</body></html>"""


def test_a_product_page_gives_its_name_price_description_and_gallery():
    r = productpage.read(PAGE, "https://shop.example.com/p/1")
    assert r["title"] == "Rose Bear Gift Box" and r["price"] == "$24.99"
    assert r["description"].startswith("A 25 cm bear")
    assert r["images"] == ["https://img.example.com/a.jpg", "https://shop.example.com/b.png",
                           "https://sc04.alicdn.com/kf/Hc.jpg"]


def test_a_supplier_link_fills_the_form_but_never_the_wholesale_price(monkeypatch):
    monkeypatch.setattr(studio, "_fetch", lambda u: (_ for _ in ()).throw(studio.StudioError("not an image")))
    monkeypatch.setattr(productpage, "fetch", lambda u: {"title": "Rose Bear", "price": "$2", "description": "Roses.",
                                                         "photos": [b"1", b"2", b"3", b"4"]})
    form = {"image_urls": "https://www.alibaba.com/x/abc"}
    assert studio._photos(form) == [b"1", b"2", b"3"]
    assert form["title"] == "Rose Bear" and form["about"] == "Roses." and not form.get("price")
    assert form["source"] == "https://www.alibaba.com/x/abc"
