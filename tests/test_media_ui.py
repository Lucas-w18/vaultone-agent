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
          window.api = async (_, url) => url === "/api/studio" ? {jobs, targets: []} : {items};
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
        browser.close()
