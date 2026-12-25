"""Plain words lead to the terms of the trade, and a term reaches a model as what it looks like."""
from harness import crew, lexicon


def test_all_terms_have_a_picture_in_words_and_a_use():
    assert len(lexicon.LIGHT) >= 34 and sum(map(len, lexicon.ALL.values())) > 150
    for group in lexicon.ALL.values():
        for name, (see, use) in group.items():
            assert name == name.lower() and len(see) > 12 and len(use) > 3, name


def test_plain_words_find_terms():
    names = lambda w: [x[1] for x in lexicon.find(w)]                    # noqa: E731
    assert "underlight" in names("make it scary") and {"rim light", "low key"} & set(names("expensive product"))
    assert "backlit haze" in names("like an old memory") or "super 8" in names("like an old memory")
    for said, want in (("camera goes around the person", "arc shot"), ("best model for each job", "model routing"), ("agent forgets things in long tasks", "compaction"),
                       ("system gets better by itself", "recursive self-improvement"), ("light through the leaves", "dappled light"), ("only half the face is lit", "split light")):
        assert want in names(said)[:4], (said, names(said))
    assert lexicon.find("qwzx") == []


def test_a_term_is_followed_by_what_it_means_once():
    t = lexicon.expand("Rembrandt lighting from a window, then more rembrandt", "light")
    assert t.startswith("Rembrandt lighting (key light high from one side") and t.count("triangle") == 1
    assert lexicon.expand(t, "light").count("triangle") == 1
    assert lexicon.say("Rembrandt lighting") == lexicon.LIGHT["rembrandt"][0] and lexicon.say("a torch") == "a torch"


def test_the_crew_chooses_from_the_book_and_the_model_gets_the_picture():
    asked = crew.ask("a sad clown")
    assert "chiaroscuro" in asked and "bleach bypass" in asked and "a sad clown" in asked
    b = {"place": {"light": "Low key, from a bulb"}}
    assert "most of the frame in deep shadow" in crew.light(b)
