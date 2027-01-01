import httpx

from harness import doctor

MODELS = """default: local
models:
  local: {provider: llamacpp, model: muse, base_url: "http://localhost:8080/v1"}
  other: {provider: llamacpp, model: qwen, base_url: "http://localhost:8080/v1"}
  cloud: {provider: anthropic, model: claude-x, base_url: "https://api.anthropic.com", api_key_env: DOCTOR_TEST_KEY}
  off: {provider: ollama, model: gone, base_url: "http://localhost:11434", enabled: false}
"""


def http(served=None, down=False):
    def handler(req):
        if down:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"data": [{"id": m} for m in served or []]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def by_name(checks):
    return {c.name: c for c in checks}


def test_models_servers_and_keys(tmp_path, monkeypatch):
    p = tmp_path / "models.yaml"
    p.write_text(MODELS)
    monkeypatch.setenv("DOCTOR_TEST_KEY", "x")
    c = by_name(doctor._models(str(p), http(["muse", "qwen"])))
    assert c["models.yaml"].status == doctor.OK and "3 enabled" in c["models.yaml"].detail
    assert c["key DOCTOR_TEST_KEY"].status == doctor.OK
    assert c["server http://localhost:8080/v1"].status == doctor.OK
    assert not any("11434" in n for n in c)                     # disabled models are not checked


def test_a_missing_key_or_a_dead_default_server_fails(tmp_path, monkeypatch):
    p = tmp_path / "models.yaml"
    p.write_text(MODELS)
    monkeypatch.delenv("DOCTOR_TEST_KEY", raising=False)
    c = by_name(doctor._models(str(p), http(down=True)))
    assert c["key DOCTOR_TEST_KEY"].status == doctor.FAIL and "x" not in c["key DOCTOR_TEST_KEY"].detail
    assert c["server http://localhost:8080/v1"].status == doctor.FAIL


def test_a_model_the_server_does_not_serve_is_named(tmp_path):
    p = tmp_path / "models.yaml"
    p.write_text(MODELS.replace("api_key_env: DOCTOR_TEST_KEY", "enabled: false"))
    c = by_name(doctor._models(str(p), http(["muse"])))["server http://localhost:8080/v1"]
    assert c.status == doctor.WARN and "qwen" in c.detail and c.fix


def test_app_only_setup_has_no_failed_model_server(tmp_path, monkeypatch):
    from harness import setup

    for app in ("Codex", "Claude Code"):
        monkeypatch.setattr(setup, "_apps", lambda app=app: [app])
        home = str(tmp_path / app)
        assert setup.setup(home, {}, lambda _: "") == 0
        checks = doctor._models(str(tmp_path / app / "models.yaml"), http(down=True))
        assert [c.status for c in checks] == [doctor.OK]
        assert app in checks[0].detail


def test_home_and_permissions(tmp_path):
    assert doctor._home(str(tmp_path / "nope"))[0].status == doctor.FAIL
    (tmp_path / "SOUL.md").write_text("x")
    assert doctor._home(str(tmp_path))[0].status == doctor.WARN
    assert doctor._rules(str(tmp_path))[0].status == doctor.FAIL
    (tmp_path / "DELEGATION.md").write_text("## Do\n- read_file: **\n## Never\n- bash: rm *\n")
    assert doctor._rules(str(tmp_path))[0].detail == "2 rules: 1 do, 0 ask, 1 never"


def test_a_check_that_crashes_is_reported_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "_gpu", lambda: 1 / 0)
    (tmp_path / "models.yaml").write_text(MODELS)
    checks = doctor.run(str(tmp_path), str(tmp_path / "models.yaml"), http=http(down=True))
    gpu = by_name(checks)["GPU"]
    assert gpu.status == doctor.FAIL and "ZeroDivisionError" in gpu.detail


def test_a_server_that_forgets_conversations_is_pointed_out(tmp_path):
    p = tmp_path / "models.yaml"
    p.write_text(MODELS)
    for args, status in ((["llama-server", "--jinja"], doctor.WARN), (["llama-server", "--cache-disk", "x"], doctor.OK)):
        web = httpx.Client(transport=httpx.MockTransport(lambda req, args=args: httpx.Response(200, json={"data": [
            {"id": m, "status": {"value": "unloaded", "args": args}} for m in ("muse", "qwen")]})))
        assert by_name(doctor._models(str(p), web))["server http://localhost:8080/v1"].status == status
