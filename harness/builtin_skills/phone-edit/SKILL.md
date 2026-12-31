---
name: phone-edit
description: "Turn a finished studio film into a short vertical video for phones: word-by-word captions, punch-ins, big words behind the person, things that pop up on the exact word, one card out of the story, a score when two sides compete. Use after a film with a narrator is done. For motion graphics without a film use code-video."
---

# The phone edit

```
python -m harness.phone_edit FILM/run        # writes FILM/run/edit/edit.mp4
```

It needs `voice.json`, `voice.wav`, `music.mp3` and `shot1.mp4 ...` in the run folder. Every step leaves a file in `edit/`; a step whose file is there is skipped.

To change something: edit `edit/edit.json` (what stands where, and when), delete `edit/edit.mp4`, run it again. To let the model think again: delete `plan.json` and everything after it (`edit.json`, `first.mp4`, `review.txt`, `edit.mp4`).

How it works, and why:
- The model has the ideas; it reads `references/taste.md`. Times come from the spoken words, places from the cut-out person, so nothing depends on the model guessing a position.
- `references/looks.md` holds the ten looks: words, colour, stickers and the cut at the turn belong together. Each is drawn in `scripts/edit.html` (`LOOKS`, `#cap.NAME`, `#hook.NAME`). Another look for a finished edit: change "look" in `edit/edit.json`, delete `edit/edit.mp4`, run it again.
- Blind test: the model sees only the story and the things, shuffled, and must find the line of each. A thing nobody can place is taken out.
- A big word is measured against the person in every frame it stands in. It moves, shrinks, or goes. It is never half hidden.
- `<home>/edits.jsonl` remembers cards and things, so the next video uses others.
- `<home>/taste.md` (optional) holds the owner's own verdicts. They count more than `references/taste.md`. Add a line with the date whenever the owner says what they like or not.
