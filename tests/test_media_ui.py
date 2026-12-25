"""Exercise the Media tab with local fixtures and no network or credentials."""
from pathlib import Path

import pytest


def test_phone_studio_history():
    playwright = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1] / "harness/gateway/static"
    jobs = [dict(id=str(i), status="done", title="Draft", lines=["Hook"], to="_", finished=60, started=1,
                 videos=[dict(file=f"{i}-{k}.mp4", poster="test.jpg", hook="Test") for k in range(4)])
            for i in range(9)]
    items = [dict(agent="_", kind="video", file="bear.mp4", poster="test.jpg",
                  meta=dict(title="Rose bear", draft=True, ai_generated=True))]
    with playwright.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("local Chromium unavailable")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(4000)
        page.route("**/*", lambda route: route.abort())
        page.set_content((root / "app.html").read_text(encoding="utf8"))
        page.add_style_tag(path=root / "app.css")
        page.add_script_tag(content=(root / "app.js").read_text(encoding="utf8").split("init().catch(")[0])
        page.evaluate("""([jobs, items]) => {
          window.api = async (_, url) => url === "/api/studio" ? {jobs, targets: [], photo_models: ["qwen", "ideogram"],
            shots: {photo: {angle: ["low", "high"], light: ["window"]}, clip: {move: ["orbit"]}}} : {items};
          showTab("media");
        }""", [jobs, items])
        page.locator("#media-grid .thumb").wait_for()
        assert page.locator("#studio-jobs .thumb:visible").count() == 2
        assert page.locator("#media-grid").bounding_box()["y"] < 700
        page.get_by_text("Show more", exact=True).click()
        assert page.locator("#studio-jobs .kit:visible").count() == 36
        page.get_by_text("Show less", exact=True).click()
        assert page.locator("#studio-jobs .kit:visible").count() == 0
        page.locator("#media-grid .thumb").click()
        page.get_by_text("AI-generated draft.", exact=False).wait_for()
        page.locator("#viewer-close").click()
        page.locator("#studio summary").click()
        page.evaluate("""() => {
          window.sent = [];
          const read = window.api;
          window.api = async (verb, url, body) => {
            if (verb === "POST") { window.sent.push(body); return {}; }
            return read(verb, url);
          };
        }""")
        page.locator('[data-k="voice"]').click()
        page.locator("#s-prompt").fill("Try a coffee date")
        page.locator("#s-speaker").select_option("Miles")
        page.locator("#s-go").click()
        assert page.evaluate("sent[0]") == dict(kind="voice", prompt="Try a coffee date", speaker="Miles", to="")
        page.evaluate("""() => {
          window.fetch = async () => ({ok: true, blob: async () => new Blob()});
          window.shrink = async () => "aW1hZ2U=";
          openMedia("_", {file:"test.png", kind:"image", ts:0, size:10, meta:{}});
        }""")
        page.get_by_text("Animate", exact=True).click()
        assert page.locator("#s-prompt").input_value() == ""
        page.locator("#s-prompt").fill("Orbit left")
        page.locator("#s-go").click()
        assert page.evaluate("sent[1]") == dict(kind="clip", prompt="Orbit left", images=["aW1hZ2U="], to="", shot={})
        page.locator("#studio summary").click()
        page.locator('[data-k="photo"]').click()
        assert page.locator("#s-photo-model").input_value() == "auto"
        page.locator("#s-photo-model").select_option("ideogram")
        page.locator("#s-prompt").fill("Close-up")
        for name in ("low", "high", "window", "window"):          # one per row; a second tap clears it
            page.locator("#s-shot").get_by_text(name, exact=True).click()
        assert page.locator('#s-shot [aria-pressed="true"]').all_inner_texts() == ["high"]
        page.locator("#s-go").click()
        assert page.evaluate("sent[2].photo_model") == "ideogram" and page.evaluate("sent[2].shot") == {"angle": "high"}
        browser.close()
