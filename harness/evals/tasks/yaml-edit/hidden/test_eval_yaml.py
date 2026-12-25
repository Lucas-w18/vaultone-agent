from pathlib import Path

import yaml

TEXT = Path("services.yaml").read_text(encoding="utf-8")


def test_values():
    cfg = yaml.safe_load(TEXT)
    assert cfg["retry"] == {"limit": 5, "backoff_s": 30}
    assert list(cfg["services"]) == ["api", "worker", "mailer"]
    assert cfg["services"]["mailer"] == {"port": 2525, "health": "/ping", "replicas": 2}
    assert cfg["services"]["api"] == {"port": 8000, "health": "/health", "replicas": 4}


def test_comments_kept():
    for c in ("# services this node runs; restart the node after changing anything",
              "# attempts before a job is marked failed", "# the public shop API", "# background jobs"):
        assert c in TEXT
