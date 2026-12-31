"""HTTP contracts across the gateway's route families, using a loopback server."""
import inspect
import json
import re
import time
from unittest.mock import Mock, call

from harness.gateway.server import GAME_CSP, MAX_BODY, ROUTES, _resolve
from tests.test_gateway import project, server  # noqa: F401 (fixtures)


def test_every_route_is_reachable_and_requires_authentication(server):
    for (method, pattern), endpoint in ROUTES.items():
        path = re.sub(r"<([^>]+)>", r"sample-\1", pattern)
        handler, args = _resolve(method, path)
        assert handler is endpoint, pattern
        inspect.signature(handler).bind(server, *args)
        response = server.req(method, path, headers={"Origin": server.origin})
        assert response.status == 401, pattern
        if method == "POST":
            assert server.authed(method, path, {}, **{"X-CSRF-Token": None}).status == 403, pattern


def test_request_checks_precede_dispatch(server):
    # Even an unknown route must follow the same checks in the same order.
    for path in ("/api/board", "/missing"):
        assert server.req("GET", path).status == 401
        assert server.req("HEAD", path).status == 401
        assert server.req("POST", path, {}, {"Host": "bad.invalid"}).status == 421
        assert server.req("POST", path, {}).status == 403
        assert server.req("POST", path, {}, {"Origin": server.origin}).status == 401
        assert server.authed("POST", path, **{"X-CSRF-Token": None}).status == 403
        assert server.authed("POST", path).status == 415
        assert server.authed("POST", path, []).status == 400
    assert server.authed("POST", "/missing", {}).status == 404
    assert server.req("POST", "/login", {"pad": "x" * MAX_BODY}).status == 413
    assert server.req("POST", "/api/studio/reel", {"pad": "x" * MAX_BODY}, {"Origin": server.origin}).status == 413      # no room for a stranger's video
    assert server.authed("POST", "/logout").status == 200
    assert server.req("GET", "/login").status == 401
    assert server.req("POST", "/login/", {}, {"Origin": server.origin}).status == 401
    assert server.req("POST", "/app.js", {}, {"Origin": server.origin}).status == 401
    assert server.req("GET", "/app.js", headers={"Host": "bad.invalid"}).status == 421


def test_json_routes_call_the_expected_gateway_method(server, monkeypatch):
    form = {"text": "hi", "approve": "true", "path": "notes.txt"}
    for path, method, args in [
        ("/api/agents", "agent_list", ()),
        ("/api/agents/a%20b/live", "agent_live", ("a b",)),
        ("/api/agents/a/file?path=notes%2Fone.txt", "agent_file", ("a", "notes/one.txt")),
        ("/api/digest", "digest", ()),
        ("/api/messages", "messages", ()),
        ("/api/board", "board", ()),
    ]:
        fn = Mock(return_value={"method": method})
        monkeypatch.setattr(server.gw, method, fn)
        assert json.loads(server.authed("GET", path).body) == fn.return_value
        fn.assert_called_once_with(*args)

    for path, method, args in [
        ("/api/agents/draft", "draft_agent", ("hi",)),
        ("/api/agents/a/file", "save_agent_file", ("a", "notes.txt", "hi")),
        ("/api/agents/a/message", "message_agent", ("a", form)),
        ("/api/messages/m%201", "answer_message", ("m%201", form)),
        ("/api/board", "board_add", (form,)),
        ("/api/board/T2/", "board_reopen", ("T2", form)),
        ("/api/approvals/42", "resolve", ("42", False, "", False)),
        ("/api/sessions/s/delete", "delete_session", ("s",)),
    ]:
        fn = Mock(return_value={"method": method})
        monkeypatch.setattr(server.gw, method, fn)
        assert json.loads(server.authed("POST", path, form).body) == fn.return_value
        fn.assert_called_once_with(*args)


def test_session_and_studio_actions(server, monkeypatch):
    live = object()
    monkeypatch.setattr(server.gw, "get", Mock(return_value=live))
    monkeypatch.setattr(server.gw, "describe", Mock(return_value={"session": "s"}))
    for field in ("mode", "model"):
        setter = Mock()
        monkeypatch.setattr(server.gw, "set_" + field, setter)
        r = server.authed("POST", "/api/sessions/s/" + field, {field: "new"})
        assert json.loads(r.body) == {"session": "s"}
        setter.assert_called_once_with(live, "new")
    form = {"images": ["YQ=="] * 4}
    send = Mock(return_value={"ok": True})
    monkeypatch.setattr(server.gw, "send", send)
    assert server.authed("POST", "/api/sessions/s/send", form).status == 200
    send.assert_called_once_with(live, "", images=form["images"], voice=False)
    for action in ("draft", "make", "make3d", "quick", "posted"):
        fn = Mock(return_value={"action": action})
        monkeypatch.setattr(server.gw, "studio_" + action, fn)
        path = "/api/studio/" + action
        assert server.authed("POST", path, form).status == 400
        assert json.loads(server.authed("POST", path, {}).body) == fn.return_value
        fn.assert_called_once_with({})
    assert server.authed("POST", "/api/studio/jobs", {}).status == 404


def test_media_paths_ranges_and_head(server, monkeypatch, tmp_path):
    file = tmp_path / "clip.mp4"
    file.write_bytes(b"123456")
    media = Mock(return_value=(str(file), "video/mp4"))
    monkeypatch.setattr(server.gw, "media_file", media)
    path = "/api/sessions/s/media/media/a%20b.mp4"
    r = server.authed("HEAD", path)
    assert r.status == 200 and r.body == b"" and r.getheader("Content-Length") == "6"
    r = server.authed("GET", path, Range="bytes=1-3")
    assert r.status == 206 and r.body == b"234" and r.getheader("Content-Range") == "bytes 1-3/6"
    assert server.authed("GET", "/api/sessions/s/media/a.mp4").status == 404
    assert media.call_args_list == [call("s", "media/a b.mp4")] * 2
    monkeypatch.setattr(server.gw, "game_file", media)
    play = f"/play/g/{server.auth.play_key('g')}/dir/clip.mp4"
    r = server.req("HEAD", play)
    assert r.status == 200 and r.getheader("Content-Security-Policy") == GAME_CSP
    media.assert_called_with("g", "dir/clip.mp4")


def test_what_the_owner_says_comes_back_as_text_and_is_not_sent(server, monkeypatch):
    import base64

    from harness import hear, paths
    heard = []
    monkeypatch.setattr(paths, "find_ffmpeg", lambda cfg=None: "ffmpeg")
    monkeypatch.setattr(hear, "dictation", lambda: "a folder")
    monkeypatch.setattr(hear, "dictated", lambda data, ffmpeg: heard.append(data) or "Post three a day.")
    recording = bytes(200_000)                                                                         # longer than a text message may be
    r = server.authed("POST", "/api/hear", {"audio": base64.b64encode(recording).decode()})
    assert r.status == 200 and json.loads(r.body) == {"text": "Post three a day."} and heard == [recording]
    assert server.authed("POST", "/api/hear", {"audio": "not base64!"}).status == 400
    monkeypatch.setattr(hear, "dictation", lambda: "")
    assert server.authed("POST", "/api/hear", {"audio": "AAAA"}).status == 503


def test_the_app_answers_to_its_own_name_over_https_and_to_no_other():
    from harness.gateway.security import allowed_hosts
    assert allowed_hosts(["127.0.0.1"], 8765, ["PC.example"]) == {"127.0.0.1:8765", "localhost:8765", "pc.example:8765", "pc.example"}


def test_a_crash_or_a_busy_card_is_answered_and_half_an_emoji_is_text(server, monkeypatch, capsys):
    heard = []

    def board(self, data):
        heard.append(data["text"])
        if data["text"] == "busy":
            raise TimeoutError
        return {"ok": 1} if len(heard) < 2 else {}["gone"]
    monkeypatch.setattr(type(server.gw), "board_add", board)
    assert server.authed("POST", "/api/board", {"text": "hi \ud83d"}).status == 200 and heard[0].encode("utf-8")
    assert server.authed("POST", "/api/board", {"text": "x"}).status == 500 and "KeyError" in capsys.readouterr().err
    assert server.authed("POST", "/api/board", {"text": "busy"}).status == 503


def test_a_wrong_kind_of_value_is_the_senders_mistake(server):
    # 20,000 calls with nonsense in every field (12-30): these crashed instead of answering
    for path, form in [("/api/sessions", {"model": ["x"]}), ("/api/sessions", {"mode": {"a": 1}}), ("/api/studio/plan", {"to": 5}), ("/api/studio/brief", {"idea": "a cat", "medium": ["x"]}),
                       ("/api/studio/reel", {"prompt": "a cat", "url": "https://www.instagram.com/reel/x/", "medium": {"a": 1}}), ("/api/studio/again", {"job": ["x"]})]:
        assert 400 <= server.authed("POST", path, form).status < 500, path


def test_training_accepts_thirty_uploads(server, monkeypatch):
    train = Mock(return_value={"queued": True})
    monkeypatch.setattr(server.gw, "studio_train", train)
    for n in (4, 30, 31):
        form = {"images": ["YQ=="] * n}
        assert server.authed("POST", "/api/studio/train", form).status == (200 if n <= 30 else 400)
    assert train.call_count == 2


def test_the_page_comes_packed_and_whole(server):
    import gzip
    plain, packed = server.authed("GET", "/app.js"), server.authed("GET", "/app.js", **{"Accept-Encoding": "gzip"})
    assert packed.headers["Content-Encoding"] == "gzip" and gzip.decompress(packed.body) == plain.body
    assert len(packed.body) < len(plain.body) / 2 and "Content-Encoding" not in plain.headers


def test_a_program_that_is_off_does_not_hold_up_the_system_page(tmp_path):
    from harness.gateway import dashboard
    t = time.perf_counter()
    s = dashboard.system(str(tmp_path), *(f"http://127.0.0.1:{p}" for p in (9, 10, 11)))        # nobody listens there
    assert time.perf_counter() - t < 1.8 and s["comfyui"] is False and s["engine"] is False
