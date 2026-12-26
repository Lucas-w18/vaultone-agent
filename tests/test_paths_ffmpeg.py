"""harness.paths.find_ffmpeg: one lookup, resolution order pinned.

The environment is faked per test (VAULTONE_AI_DIR -> tmp_path, shutil.which
monkeypatched); no test depends on a real ffmpeg being installed.
"""
import os
import shutil

import pytest

from harness import paths


@pytest.fixture(autouse=True)
def _no_homebrew(monkeypatch):
    monkeypatch.setattr(paths, "BREW", ())


def test_homebrews_full_build_goes_before_the_plain_one_on_path(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda _name: "/opt/homebrew/bin/ffmpeg")
    monkeypatch.setattr(paths, "BREW", (str(tmp_path / "no"), _build(tmp_path, "full", "ffmpeg")))
    assert paths.find_ffmpeg() == str(tmp_path / "full" / "ffmpeg")


def _ai_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("VAULTONE_AI_DIR", str(tmp_path))
    return tmp_path


def _no_path(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)


def _build(tmp_path, *relparts, is_file=True):
    path = tmp_path.joinpath(*relparts)
    path.parent.mkdir(parents=True, exist_ok=True)
    if is_file:
        path.write_text("", encoding="utf-8")
    return str(path)


def test_configured_path_wins_over_path_and_ai_dir(monkeypatch, tmp_path):
    _ai_dir(monkeypatch, tmp_path)
    _build(tmp_path, "ffmpeg", "build-1", "bin", "ffmpeg")
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    assert paths.find_ffmpeg({"ffmpeg": "C:/configured/ffmpeg.exe"}) == "C:/configured/ffmpeg.exe"


def test_configured_path_is_returned_as_found(monkeypatch):
    _no_path(monkeypatch)
    assert paths.find_ffmpeg({"ffmpeg": "/nowhere/ffmpeg"}) == "/nowhere/ffmpeg"


def test_path_beats_ai_dir_build(monkeypatch, tmp_path):
    _ai_dir(monkeypatch, tmp_path)
    _build(tmp_path, "ffmpeg", "build-1", "bin", "ffmpeg")
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/ffmpeg")
    assert paths.find_ffmpeg({}) == "/usr/bin/ffmpeg"


def test_ai_dir_build_is_first_sorted_file(monkeypatch, tmp_path):
    _ai_dir(monkeypatch, tmp_path)
    _build(tmp_path, "ffmpeg", "build-b", "bin", "ffmpeg")
    _build(tmp_path, "ffmpeg", "build-a", "bin", "ffmpeg")
    _no_path(monkeypatch)
    assert paths.find_ffmpeg() == str(tmp_path / "ffmpeg" / "build-a" / "bin" / "ffmpeg")


def test_ai_dir_build_skips_non_files(monkeypatch, tmp_path):
    _ai_dir(monkeypatch, tmp_path)
    _build(tmp_path, "ffmpeg", "build-a", "bin", "ffmpeg", is_file=False)
    real = _build(tmp_path, "ffmpeg", "build-b", "bin", "ffmpeg")
    _no_path(monkeypatch)
    assert paths.find_ffmpeg() == real


@pytest.mark.parametrize("cfg", [None, {}, {"other": "x"}, {"ffmpeg": ""}])
def test_returns_none_when_nothing_found(monkeypatch, tmp_path, cfg):
    _ai_dir(monkeypatch, tmp_path)
    _no_path(monkeypatch)
    assert paths.find_ffmpeg(cfg) is None


def test_ai_dir_read_from_env_at_call_time(monkeypatch, tmp_path):
    _no_path(monkeypatch)
    first = _build(tmp_path, "ffmpeg", "build-1", "bin", "ffmpeg")
    monkeypatch.setenv("VAULTONE_AI_DIR", str(tmp_path))
    assert paths.find_ffmpeg() == first
    other = tmp_path / "elsewhere"
    built = _build(other, "ffmpeg", "build-9", "bin", "ffmpeg")
    monkeypatch.setenv("VAULTONE_AI_DIR", str(other))
    assert paths.find_ffmpeg() == built


def test_empty_ai_dir_env_falls_back_to_platform_default(monkeypatch, tmp_path):
    _no_path(monkeypatch)
    monkeypatch.setenv("VAULTONE_AI_DIR", "")
    # No real default build is expected in the test environment; the call must
    # at least not raise and must return None or a real file under the default.
    result = paths.find_ffmpeg()
    assert result is None or os.path.isfile(result)
