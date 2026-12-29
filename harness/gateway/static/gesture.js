// Gesture controls: earbud presses answer the captain, with the phone locked and no word spoken.
// The talk is on the PC (gateway/gesture.py). This plays its lines and sends back yes and no. One pinch turns it on, one turns it off.
"use strict";

const gesture = { on: false, id: 0, state: "asleep", say: "", busy: false, last: 0, asked: 0, audio: new Audio(), clips: {}, line: null };
const FORGOTTEN = 150000;            // a question nobody answers: it goes to sleep and keeps the question

// small sounds, made here: [frequency, start, length, loudness]
function tone(seconds, notes) {
  const rate = 16000, n = Math.round(rate * seconds), v = new DataView(new ArrayBuffer(44 + 2 * n));
  const text = (at, s) => { for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i)); };
  text(0, "RIFF"); v.setUint32(4, 36 + 2 * n, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, 2 * rate, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); text(36, "data"); v.setUint32(40, 2 * n, true);
  for (let i = 0; i < n; i++) {
    let x = (Math.random() - .5) * 2;        // never quite silent: a silent page may be put to sleep
    for (const [f, a, d, loud] of notes) { const t = i / rate - a; if (t >= 0 && t < d) x += Math.sin(2 * Math.PI * f * t) * Math.sin(Math.PI * t / d) * loud * 32000; }
    v.setInt16(44 + 2 * i, x, true);
  }
  return URL.createObjectURL(new Blob([v.buffer], { type: "audio/wav" }));
}

function gesturePlay(src, loop) {
  const a = gesture.audio;
  a.loop = !!loop; a.src = src;
  const p = a.play();
  if (navigator.mediaSession) navigator.mediaSession.playbackState = "playing";
  return p.catch((e) => { if (e.name === "NotAllowedError") { gesture.on = false; $("g-start").hidden = false; gestureFace("Tap once, so the phone allows sound."); } });
}
const gestureWait = () => gesturePlay(gesture.clips[gesture.state === "think" ? "think" : "quiet"], true);

function gestureFace(note) {
  const g = gesture, asks = g.on && g.state === "ask" && !g.busy;
  $("g-on").textContent = g.on ? "Turn off" : "Turn on"; $("g-on").setAttribute("aria-pressed", g.on);
  $("g-say").textContent = note || (g.on ? g.say || "One moment." : "Off. One pinch turns it on, unless you played music since.");
  for (const id of ["g-yes", "g-no"]) $(id).disabled = !asks;
  $("gesture").classList.toggle("current", g.on);
  if (navigator.mediaSession) navigator.mediaSession.metadata = new MediaMetadata(
    { title: g.on ? g.say || "Gesture controls" : "Off. One pinch turns it on", artist: g.on && g.state === "ask" ? "2 yes · 3 no · 1 off" : "Gesture controls" });
}

async function gestureCall(what) {
  const g = gesture;
  if (g.busy) return;
  g.busy = true; g.last = Date.now();
  try {
    const r = await api("POST", "/api/gesture", { do: what, id: g.id, have: g.id });
    if (r.id === g.id) { if (what !== "look") gestureWait(); return; }
    Object.assign(g, { id: r.id, state: r.state, say: r.say });
    if (g.line) URL.revokeObjectURL(g.line);
    g.line = null;
    if (r.voice) {
      const f = await fetch("/api/gesture/voice/" + r.voice, { credentials: "same-origin" });
      if (f.ok) g.line = URL.createObjectURL(await f.blob());
    }
    g.asked = Date.now();
    if (g.on) gestureSpeak();             // turned off meanwhile: the PC keeps the question
  } catch (e) {
    if (g.on) { g.state = "asleep"; g.say = "I can't reach your PC. One pinch tries again."; gesturePlay(g.clips.lost); }
  } finally { g.busy = false; gestureFace(); }
}

function gestureSpeak() {
  const g = gesture;
  if (g.line) gesturePlay(g.line);
  else if (g.say && window.speechSynthesis) {          // no voice on the PC: the phone's own
    const u = new SpeechSynthesisUtterance(g.say);
    u.onend = () => gestureDone(); gestureWait(); speechSynthesis.cancel(); speechSynthesis.speak(u);
  } else gestureDone();
}
function gestureDone() {
  if (!gesture.on) return;
  if (gesture.state === "asleep") gestureSleep(); else gestureWait();
}
function gestureSleep() {
  const g = gesture;
  g.on = false; g.state = "asleep";
  g.audio.loop = true; g.audio.src = g.clips.quiet; g.audio.pause();
  if (navigator.mediaSession) navigator.mediaSession.playbackState = "paused";
  gestureFace();
}

const gestureDo = {
  answer(yes) {
    const g = gesture;
    if (!g.on || g.busy || g.state !== "ask") return;
    gesturePlay(g.clips[yes ? "yes" : "no"]);
    gestureCall(yes ? "yes" : "no");
    gestureFace();
  },
  go() {
    const g = gesture;
    if (g.on) gestureSpeak();              // a phone call or an alarm had stopped it: hear the line again
    else { g.on = true; g.state = "think"; g.say = ""; gestureWait(); gestureCall("wake"); }
    gestureFace();
  },
  off() { if (!gesture.on) return; gestureSleep(); api("POST", "/api/gesture", { do: "sleep" }).catch(() => {}); },
};

function gesturePulse() {            // called by the running sound too: timers alone stop when the phone is locked
  const g = gesture;
  if (!g.on || g.busy) return;
  if (g.state === "think" && g.audio.loop && Date.now() - g.last > 2500) gestureCall("look");
  if (g.state === "ask" && Date.now() - g.asked > FORGOTTEN) gestureDo.off();
}

function initGesture() {
  const g = gesture, ms = navigator.mediaSession;
  g.clips = { quiet: tone(20, []), think: tone(5, [[330, .2, .12, .05]]), yes: tone(.25, [[660, 0, .09, .2], [880, .1, .12, .2]]), lost: tone(1, [[300, 0, .2, .2], [300, .3, .2, .2], [300, .6, .2, .2]]), no: tone(.25, [[440, 0, .09, .2], [330, .1, .12, .2]]) };
  g.audio.addEventListener("ended", () => { if (g.busy) gestureWait(); else gestureDone(); });
  g.audio.addEventListener("timeupdate", gesturePulse);
  setInterval(gesturePulse, 1500);
  const keys = { play: gestureDo.go, pause: gestureDo.off, nexttrack: () => gestureDo.answer(true), previoustrack: () => gestureDo.answer(false) };
  const claim = () => { if (ms) for (const k in keys) try { ms.setActionHandler(k, keys[k]); } catch (e) { /* this browser has no such key */ } };
  $("g-on").onclick = () => { claim(); if (g.on) gestureDo.off(); else gestureDo.go(); };
  $("g-start").onclick = () => { $("g-start").hidden = true; claim(); gestureDo.go(); };
  if (new URLSearchParams(location.search).has("gesture")) {      // opened by a shortcut: start; it thinks while the phone waits for a tap
    history.replaceState(null, "", "/"); showTab("agents"); claim(); gestureDo.go();
  }
  $("g-yes").onclick = () => gestureDo.answer(true);
  $("g-no").onclick = () => gestureDo.answer(false);
  if (!ms) $("g-say").textContent = "This browser passes no earbud presses on. The buttons work.";
}
initGesture();
