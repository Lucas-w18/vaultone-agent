/* The film: words, times, pictures. Rewrite this file only. Times in seconds, taken from the recorded voice.
   words: [text, time, "white" or "black"], one to three lines, 1 to 3 words each. label: the small line at the bottom.
   One picture for each scene:
     pic: "judge.png"       a thing on a plain white ground: generate_image with cut_out: true. It stands on the colour, words and all
     full: "jail.png"       a place, over the whole frame and dark
     pages: 60              a wall of documents that fills up; dark: .5 blacks out half of them from the time in `then`; from: 6 starts close on the first six and pulls back
     paper: "MEMO"          a stack of papers; bars: 7 blacks out seven lines one after the other from `then`; stamp: "FALSE?" lands on it at `then` instead
   turn, how this scene goes over into the next (the last one is always shredded, back into the first: leave 1.6 s after its last word): "strips" (default), "shred" (the machine eats it, 1.5 s: first scene, one in the middle, and the last), "cut" */
const FILM = { colour: "#e00a1a", seconds: 13, size: [1080, 1920], sounds: true };
const SCENES = [
  { at: 0, words: [["WHAT DID", 0, "black"], ["THE BANK", 0, "black"], ["LOSE?", .5, "white"]], paper: "STATEMENT", label: "SPRINGFIELD, 1994", turn: "shred" },
  { at: 3.2, words: [["400", 3.3, "white"], ["PAGES", 3.7, "black"]], pages: 60, from: 6, label: "HANDED OVER" },
  { at: 6, words: [["ALMOST ALL", 6.1, "black"], ["BLACK", 6.6, "white"]], pages: 60, dark: .9, then: 6.7, label: "HANDED OVER" },
  { at: 8.6, words: [["ONE WORD", 8.7, "white"], ["LEFT", 9.1, "black"]], paper: "SORRY", bars: 9, then: 9, label: "PAGE 212", turn: "shred" },
];
