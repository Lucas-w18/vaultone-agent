"""The phone in a lift, the computer restarting: nothing on the screen may stay stuck."""
import pytest

from tests.test_gateway import project, server  # noqa: F401
from tests.test_home_ui import crew, phone  # noqa: F401


def _quiet(page):
    page.wrong[:] = [w for w in page.wrong if "Failed to load resource" not in w and "ERR_" not in w and "EventSource" not in w]


def test_a_chat_comes_back_after_an_error_page(phone, crew):  # noqa: F811
    down, asked = [True], []

    def events(route):
        asked.append(1)
        route.fulfill(status=502, body="bad gateway") if down[0] else route.continue_()
    phone.route("**/events?*", events)
    phone.goto(crew.origin)
    phone.wait_for_timeout(400)
    sid = phone.evaluate("async () => { const s = await api('POST', '/api/sessions', {}); await openSession(s.id, null); return s.id; }")
    phone.wait_for_function("() => es.readyState === 2")
    down[0] = False
    phone.wait_for_function("() => es.readyState === 1", timeout=9000)
    assert phone.evaluate("() => sid") == sid and len(asked) == 2
    _quiet(phone)


def test_a_button_can_be_tapped_again_when_the_connection_was_gone(phone, crew):  # noqa: F811
    phone.goto(crew.origin)
    phone.wait_for_timeout(400)
    phone.route("**/api/agents/income/run", lambda r: r.abort())
    phone.evaluate("() => { const b = btn('Run now', 'x', (b) => runNow('income', b)); b.id = 'again'; document.body.append(b); b.click(); }")
    phone.wait_for_selector(".toast")
    assert "No connection to your computer" in phone.inner_text(".toast")
    assert phone.evaluate("() => [again.disabled, again.textContent]") == [False, "Run now"]
    _quiet(phone)


@pytest.mark.parametrize("first", ["state", "contacts"])
def test_the_app_works_when_its_first_question_got_lost(phone, crew, first):  # noqa: F811
    """It looked whole, and Send did nothing until a reload."""
    lost = []

    def once(route):
        lost.append(1)
        route.abort() if len(lost) == 1 else route.fallback()
    phone.route(f"**/api/{first}", once)
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text="VaultOne").click()
    phone.locator("#text").fill("hello")
    phone.locator("#send").click()
    phone.locator(".msg.user", has_text="hello").wait_for()
    phone.wait_for_function("() => models.length > 0")
    assert len(lost) > 1
    _quiet(phone)
