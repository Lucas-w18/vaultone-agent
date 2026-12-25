

def test_init_without_templates_says_how_to_install(tmp_path):
    import pytest

    from harness.init import init_home
    with pytest.raises(SystemExit, match="pip install -e"):
        init_home(str(tmp_path / "home"), templates=str(tmp_path / "none"))
