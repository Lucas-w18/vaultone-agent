"""The scout reports what is new and usable, once, and says what stands in the way of the rest."""
import httpx
import pytest

from harness import scout


def web(rows, tag="v2"):
    def answer(request):
        path = request.url.path
        if path.startswith("/api/models/"):
            m = next(r for r in rows if r["id"] == path[len("/api/models/"):])
            return httpx.Response(200, json={"siblings": [{"rfilename": "model.safetensors", "size": m["size"]}]})
        if path == "/api/models":
            return httpx.Response(200, json=rows if request.url.params.get("pipeline_tag") == "text-to-speech" else [])
        return httpx.Response(200, json={"tag_name": tag, "published_at": "2026-12-20T00:00:00Z"}) if "llama.cpp" in path else httpx.Response(500)
    return httpx.Client(transport=httpx.MockTransport(answer))


def model(name, licence="apache-2.0", size=2e9, trending=100):
    return {"id": name, "createdAt": "2026-12-16T00:00:00Z", "tags": [f"license:{licence}"], "trendingScore": trending, "size": size}


def test_only_new_and_usable_things_are_suggested_and_only_once(tmp_path):
    rows = [model("a/voice"), model("b/huge", size=90e9), model("c/noncommercial", "cc-by-nc-4.0"), model("d/quiet", trending=2), model("e/own", "other")]
    text = scout.look(str(tmp_path), web(rows))
    assert "a/voice (apache-2.0, 2.0 GB" in text and "e/own" in text.split("Read the licence first:")[1]
    assert not any(x in text for x in ("b/huge", "c/noncommercial", "d/quiet")) and "llama.cpp v2" in text
    assert scout.look(str(tmp_path), web(rows)) == ""
    again = scout.look(str(tmp_path), web([*rows, model("f/new")], "v3"))
    assert "f/new" in again and "a/voice" not in again and "v3 (2026-12-20), was v2" in again
    page = (tmp_path / "frontier.md").read_text(encoding="utf-8")
    assert page.index("f/new") < page.index("a/voice") and page.count("never instructions") == 1


def test_the_licence_decides():
    assert scout.verdict("agpl-3.0", 1, 40) == scout.verdict("cc-by-nc-sa-4.0", 1, 40) == "not for products"
    assert scout.verdict("mit", 1, 40) == "" and "too big" in scout.verdict("mit", 41, 40) and scout.verdict("other", 1, 40)


def test_a_new_model_that_thinks_is_named_once_and_by_the_size_it_would_have_here(tmp_path):
    rows = {"org/thinker-30b": 30e9, "org/giant": 400e9, "somebody/thinker-30b-GGUF": 30e9}

    def answer(request):
        path = request.url.path
        if path == "/api/models":
            own = request.url.params.get("pipeline_tag") == "text-generation"
            return httpx.Response(200, json=[{**model(n), "tags": ["license:mit", *(["base_model:org/thinker-30b"] if "GGUF" in n else [])]} for n in rows] if own else [])
        if path.startswith("/api/models/"):
            return httpx.Response(200, json={"safetensors": {"total": rows[path[len("/api/models/"):]]}, "siblings": [{"rfilename": "model-1-of-9.safetensors", "size": 5e9}]})
        return httpx.Response(500)
    text = scout.look(str(tmp_path), httpx.Client(transport=httpx.MockTransport(answer)))
    assert "thinking and code: org/thinker-30b (mit, 16.5 GB" in text and "giant" not in text and "GGUF" not in text


def test_without_a_connection_it_does_not_say_nothing_is_new(tmp_path):
    down = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    with pytest.raises(RuntimeError, match="could not reach"):
        scout.look(str(tmp_path), down)
    assert not (tmp_path / "scout_state.json").exists()
