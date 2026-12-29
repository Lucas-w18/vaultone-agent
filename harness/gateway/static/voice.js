// Hands-free chat. Level decisions use elapsed milliseconds, independent of browser timers.
"use strict";

function voiceLevel(previous, rms, ms, playing) {
  const s = { ...previous, action: "" };
  // Sample the room before a steady fan can trigger a five-minute recording.
  if (s.warmup > 0) {
    s.warmup -= ms;
    s.floor += (rms - s.floor) * .25;
    return s;
  }
  const threshold = Math.max(playing ? .045 : .012, s.floor * (playing ? 5 : 3), playing ? s.echo * 2.5 : 0);
  if (s.active) {
    s.quiet = rms < Math.max(.008, s.floor * 1.8) ? s.quiet + ms : 0;
    if (s.quiet < 900) return s;
    s.active = false;
    return { ...s, action: "end" };
  }
  if (rms >= threshold) {
    s.loud += ms;
    if (s.loud < (playing ? 250 : 120)) return s;
    s.active = true;
    s.quiet = s.loud = 0;
    return { ...s, action: playing ? "interrupt" : "start" };
  }
  s.loud = 0;
  // Don't learn the speaker as room noise, or a soft reply after playback disappears.
  const key = playing ? "echo" : "floor";
  s[key] += (rms - s[key]) * (rms < s[key] ? .18 : .05);
  return s;
}

function hasWords(text) {
  return /[\p{L}\p{N}]/u.test(text.replace(/[\[(](?:noise|silence|music|inaudible|background noise)[\])]/gi, ""));
}

function sentences(text, final = false) {
  const ready = [];
  let start = 0;
  // Wait for whitespace across deltas: "3." may still become "3.14".
  for (const m of text.matchAll(/[.!?]+["'”’)]*(?=\s)|[。！？]|\n+/gu)) {
    const end = m.index + m[0].length;
    const line = text.slice(start, end).trim();
    if (/\b(?:Mr|Mrs|Ms|Dr|Prof|e\.g|i\.e)\.$/i.test(line)) continue;
    if (line) ready.push(line);
    start = end;
  }
  const rest = text.slice(start).trimStart();
  if (final && rest.trim()) ready.push(rest.trim());
  return { ready, rest: final ? "" : rest };
}

// What stands on the screen as formatting is not said: a voice read "asterisk asterisk" and whole web addresses aloud.
function plain(line) {
  return line.replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/https?:\/\/\S+/g, "a link")
    .replace(/^\s*(?:#{1,6}|[-*+>]|\|)\s+/, "").replace(/[*`]+|(?<!\w)_+|_+(?!\w)/g, "").replace(/\|/g, " ").replace(/\s+/g, " ").trim();
}

if (typeof module !== "undefined") module.exports = { voiceLevel, sentences, hasWords, plain };

async function startVoice() {
  const synth = window.speechSynthesis;
  if (!synth || !window.AudioContext) return notice("Hands-free needs audio and a local reading voice.");
  const button = $("voice"), status = $("voice-state");
  let levels = { floor: .003, echo: 0, loud: 0, warmup: 250 };
  const queue = [];
  let stream, ctx, timer, input, recorder, current, reader, echoUntil = 0;
  let rest = "", streamed = false, muted = false, waiting = busy, processing = false, pending = "";
  let permission = !!logEl.querySelector(".ask:not(.done)");
  const session = conversation = { stop, event };
  const alive = () => conversation === session;
  function state() {
    const label = permission ? "Permission needed" : current ? "Speaking" :
      levels.active ? "Listening" : waiting || processing ? "Thinking" : "Listening";
    if (status.textContent !== label) status.textContent = label;
  }
  function silence() {
    queue.length = 0;
    rest = "";
    if (current) {
      current = null;
      synth.cancel();
    }
  }
  function stop() {
    if (!alive()) return;
    conversation = null;
    clearInterval(timer);
    silence();
    if (recorder?.state === "recording") recorder.stop();
    stream?.getTracks().forEach(t => t.stop());
    input?.stream.getTracks().forEach(t => t.stop());
    ctx?.close();
    button.textContent = "Hands-free";
    button.setAttribute("aria-pressed", "false");
    $("mic").disabled = false;
    status.textContent = "";
  }
  function fail(message) {
    if (alive()) { stop(); notice(message); }
  }
  function read() {
    if (!reader) return;
    if (!current && queue.length) {
      const u = current = new SpeechSynthesisUtterance(queue.shift());
      u.voice = reader;
      u.lang = reader.lang;
      u.onend = () => {
        if (current !== u) return;
        // The speaker can still be audible for a few frames after the end event.
        echoUntil = performance.now() + 180;
        current = null;
        read();
      };
      u.onerror = () => { if (current === u) fail("The local voice could not read this answer."); };
      synth.speak(u);
    }
    state();
  }
  function event(kind, data) {
    if (kind === "user" || kind === "thinking") waiting = true;
    if (kind === "ask") {
      permission = true;
      if (recorder?.state === "recording") {
        recorder.onstop = null;
        recorder.stop();
        levels.active = false;
      }
      pending = "";
      silence();
      queue.push("Permission needed. Please review the card on screen.");
    }
    if (kind === "ask_resolved") {
      permission = !!logEl.querySelector(".ask:not(.done)");
      silence();
    }
    if (!muted && !permission && ["delta", "assistant", "done"].includes(kind)) {
      const delta = kind === "delta";
      // The assistant event repeats the whole answer after the last delta.
      const append = delta || (kind === "assistant" && !streamed);
      const part = sentences(rest + (append ? data.text || "" : ""), !delta);
      streamed = delta;
      rest = part.rest;
      queue.push(...part.ready.map(plain).filter(hasWords));
    }
    if (kind === "done") {
      waiting = muted = streamed = false;
      // An interrupted answer may still hold the gateway's single turn.
      if (pending) sendPending();
    }
    read();
  }
  async function sendPending() {
    const text = pending;
    pending = "";
    waiting = true;
    state();
    try {
      await api("POST", `/api/sessions/${sid}/send`, { text, voice: true });
    } catch (e) { fail(e.message); }
  }
  async function finish(parts) {
    if (!alive()) return;
    try {
      const text = parts.length ? (await transcribe(parts) || "").trim() : "";
      if (!alive()) return;
      processing = false;
      if (!permission && hasWords(text)) {
        pending = text;
        if (!waiting) sendPending();
      }
      state();
    } catch (e) { fail(e.message); }
  }
  function record() {
    const parts = [];
    recorder = new MediaRecorder(input.stream);
    recorder.ondataavailable = e => { if (e.data.size) parts.push(e.data); };
    recorder.onstop = () => finish(parts);
    recorder.onerror = () => fail("Recording stopped.");
    recorder.start();
    state();
  }

  $("mic").disabled = true;
  button.textContent = "End voice";
  button.setAttribute("aria-pressed", "true");
  status.textContent = "Starting";
  try {
    ctx = new AudioContext();
    await ctx.resume();
    if (!alive()) return;
    const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: { exact: true }, noiseSuppression: true } });
    if (!alive()) { mic.getTracks().forEach(t => t.stop()); return; }
    stream = mic;
    const track = stream.getAudioTracks()[0];
    track.onended = track.onmute = () => fail("Microphone disconnected.");
    if (track.getSettings().echoCancellation !== true) return fail("Hands-free needs echo cancellation.");
    const voices = synth.getVoices().filter(v => v.localService);
    reader = voices.find(v => v.lang.startsWith(document.documentElement.lang)) || voices[0];
    if (!reader) return fail("Hands-free needs an installed local reading voice.");
    const source = ctx.createMediaStreamSource(stream), meter = ctx.createAnalyser();
    meter.fftSize = 2048;
    source.connect(meter);
    // Delay only the recording so the first syllable survives the interruption check.
    const delay = ctx.createDelay();
    delay.delayTime.value = .35;
    input = ctx.createMediaStreamDestination();
    source.connect(delay).connect(input);
    const samples = new Float32Array(meter.fftSize);
    let last = performance.now(), since = last;
    timer = setInterval(() => {
      const now = performance.now(), ms = Math.min(60, now - last);
      last = now;
      if (processing || pending || ((waiting || permission) && !current && !levels.active)) return;
      meter.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const x of samples) sum += x * x;
      levels = voiceLevel(levels, Math.sqrt(sum / samples.length), ms, !!current || now < echoUntil);
      const action = levels.action;
      if (action === "interrupt") {
        muted = waiting;
        silence();
        if (permission) { levels.active = false; return; }
      }
      if (action === "start" || action === "interrupt") {
        since = now;
        try { record(); } catch (e) { fail(e.message); }
      } else if (action === "end" || (levels.active && now - since >= TALK * 1000)) {
        levels.active = false;
        processing = true;
        recorder.stop();
        state();
      }
    }, 25);
    if (permission) event("ask", {});
    else read();
  } catch (e) { fail("Hands-free unavailable: " + e.message); }
}
