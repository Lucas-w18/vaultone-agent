"""Claude and Codex on the phone page: pick a project, tick what they see, answer a question, look at the changes. With stand-in apps."""
import json

import pytest

from tests.test_cloud import apps, repo  # noqa: F401
from tests.test_gateway import project  # noqa: F401
from tests.test_gateway import server as _server  # noqa: F401
from tests.test_home_ui import crew, phone, shot  # noqa: F401


@pytest.fixture
def server(apps, _server):  # noqa: F811  the stand-ins are there before the gateway looks for apps
    return _server


def open_with(phone, crew, repo, name="Claude"):  # noqa: F811
    (repo / "private").mkdir()
    (repo / "private" / "plan.txt").write_text("mine")
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text=name).click()
    phone.locator("#room button", has_text="Pick a project").click()
    phone.locator("#viewer .row-btn").first.wait_for()
    phone.evaluate("(p) => pickFolder(p)", str(repo))
    phone.locator("#viewer button", has_text="Work in a project").click()
    phone.locator("#room button", has_text="a project").wait_for()


def test_a_chat_with_claude(phone, crew, repo):  # noqa: F811
    phone.goto(crew.origin)
    phone.locator("#home-list .person", has_text="Codex").wait_for()
    shot(phone, "cloud-1-list")
    open_with(phone, crew, repo)
    phone.locator("#room button", has_text="Sees the whole project").click()
    phone.locator(".tick", has_text="private").locator("input").uncheck()
    shot(phone, "cloud-2-see")
    phone.locator("#viewer-close").click()
    phone.locator("#room button", has_text="1 hidden").wait_for()
    shot(phone, "cloud-3-new")
    phone.locator("#text").fill("change it")
    phone.locator("#send").click()
    phone.locator(".msg.assistant").last.wait_for()
    phone.locator("#send:enabled").wait_for(state="attached")
    live, = [x for x in crew.gw._live.values() if x.cloud]
    assert live.session.model == "claude" and live.session.cloud["hide"] == [str(repo / "private")]
    assert live.session.cloud["permission"] == "edits"
    shot(phone, "cloud-4-chat")
    phone.locator("#talk-who").click()
    assert phone.locator("#profile .field", has_text="Answered by").locator("visible=true").count() == 1
    shot(phone, "cloud-5-page")
    phone.locator("#bypass", has_text="off").click()
    phone.locator("#bypass", has_text="on").wait_for()
    phone.locator("#mode-chat").click()
    phone.locator("#mode-chat.on").wait_for()
    assert live.session.cloud["permission"] == "full" and live.session.cloud["talk"] is True
    phone.reload()
    phone.locator("#room button", has_text="1 hidden").wait_for()
    assert phone.locator("#mode-chat.on").count() == 1


def test_the_changes_of_a_chat(phone, crew, repo, monkeypatch):  # noqa: F811
    from harness.gateway import cloud_chat
    open_with(phone, crew, repo, "Codex")
    live = crew.gw.create("codex", "agent", folder=str(repo))
    (repo / "a").write_text("after <b>\n")
    phone.evaluate("(id) => openSession(id)", live.session.id)
    phone.locator("#room button", has_text="Changes").click()
    phone.locator("#viewer .plus", has_text="after <b>").wait_for()
    shot(phone, "cloud-6-changes")
    assert "before" in phone.locator("#viewer .minus").inner_text()
    assert json.dumps(cloud_chat.folders(crew.gw, str(repo)))


def test_private_places_are_on_no_list(apps, project, repo):  # noqa: F811
    from pathlib import Path

    from harness.gateway import cloud_chat
    from harness.gateway.core import Gateway, GatewayError
    gw, home = Gateway(project), Path(project.home)
    (home / "cloud.json").write_text(json.dumps({"private": [str(repo / "secret")]}))
    (repo / "secret").mkdir()
    (repo / ".env").touch()
    row = cloud_chat.folders(gw, str(repo))
    assert "secret" not in str(row) and ".env" not in str(row) and [f["name"] for f in row["files"]] == ["a", "DELEGATION.md"]
    for private in (home, repo / "secret", home / "minds"):
        with pytest.raises(GatewayError):
            cloud_chat.folders(gw, str(private))
    assert home.name not in [f["name"] for f in cloud_chat.folders(gw, str(home.parent))["folders"]]
