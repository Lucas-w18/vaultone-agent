from pathlib import Path

from harness import memory_files as mf
from harness.models.types import Response


class Summarizer:
    def __init__(self, *texts, error=None):
        self.texts = list(texts or ["- 12-01: chose the name Wren\n- tried rivers, liked them"])
        self.error, self.seen = error, []

    def complete(self, messages, tools=None):
        self.seen.append(messages[-1]["content"])
        return Response(text=self.texts.pop(0) if len(self.texts) > 1 else self.texts[0], error=self.error)


def journal(n: int) -> str:
    return "".join(f"## 12-{i:02d}\nentry {i}: " + "words " * 120 + "\n\n" for i in range(1, n + 1))


def test_budget_grows_with_the_context():
    assert mf.budget(None, 2) == mf.MIN_FILE_CHARS
    assert mf.budget(8192, 2) == mf.MIN_FILE_CHARS
    assert mf.budget(65536, 2) == 26214


def test_view_keeps_the_start_and_the_newest_end():
    text = "# Who I am\nMy name is Wren.\n" + "middle line\n" * 2000 + "newest line\n"
    shown = mf.view(text, 3000)
    assert len(shown) < 3200
    assert shown.startswith("# Who I am\nMy name is Wren.") and shown.rstrip().endswith("newest line")
    assert "chars not shown here" in shown
    assert mf.view("short", 3000) == "short"


def test_only_journals_and_logs_are_condensed():
    assert mf.is_journal("journal.md") and mf.is_journal("income/journal.md") and mf.is_journal("run-log.md")
    assert not mf.is_journal("self.md") and not mf.is_journal("STATE.md") and not mf.is_journal("catalog.md")


def test_condense_archives_every_old_entry_and_keeps_the_recent_ones(tmp_path):
    p = tmp_path / "journal.md"
    text = journal(60)
    p.write_text(text, encoding="utf-8")
    note = mf.condense(str(p), Summarizer())
    out = p.read_text(encoding="utf-8")
    archive = (tmp_path / "journal.archive.md").read_text(encoding="utf-8")
    assert note and "journal.archive.md" in note
    assert out.startswith(mf.CONDENSED) and "chose the name Wren" in out
    assert "## 12-60\nentry 60" in out and len(out) < mf.CONDENSE_AT
    recent = out[out.index("## 12-"):]
    assert archive + recent == text                       # nothing lost, nothing doubled, no entry cut


def test_condensing_again_merges_the_old_notes_and_archives_only_entries(tmp_path):
    p = tmp_path / "journal.md"
    p.write_text(journal(60), encoding="utf-8")
    mf.condense(str(p), Summarizer())
    p.write_text(p.read_text(encoding="utf-8") + journal(120)[len(journal(60)):], encoding="utf-8")
    s = Summarizer("- merged notes")
    assert mf.condense(str(p), s)
    assert "condensed from even older entries" in s.seen[0] and "chose the name Wren" in s.seen[0]
    archive = (tmp_path / "journal.archive.md").read_text(encoding="utf-8")
    assert mf.CONDENSED not in archive and archive.count("## 12-01\n") == 1
    assert p.read_text(encoding="utf-8").count(mf.CONDENSED) == 1


def test_a_failed_summary_changes_nothing(tmp_path):
    p = tmp_path / "journal.md"
    text = journal(60)
    p.write_text(text, encoding="utf-8")
    for bad in (Summarizer(error="HTTP 500"), Summarizer(""), Summarizer("x" * 9000)):
        assert "not condensed" in mf.condense(str(p), bad)
    assert p.read_text(encoding="utf-8") == text and not (tmp_path / "journal.archive.md").exists()


def test_cut_summary_leaves_journal_intact(tmp_path):
    p = tmp_path / "journal.md"
    p.write_text(journal(60), encoding="utf-8")
    client = Summarizer()
    client.complete = lambda messages: Response(text="half", cut=True)
    assert "not condensed" in mf.condense(str(p), client)
    assert p.read_text(encoding="utf-8") == journal(60)


def test_small_journals_and_other_files_are_left_alone(tmp_path):
    (tmp_path / "journal.md").write_text(journal(5), encoding="utf-8")
    (tmp_path / "self.md").write_text(journal(60), encoding="utf-8")
    s = Summarizer()
    assert mf.condense_all(str(tmp_path), ["journal.md", "self.md", "missing-journal.md"], s) == []
    assert s.seen == [] and Path(tmp_path / "self.md").read_text(encoding="utf-8") == journal(60)


def test_a_long_summary_is_sent_back_once_to_shorten(tmp_path):
    p = tmp_path / "journal.md"
    p.write_text(journal(60), encoding="utf-8")
    s = Summarizer("- too long " * 900, "- short notes")
    assert "condensed" in mf.condense(str(p), s)
    assert len(s.seen) == 2 and "Shorten it" in s.seen[1]
    assert "- short notes" in p.read_text(encoding="utf-8")


def test_condense_preserves_concurrent_entry(tmp_path):
    path = tmp_path / "journal.md"
    path.write_text(journal(45), encoding="utf-8")

    class Editor(Summarizer):
        def complete(self, messages):
            with path.open("a", encoding="utf-8") as f:
                f.write("Delivery Friday")
            return super().complete(messages)

    mf.condense(str(path), Editor())
    assert path.read_text(encoding="utf-8") == journal(45) + "Delivery Friday"
    assert not (tmp_path / "journal.archive.md").exists()
