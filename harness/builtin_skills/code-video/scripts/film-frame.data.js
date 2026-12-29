// One frame, many steps. Rewrite the beats; frame.py sets every time from the voice.
// num: the big counter, a year or minutes:seconds, the same number of characters every time. src: where the picture is from, or what it is.
// line: what the voice says. "" = the sentence before runs on. quick: true = the counter races through (0.4 s). rest: seconds after the line.
// pic: {photo: "file.jpg", y: .5} with y the height the crop looks at | {clip: "folder", n: 120, from: 0} pictures 001.jpg on, 30 a second | {blank: true}
//      over: "old.jpg" in a photo: the old one is wiped away. does, one per beat: {type: "words that are typed", big: true} | {box: [x, y, w, h], label: "look"}
//      as shares of the picture | {clock: seconds} | {wave: true}
window.FILM = { accent: "#ff3b30", end: ["SIXTY-SIX", "YEARS."], beats: [
  { at: 0, num: "1969", name: "THE MOON", src: "Neil Armstrong's words", line: "A man steps onto the Moon.", pic: { blank: true }, does: { type: "That's one small step for a man", big: true }, rest: 1.2 },
  { at: 4, num: "1927", name: "ALONE", src: "", line: "But the story starts on a beach.", pic: { blank: true }, does: { type: "across the Atlantic, alone", big: true }, quick: true },
  { at: 4.42, num: "1903", name: "THE BEACH", src: "The first flight, Kitty Hawk", line: "", pic: { blank: true }, does: { type: "12 seconds", big: true }, rest: 1 },
  { at: 7.5, stop: true } ], seconds: 9.9 };
