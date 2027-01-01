// VaultOne gateway page. No framework, no build step.
// All model/tool text is rendered with textContent (never innerHTML).
"use strict";

const CSRF = document.querySelector('meta[name="csrf"]').content;
const APP_VERSION = (document.querySelector('meta[name="app-version"]') || {}).content || "";
const $ = (id) => document.getElementById(id);
const logEl = $("log");
let goalRound = 0, sid = null, sidModel = "", es = null, models = [], busy = false, streamEl = null, typingEl = null;
let conversation = null;
const asks = new Map();   // approval id -> {el, timer, left}

function store(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
function load(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }

async function api(method, path, body) {
  const opt = { method, credentials: "same-origin", headers: {} };
  if (method !== "GET") {
    opt.headers["X-CSRF-Token"] = CSRF;
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body || {});
  }
  const r = await fetch(path, opt).catch(() => { throw new Error("No connection to your computer. Try again in a moment."); });
  if (r.status === 401) { location.reload(); throw new Error("logged out"); }
  const ver = r.headers.get("X-App-Version");          // the PC has a newer app: load it (once a minute at most)
  if (ver && ver !== APP_VERSION && !(typeof gesture !== "undefined" && gesture.on) && Date.now() - Number(load("reloaded") || 0) > 60000) {
    store("reloaded", String(Date.now())); location.reload();
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
  return data;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function icon(name) {                          // a line drawing from app.html
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS("http://www.w3.org/2000/svg", "use");
  u.setAttribute("href", "#i-" + name); s.appendChild(u); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
  return s;
}
function nearBottom() { return logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 120; }
function add(node) {
  const stick = nearBottom();
  if (typingEl && typingEl.parentNode) logEl.insertBefore(node, typingEl); else logEl.appendChild(node);
  if (stick) logEl.scrollTop = logEl.scrollHeight;
  return node;
}
function said(text, images) {                  // a message of yours: a tap on it offers the way back to before it
  logEl.querySelector(".hello")?.remove();
  const m = el("div", "msg user", text + (images ? `  \u{1F4F7}×${images}` : ""));
  m.said = text; m.tabIndex = 0;
  m.setAttribute("aria-label", "You said: " + text + ". Tap to go back to here");
  return add(m);
}
function offerBack(m) {
  const open = logEl.querySelector(".back-to"), again = open && open.previousSibling === m;
  open?.remove();
  if (again) return;
  if (busy) return toast("Still working. Stop it first, or wait until it is done");
  const bar = el("div", "back-to"), files = document.body.classList.contains("agent");
  const go = (withFiles) => async () => {
    const same = [...logEl.querySelectorAll(".msg.user")].filter((x) => x.said === m.said), here = sid;
    await api("POST", `/api/sessions/${here}/rewind`, { text: m.said, nth: same.length - same.indexOf(m), files: withFiles });
    if (sid !== here) return;
    if (!$("text").value) { $("text").value = m.said; $("text").dispatchEvent(new Event("input")); }
    toast(withFiles ? "Back to here, files too" : "Back to here");
  };
  bar.append(el("span", null, files ? "Go back to before this. Files means the whole folder, also what others changed in it since." : "Go back to before this."),
    btn(files ? "Chat only" : "Go back", "small-btn", go(false)));
  if (files) bar.append(btn("Chat and files", "small-btn", go(true)));
  m.after(bar);
  bar.scrollIntoView({ block: "nearest" });
}
logEl.addEventListener("click", (e) => { const m = e.target.closest(".msg.user"); if (m && !String(getSelection())) offerBack(m); });
logEl.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches(".msg.user")) offerBack(e.target); });
function info(text) { add(el("div", "info", text)); }
function notice(text) { add(el("div", "notice", text)); }
function stats(u) {
  if (!u || !u.output_tokens) return;
  const n = (x) => Number(x).toLocaleString();
  const gen = u.gen_seconds || u.seconds;
  const parts = [];
  if (u.input_tokens) parts.push(n(u.input_tokens) + " in");
  parts.push(n(u.output_tokens) + " out");
  if (gen) parts.push((u.output_tokens / gen).toFixed(1) + " tok/s");
  const loading = u.seconds && u.gen_seconds && u.read_seconds !== undefined ? u.seconds - u.gen_seconds - u.read_seconds : 0;
  if (u.seconds) parts.push(u.seconds.toFixed(1) + " s" + (loading > 2 ? ` (${Math.round(loading)} s loading the model)` : ""));
  add(el("div", "stats", parts.join(" · ")));
}

function setBusy(b) {
  busy = b;
  if (!b) goalRound = 0;
  $("send").disabled = b && !goalRound && !room;
  if (halt) halt.hidden = !b;
  if (b && !typingEl) { typingEl = el("div", "typing"); typingEl.append(el("i"), el("i"), el("i")); logEl.appendChild(typingEl); }
  if (!b && typingEl) { typingEl.remove(); typingEl = null; }
  if (!b) foldSteps();
  drawHead();
}
function clearLog() { logEl.textContent = ""; for (const a of asks.values()) clearInterval(a.timer); asks.clear(); streamEl = typingEl = stepsEl = null; }

// what it did on the way to an answer is one line; tap it to see every step
let stepsEl = null;
function step(node, bad) {
  if (!stepsEl) { stepsEl = el("details", "steps"); stepsEl.appendChild(el("summary")); stepsEl.dataset.n = stepsEl.dataset.bad = 0; add(stepsEl); }
  if (bad !== undefined) { stepsEl.dataset.n++; if (bad) stepsEl.dataset.bad++; }
  stepsEl.appendChild(node);
  const n = Number(stepsEl.dataset.n), no = Number(stepsEl.dataset.bad);
  stepsEl.firstChild.textContent = !n ? "Getting started" : `${n} step${n === 1 ? "" : "s"}` + (no ? ` · ${no} didn't go through` : "");
  if (nearBottom()) logEl.scrollTop = logEl.scrollHeight;
}
function foldSteps() { stepsEl = null; }

function setMode(mode) {
  document.body.classList.toggle("agent", mode === "agent");
  for (const b of document.querySelectorAll(".modes button")) b.classList.toggle("on", b.dataset.mode === mode);
  $("mode-note").textContent = mode === "agent"
    ? "It can use tools. When it needs your OK, it asks in the chat."
    : "Talk only. Nothing on your PC can run.";
}

function setBypass(on) {
  $("bypass").setAttribute("aria-pressed", String(!!on));
  $("bypass").textContent = on ? "Bypass permissions: on" : "Bypass permissions: off";
  drawHead();
}

function toolLine(d) {
  const c = d.call || {};
  const line = el("div", "line");
  const dec = el("b", "d-" + d.decision, d.decision + " ");
  line.appendChild(dec);
  line.appendChild(document.createTextNode(c.name + " " + JSON.stringify(c.arguments).slice(0, 200)));
  step(line, d.decision !== "do" && d.decision !== "ask-approved");
  showMedia(d.content);
}

// generated images / videos: "media/<file>" in a tool result -> shown inline
function showMedia(text) {
  for (const rel of new Set(String(text || "").match(/media\/[\w.-]+\.(png|jpe?g|webp|gif|mp4|webm)/gi) || [])) {
    const src = `/api/sessions/${sid}/media/${rel.split("/").map(encodeURIComponent).join("/")}`;
    const video = /\.(mp4|webm)$/i.test(rel);
    const m = el(video ? "video" : "img", "media");
    m.src = src;
    if (video) { m.controls = true; m.playsInline = true; m.loop = true; m.preload = "metadata"; }
    else { m.alt = rel; m.onclick = () => window.open(src, "_blank"); }
    add(m);
  }
}

// what it wants, as a sentence, and the one thing that matters about it; everything it sent along is one tap away
const WANTS = { bash: ["run a command", "command"], write_file: ["write a file", "path"], edit_file: ["change a file", "path"], read_file: ["read a file", "path"],
                web_fetch: ["open a web page", "url"], browse: ["open a web page", "url"], web_search: ["search the web", "query"], send: ["send a message", "text"] };
const EDITS = ["old_string", "new_string", "content", "patch"];
function editView(args) {                       // the change itself: what goes in red, what comes in green
  let rows;
  if (typeof args.patch === "string" && args.patch) rows = args.patch.split("\n").map((r) => [r[0] === "+" ? "plus" : r[0] === "-" ? "minus" : r.startsWith("@@") || r.startsWith("***") ? "at" : "", r]);
  else {
    const was = typeof args.old_string === "string" && args.old_string ? args.old_string.split("\n") : [];
    const now = (typeof args.content === "string" ? args.content : typeof args.new_string === "string" ? args.new_string : "").split("\n");
    let top = 0, end = 0;
    while (top < was.length && top < now.length && was[top] === now[top]) top++;
    while (end < was.length - top && end < now.length - top && was.at(-1 - end) === now.at(-1 - end)) end++;
    const same = (r) => ["", "  " + r], stop = was.length - end;
    rows = [...was.slice(Math.max(0, top - 3), top).map(same), ...was.slice(top, stop).map((r) => ["minus", "- " + r]),
      ...now.slice(top, now.length - end).map((r) => ["plus", "+ " + r]), ...was.slice(stop, stop + 3).map(same)];
  }
  const box = el("div", "diff");
  box.append(...rows.map(([c, r]) => el("span", c, r || " ")));
  return box;
}
function askCard(a) {
  if (asks.has(a.id)) return;
  const card = el("div", "ask"), args = a.arguments || {}, [wish, key] = WANTS[a.tool] || [`use ${a.tool}`, ""];
  const main = key && args[key] !== undefined, edits = EDITS.some((k) => typeof args[k] === "string"), more = Object.keys(args).filter((k) => !edits || !EDITS.includes(k)).length - (main ? 1 : 0);
  card.appendChild(el("h3", null, `${person(who || "").name} wants to ${wish}`));
  if (main) card.appendChild(el("pre", null, String(args[key])));
  if (edits) card.appendChild(editView(args));
  if (more) {
    const all = el("details");
    all.open = !main;
    all.append(el("summary", null, main ? "Show everything it sent" : "What it sent"), el("pre", null, a.tool + "\n" + JSON.stringify(args, null, 2)));
    card.appendChild(all);
  }
  card.appendChild(el("div", "why", a.reason || ""));
  const timer = el("div", "timer");
  card.appendChild(timer);
  const btns = el("div", "btns");
  const yes = el("button", "approve", "Allow"), no = el("button", "deny", "Don't");
  const words = el("input", "instead");
  words.placeholder = "Or say what you want instead";
  words.setAttribute("aria-label", "Say what you want instead");
  words.maxLength = 600;
  words.oninput = () => { no.textContent = words.value.trim() ? "No, do this" : "Don't"; yes.disabled = !!words.value.trim(); };
  words.onkeydown = (e) => { if (e.key === "Enter" && words.value.trim()) answer(false); };
  btns.append(yes, no);
  card.append(words, btns);
  let always = null;
  if (a.always) {
    const l = el("label", "always");
    always = el("input"); always.type = "checkbox";
    l.append(always, el("span", null, "From now on without asking: " + a.always));
    btns.before(l);
  }
  const st = { el: card, left: a.expires_in, timer: null };
  const tick = () => {
    timer.textContent = st.left > 0 ? `expires in ${Math.floor(st.left / 60)}:${String(st.left % 60).padStart(2, "0")} (then denied)` : "expired: denied";
    st.left--;
  };
  tick();
  st.timer = setInterval(tick, 1000);
  const answer = async (ok) => {
    yes.disabled = no.disabled = true;
    try { await api("POST", "/api/approvals/" + a.id, { approve: ok, words: ok ? "" : words.value.trim(), always: ok && !!always?.checked }); }
    catch (e) { notice(e.message); no.disabled = false; yes.disabled = !!words.value.trim(); }
  };
  yes.onclick = () => answer(true);
  no.onclick = () => answer(false);
  asks.set(a.id, st);
  add(card); drawHead();
}

function resolveAsk(d) {
  const st = asks.get(d.id);
  if (!st) return;
  clearInterval(st.timer);
  st.el.classList.add("done");
  st.el.querySelector(".timer").textContent = d.how === "approved" ? "You allowed it" : d.how === "expired" ? "No answer in time, so it was not done" : d.words ? "You said: " + d.words : "You said no";
  drawHead();
}

function onEvent(e) {
  const d = e.data || {};
  switch (e.kind) {
    case "user": said(d.text, d.images); setBusy(true); break;
    case "goal": goalRound = d.round; setBusy(true); break;
    case "thinking": setBusy(true); drawHead("Thinking"); break;
    case "delta":
      if (!streamEl) { streamEl = add(el("div", "msg assistant", "")); drawHead("Writing"); }
      streamEl.append(d.text);
      if (nearBottom()) logEl.scrollTop = logEl.scrollHeight;
      break;
    case "assistant": {
      const calls = d.calls && d.calls.length;
      if (streamEl && (calls || !d.text)) { streamEl.remove(); streamEl = null; }
      if (calls) {
        if (d.text) step(el("p", "aside", d.text));
        const name = d.calls[d.calls.length - 1].name;
        drawHead(doing[name] || "Using " + name);
      } else {
        foldSteps();
        if (streamEl) { const stick = nearBottom(); streamEl.replaceWith(rich(d.text)); streamEl = null; if (stick) logEl.scrollTop = logEl.scrollHeight; }
        else if (d.text) add(rich(d.text));
        stats(d.usage);
      }
      break;
    }
    case "tool": toolLine(d); break;
    case "notice": notice(d.text); break;
    case "ask": askCard(d); break;
    case "ask_resolved": resolveAsk(d); break;
    case "rewound": openSession(sid).catch((e) => notice(e.message)); break;
    case "bypass": setBypass(d.on); break;
    case "mode": setMode(d.mode); info("mode → " + d.mode); break;
    case "model": sidModel = d.model; info("model → " + d.model);
      $("model").value = d.model;
      if ((d.model.startsWith("@") ? d.model : "") !== who) { closeProfile(); enterTalk(d.model.startsWith("@") ? d.model : ""); }
      break;
    case "info": info(d.text); break;
    case "error": notice("error: " + d.error); break;
    case "done":
      streamEl = null; setBusy(false);
      if (d.stop && d.stop !== "done" && d.stop !== "error") info("stopped: " + d.stop + (d.reason ? " — " + d.reason : ""));
      refreshSessions().catch(() => {});
      break;
  }
  conversation?.event(e.kind, d);
}

function subscribe(after) {
  if (es) es.close();
  const mine = sid;
  es = new EventSource(`/api/sessions/${mine}/events?after=${after}`);
  const line = es;
  es.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (err) { console.error(err); } };
  // a restarted app counts its events from 0 and has forgotten a message that stood in line: the page waited for it for ever (12-30)
  let lost = false;
  // an error page in place of the app (a proxy while it restarts) ends the line for good, and the chat stood still until a reload (12-31)
  const again = (wait) => setTimeout(() => { if (es === line && sid === mine) openSession(mine).catch(() => again(Math.min(wait * 2, 60000))); }, wait);
  es.onerror = () => { lost = true; if (line.readyState === EventSource.CLOSED) again(2000); };
  es.onopen = async () => {
    if (!lost || sid !== mine) return;
    const waited = busy, said = [...logEl.querySelectorAll(".msg.user")].pop()?.said || "";
    if (!await openSession(mine).catch(() => false)) return;
    if (waited && !busy && [...logEl.querySelectorAll(".msg.user")].pop()?.said !== said) {
      if (!$("text").value) $("text").value = said;
      notice("The app restarted before this was answered. Your message is back in the box: send it again.");
    }
  };
}

async function openSession(id, created) {
  const at = ++visit, s = created || await api("GET", "/api/sessions/" + id);
  if (at !== visit) return false;                // another chat was opened meanwhile: this answer would take its place
  conversation?.stop();
  sid = s.id;
  clearLog();
  enterTalk(s.model.startsWith("@") || s.cloud ? s.model : "");
  cloudRoom(s.cloud ? s : null);
  s.transcript.forEach((t, i) => {
    if (t.role === "tool") step(el("div", "line", t.text), false);
    else if (t.role === "media") showMedia(t.text);
    else if (t.role === "assistant" && (s.transcript[i + 1] || {}).role === "tool") step(el("p", "aside", t.text));
    else { foldSteps(); if (t.role === "user") said(t.text); else add(t.role === "assistant" ? rich(t.text) : el("div", "msg " + t.role, t.text)); }
  });
  for (const p of s.pending) askCard(p);
  if (!created && !logEl.children.length) emptyTalk(person(who));      // its first message was refused or taken back: the page was blank (01-01)
  sidModel = s.model;
  $("model").value = s.model;
  goalRound = s.goal_round || 0;
  setMode(s.mode); setBypass(s.bypass); setBusy(s.busy);
  logEl.scrollTop = logEl.scrollHeight;
  subscribe(s.next_event);
  return true;
}

async function refreshSessions() {
  const st = await api("GET", "/api/state");
  models = st.models; chatRows = st.sessions;
  const msel = $("model"), keep = msel.value;
  msel.textContent = "";
  const groups = { model: el("optgroup"), agent: el("optgroup") };
  groups.model.label = "Models"; groups.agent.label = "Hand this chat to an agent";
  for (const m of models) {
    const agent = m.provider === "agent";
    if (m.provider === "cloud") continue;       // Claude and Codex have their own place in the list
    groups[agent ? "agent" : "model"].appendChild(el("option", null, agent ? (m.about ? `${m.name}: ${m.about}` : m.name) : brainLabel(m.name) + (m.default ? ", the usual one" : ""))).value = m.name;
  }
  for (const g of [groups.model, groups.agent]) if (g.children.length) msel.appendChild(g);
  msel.value = keep || (models.find((m) => m.default) || models[0] || {}).name;
  return st;
}

// photos: shrunk on the phone to <= 1280 px JPEG before they are sent
let photos = [];
async function shrink(file, side = 1280) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, side / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height);      // a JPEG turns what is transparent black, and a drawing in black lines with it
  ctx.drawImage(bmp, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85).split(",")[1];
}
function showPhotos() { $("photo-count").textContent = photos.length || ""; $("text").dispatchEvent(new Event("input")); }
async function pickPhotos(ev) {
  try {
    const mine = photos;                       // they go to the chat they were picked in
    for (const f of [...ev.target.files].slice(0, 4 - mine.length)) mine.push(await shrink(f));
  } catch (e) { notice("could not read that photo: " + e.message); }
  ev.target.value = "";
  showPhotos();
}

// speech: tap, talk, tap. The words land in the message box, so a misheard one is seen before anything is sent
const TALK = 300;      // seconds, then it stops by itself
let talk = null;
function canRecord() {
  if (navigator.mediaDevices?.getUserMedia && window.MediaRecorder) return true;
  notice("Microphone requires HTTPS or localhost.");
  return false;
}

async function transcribe(parts) {
  const url = await new Promise((ok, no) => {
    const r = new FileReader();
    r.onload = () => ok(r.result);
    r.onerror = no;
    r.readAsDataURL(new Blob(parts));
  });
  return (await api("POST", "/api/hear", { audio: url.split(",")[1] })).text;
}

async function speak() {
  const m = $("mic"), t = $("text");
  if (talk) { talk.stop(); return; }
  if (!canRecord()) return;
  $("voice").disabled = true;
  let mic;
  try { mic = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) { $("voice").disabled = false; notice("no microphone: " + e.message); return; }
  const parts = [], since = Date.now(), to = who;
  talk = new MediaRecorder(mic);
  const tick = setInterval(() => {
    const s = Math.floor((Date.now() - since) / 1000);
    m.textContent = `■ ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    if (s >= TALK && talk) talk.stop();
  }, 250);
  talk.ondataavailable = (e) => parts.push(e.data);
  talk.onstop = async () => {
    clearInterval(tick); mic.getTracks().forEach((x) => x.stop());
    talk = null; m.setAttribute("aria-pressed", "false"); m.textContent = "…"; m.disabled = true;
    try {
      const said = await transcribe(parts);
      if (said && to !== who && to !== null) { const d = drafts[to] = drafts[to] || { text: "", photos: [] }; d.text = (d.text.trim() + " " + said).trim(); }
      else if (said) { t.value = (t.value.trim() + " " + said).trim(); t.dispatchEvent(new Event("input")); t.focus(); } else notice("I heard nothing.");
    } catch (e) { notice(e.message); }
    $("voice").disabled = false;
    m.disabled = false; m.replaceChildren(icon("mic"));
  };
  m.setAttribute("aria-pressed", "true"); m.textContent = "■ 0:00";
  talk.start();
}

async function send(ev) {
  ev.preventDefault();
  const t = $("text"), text = t.value.trim();
  if ((!text && !photos.length) || (busy && !goalRound && !room)) return;
  conversation?.stop();
  const images = photos, to = who;
  t.value = ""; photos = []; showPhotos();      // gone from the field at once: what you type or attach meanwhile is the next message
  try {
    if (isGroup(to)) return await sayToGroup(to, text);
    if (room && ticking) {
      const at = visit;
      await ticking;
      if (at !== visit) throw new Error("Not sent: you opened another chat.");
    }
    const other = creating?.at === visit ? "" : both, form = other && cloudForm();
    const id = await ensureSession();
    await api("POST", `/api/sessions/${id}/send`, images.length ? { text, images } : { text });
    if (other) await alsoAsk(id, text, images, other, form);
  } catch (e) {                                 // not sent: back to where it was, before anything newer
    const now = to === who ? { text: t.value, photos } : drafts[to] || { text: "", photos: [] };
    const back = { text: [text, now.text].filter(Boolean).join("\n"), photos: [...images, ...now.photos] };
    if (to === who) { t.value = back.text; photos = back.photos; showPhotos(); } else drafts[to] = back;
    notice(e.message);
  }
}

async function init() {
  initHome();
  $("composer").addEventListener("submit", send);
  $("photo").addEventListener("change", pickPhotos);
  $("mic").onclick = speak;
  window.speechSynthesis?.getVoices();  // Chrome populates the local list asynchronously.
  $("bypass").onclick = async () => {
    try {
      const on = $("bypass").getAttribute("aria-pressed") !== "true";
      if (room && !sid) return setBypass(on);
      const id = await ensureSession();
      const result = await api("POST", `/api/sessions/${id}/bypass`, { on });
      if (id === sid) setBypass(result.bypass);
    }
    catch (e) { toast(e.message); }
  };
  $("voice").onclick = () => {
    if (conversation) conversation.stop();
    else if (canRecord()) ensureSession().then(startVoice).catch((e) => notice(e.message));
  };
  document.addEventListener("visibilitychange", () => { if (document.hidden) conversation?.stop(); });
  window.addEventListener("pagehide", () => conversation?.stop());
  $("text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && window.matchMedia("(pointer: fine)").matches) send(e);
  });
  $("text").addEventListener("input", (e) => { e.target.style.height = ""; e.target.style.height = e.target.scrollHeight + "px"; $("composer").classList.toggle("has-text", !!e.target.value.trim() || photos.length > 0); });
  $("model").onchange = (e) => {
    const to = models.find((m) => m.name === e.target.value) || {}, sealed = (name) => !!(models.find((m) => m.name === name) || {}).isolated;
    // an isolated agent keeps its own conversations: going to or from one starts a new chat
    if (to.provider === "agent" ? !sid || to.isolated || sealed(sidModel) : sealed(sidModel) || (!sid && who)) { closeProfile(); freshTalk(to.provider === "agent" ? to.name : ""); if (to.provider !== "agent") $("model").value = to.name; return; }
    if (!sid) return;                         // the next message starts a chat with it
    const id = sid;                           // another chat may be open before the first answer is back
    api("POST", `/api/sessions/${id}/model`, { model: e.target.value })
      .then(() => to.default && api("POST", `/api/sessions/${id}/mode`, { mode: "agent" }))      // the one that does everything can do nothing in Chat
      .catch((err) => { if (sid === id) e.target.value = sidModel; toast(err.message); });      // refused while an answer runs: the menu went on showing the new name
  };
  for (const b of document.querySelectorAll(".modes button")) {
    b.onclick = () => sid ? api("POST", `/api/sessions/${sid}/mode`, { mode: b.dataset.mode }).catch((err) => toast(err.message)) : setMode(b.dataset.mode);
  }
  // the buttons work before the first answer is here: a phone that had no connection for a second when it opened the app could not send until a reload (12-31)
  const at = visit;
  for (let wait = 1000; ; wait = Math.min(wait * 2, 15000)) {
    try { await Promise.all([refreshSessions(), refreshHome()]); break; }
    catch (e) { if (wait < 2000) toast(e.message); await new Promise((ok) => setTimeout(ok, wait)); }
  }
  const was = history.state && "who" in history.state ? history.state : wide.matches ? { who: people[0]?.who || "" } : null;
  if (was && at === visit) await backTo(was);
}

// ── shared helpers for the tabs ──────────────────────────────────────────
const BRAIN_WORDS = [["unbound", "Uncensored, deep thinking"], ["uncensored", "Uncensored"], ["reason", "Deep thinking"],
                     ["code", "Coding"], ["fast", "Fast"], ["agent", "Everyday"]];
function brainLabel(name) {
  const hit = BRAIN_WORDS.find(([w]) => name.toLowerCase().includes(w));
  return hit ? `${hit[1]} (${name})` : name;
}
function when(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000), now = new Date();
  const t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? "Today " + t : d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + t;
}
function whenIso(s) { return s ? when(Date.parse(s.replace(" ", "T")) / 1000) : "—"; }
function agoText(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? "just started" : s < 5400 ? `for ${Math.round(s / 60)} min` : `for ${(s / 3600).toFixed(1)} h`;
}
function untilText(ts) {
  if (!ts) return "";
  const s = ts - Date.now() / 1000;
  if (s <= 60) return "any moment";
  if (s < 3600) return `in ${Math.round(s / 60)} min`;
  return `in ${(s / 3600).toFixed(1)} h`;
}
const eventKinds = ["folder", "page", "after"];

function scheduleText(a) {
  const parts = [a.at ? "at " + a.at : everyText(a)];
  for (const entry of a.on || []) {
    if (entry.folder) {
      const path = entry.folder.split(/[\\/]/).filter(Boolean);
      if (/[*?\[]/.test(path.at(-1))) path.pop();
      parts.push("when a file lands in " + (path.at(-1) || entry.folder));
    }
    if (entry.page) parts.push("when " + entry.page + " changes");
    if (entry.after) parts.push("after " + entry.after);
  }
  return parts.filter(Boolean).join(" or ");
}

function everyText(a) {
  const raw = a.every_raw || "";
  const m = raw.match(/^(\d+)([smhd])$/);
  if (!m) return raw ? "every " + raw : "";
  const unit = { s: "second", m: "minute", h: "hour", d: "day" }[m[2]];
  return m[1] === "1" ? `every ${unit}` : `every ${m[1]} ${unit}s`;
}
function kb(n) { return n > 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " KB"; }
function mediaUrl(agent, file) { return `/api/agents/${encodeURIComponent(agent)}/media/${encodeURIComponent(file)}`; }
function section(parent, title, open) {
  const d = el("details", "section");
  d.open = !!open;
  d.appendChild(el("summary", null, title));
  parent.appendChild(d);
  return d;
}
function btn(text, cls, fn) {
  const b = el("button", cls || null, text);
  b.onclick = (e) => {
    e.stopPropagation();
    const was = b.textContent;
    Promise.resolve(fn(b)).catch((err) => { toast(err.message); if (b.disabled) { b.disabled = false; b.textContent = was; } });   // it can be tapped again
  };
  return b;
}
function toast(text) {
  const t = el("div", "toast", text);
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}

// ── tabs ─────────────────────────────────────────────────────────────────
let currentTab = "chat";
function showTab(name) {
  if (name !== "chat") conversation?.stop();
  currentTab = name; document.body.dataset.tab = name;
  for (const s of document.querySelectorAll(".tab")) s.hidden = s.id !== "tab-" + name;
  for (const b of document.querySelectorAll("#tabs button")) b.classList.toggle("on", b.dataset.tab === name);
  store("tab", name);
  const load = { agents: loadDashboard, media: loadMedia, system: loadSystem }[name];
  if (load) load().catch((e) => toast(e.message));
  if (name === "chat") { logEl.scrollTop = logEl.scrollHeight; refreshHome().catch(() => {}); }
}

// ── viewer: one video / image / file, full screen ────────────────────────
function openViewer(title, build) {
  $("viewer-title").textContent = title;
  const body = $("viewer-body");
  body.textContent = "";
  build(body);
  $("viewer").hidden = false;
}
function closeViewer() {
  for (const v of $("viewer-body").querySelectorAll("video")) v.pause();
  $("viewer").hidden = true;
}
function metaBlock(parent, meta) {
  if (!meta || !Object.keys(meta).length) { parent.appendChild(el("p", "muted", "No prompt saved for this one.")); return; }
  const box = el("div", "meta");
  if (meta.tool) box.appendChild(el("div", "badge", meta.tool));
  if (meta.engine) box.appendChild(el("div", "badge", meta.engine));
  if (meta.lines) {
    box.appendChild(el("h4", null, "Script"));
    const ol = el("ol");
    for (const l of meta.lines) ol.appendChild(el("li", null, l));
    box.appendChild(ol);
  }
  for (const [k, label] of [["prompt", "Prompt"], ["scenes", "Scenes"], ["motion", "Motion"], ["title", "Title"], ["price", "Price"],
                            ["cta", "Call to action"], ["voice", "Voice"], ["style", "Style"], ["seconds", "Length (s)"],
                            ["source", "Source photo"], ["image", "Start image"], ["made", "Made"]]) {
    if (meta[k] === undefined || meta[k] === "" || meta[k] === null) continue;
    box.appendChild(el("h4", null, label));
    const v = Array.isArray(meta[k]) ? meta[k].join("\n") : String(meta[k]);
    if (/^https?:\/\//.test(v)) { const a = el("a", "src", v); a.href = v; a.target = "_blank"; a.rel = "noopener noreferrer"; box.appendChild(a); }
    else box.appendChild(el("p", "pre", v));
  }
  parent.appendChild(box);
}
// Download without leaving the app: on a phone, the share sheet (Save Video / Save to Files); elsewhere a
// blob download. A plain <a download> opens the file inside the home-screen app, with no way back.
async function shareFile(file) {           // true when shared or cancelled; false when the tap had expired
  try { await navigator.share({ files: [file] }); } catch (e) {
    if (e.name === "NotAllowedError") return false;
    if (e.name !== "AbortError") throw e;
  }
  return true;
}
async function saveFile(url, name, button) {
  if (button && button._file) {
    const f = button._file;
    button._file = null; button.textContent = "Download";
    return shareFile(f);
  }
  toast("Preparing " + name + "…");
  const r = await fetch(url, { credentials: "same-origin" });
  if (!r.ok) throw new Error("download failed (" + r.status + ")");
  const blob = await r.blob();
  const file = new File([blob], name, { type: blob.type || "application/octet-stream" });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    if (!(await shareFile(file)) && button) {   // the phone wants a fresh tap for the share sheet
      button._file = file; button.textContent = "Tap to save"; toast("Ready: tap “Tap to save”");
    }
    return;
  }
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}
function downloadButton(url, name) {
  const b = el("button", "button", "Download");
  b.dataset.url = url; b.dataset.name = name;
  b.onclick = (e) => { e.preventDefault(); saveFile(b.dataset.url, b.dataset.name, b).catch((err) => toast(err.message)); };
  return b;
}
function openMedia(agent, m) {
  openViewer(m.meta && m.meta.title || m.file, (body) => {
    const src = mediaUrl(agent, m.file);
    if (m.kind === "audio") {
      const a = el("audio", "media"); a.src = src; a.controls = true; a.autoplay = true; body.appendChild(a);
    } else if (m.kind === "model") {
      body.appendChild(modelView(src, m.poster ? mediaUrl(agent, m.poster) : ""));
    } else if (m.kind === "video") {
      const v = el("video", "media big");
      v.src = src; v.controls = true; v.playsInline = true; v.loop = true; v.autoplay = true;
      if (m.poster) v.poster = mediaUrl(agent, m.poster);
      body.appendChild(v);
    } else {
      const i = el("img", "media big"); i.src = src; i.alt = m.file; body.appendChild(i);
    }
    // flaws the check found but no take could fix (make_ad's "unresolved"): check these shots before posting
    if (m.meta?.draft && m.meta.ai_generated)
      body.appendChild(el("p", "muted small", "AI-generated draft. Review before posting and enable the platform AI label."));
    const unfixed = (m.meta || {}).unresolved || [];
    if (unfixed.length) body.appendChild(el("p", "small", "⚠ Check before posting: " +
      unfixed.map(u => `shot ${u.shot} (${u.of}): ${u.problem}`).join(" · ")));
    // SyncNet's verdict on the kept take of each talking shot (make_ad's "lipsync")
    const lipText = l => !l || !l.length ? "" : l.every(s => s.ok) ? "Lip sync checked: in sync"
      : "Lip sync weak in shot " + l.filter(s => !s.ok).map(s => s.shot).join(", ");
    const lips = el("p", "muted small", lipText(m.versions ? m.versions[0].lipsync : (m.meta || {}).lipsync));
    if (m.versions && m.versions.length > 1) {            // the same ad with different opening hooks
      const vers = el("div", "chips");
      m.versions.forEach((x, k) => {
        const weak = x.lipsync && x.lipsync.some(s => !s.ok);
        const c = el("button", "chip" + (k === 0 ? " on" : ""), `Hook ${k + 1}` + (weak ? " ⚠" : ""));
        c.title = x.hook || x.file;
        c.onclick = () => {
          const v = body.querySelector("video");
          v.src = mediaUrl(agent, x.file); if (x.poster) v.poster = mediaUrl(agent, x.poster);
          dl.dataset.url = v.src; dl.dataset.name = x.file; dl._file = null; dl.textContent = "Download"; hook.textContent = x.hook || ""; lips.textContent = lipText(x.lipsync);
          vers.querySelectorAll(".chip").forEach((b, j) => b.classList.toggle("on", j === k));
        };
        vers.appendChild(c);
      });
      body.appendChild(vers);
    }
    const hook = el("p", "muted small", (m.versions && m.versions[0].hook) || "");
    if (m.versions) body.appendChild(hook);
    if (lips.textContent) body.appendChild(lips);
    const row = el("div", "btns");
    const dl = downloadButton(src, m.file);
    row.appendChild(dl);
    if (m.kind === "image") row.appendChild(btn("Animate", "primary", async () => {
      const response = await fetch(src, {credentials: "same-origin"});
      if (!response.ok) throw new Error("Could not open this photo");
      await studioReference(await response.blob());
      closeViewer();
      if (currentTab !== "media") showTab("media");
      setKind("clip");
      $("studio").open = true;
      $("studio").scrollIntoView();
      $("s-prompt").focus();
    }));
    body.appendChild(row);
    body.appendChild(el("p", "muted small", `${agent === "_" ? "main workspace" : "@" + agent} · ${when(m.ts)} · ${kb(m.size)} · ${m.file}`));
    metaBlock(body, m.meta);
  });
}
let viewerLoad = null;
function modelView(src, poster) {          // <model-viewer> (Apache-2.0), loaded the first time a model opens
  viewerLoad = viewerLoad || new Promise((ok, bad) => {
    const s = document.createElement("script"); s.type = "module"; s.src = "/model-viewer.js";
    s.onload = ok; s.onerror = bad; document.head.appendChild(s);
  });
  const mv = document.createElement("model-viewer");
  mv.className = "media big model";
  for (const [k, v] of [["src", src], ["poster", poster], ["camera-controls", ""], ["auto-rotate", ""],
                        ["shadow-intensity", "1"], ["touch-action", "pan-y"]]) if (v !== undefined) mv.setAttribute(k, v);
  viewerLoad.catch(() => toast("The 3D viewer did not load; use Download"));
  return mv;
}
function thumb(agent, m, withAgent) {
  const t = el("button", "thumb");
  if (m.kind === "audio") {
    t.appendChild(el("span", "play", "♪"));
  } else if (m.kind === "model") {
    if (m.poster) { const i = el("img"); i.src = mediaUrl(agent, m.poster); i.loading = "lazy"; t.appendChild(i); }
    t.appendChild(el("span", "play", "3D"));
  } else if (m.kind === "video") {
    const i = el("img"); i.src = mediaUrl(agent, m.poster); i.loading = "lazy"; t.appendChild(i);
    t.appendChild(el("span", "play", "▶"));
  } else {
    const i = el("img"); i.src = mediaUrl(agent, m.file); i.loading = "lazy"; t.appendChild(i);
  }
  const cap = (m.meta && (m.meta.title || (m.meta.lines && m.meta.lines[0]) || m.meta.prompt)) || m.file;
  if (m.versions && m.versions.length > 1) t.appendChild(el("span", "count", `${m.versions.length} hooks`));
  t.appendChild(el("span", "cap", (withAgent && agent !== "_" ? "@" + agent + " · " : "") + cap));
  for (const i of t.querySelectorAll("img")) i.onerror = () => i.remove();      // a file that is gone: its name, not a question mark
  t.onclick = () => openMedia(agent, m);
  return t;
}

// ── Today tab: what waits for you, and one agent's page behind its name ─────────────────────────────
let agentData = { agents: [], models: [] }, editing = null, openAgent = null;

async function loadDashboard() {
  await Promise.all([loadDigest(), loadMessages(),
    loadBoard()]);
}

// a text box with Send, for a new message to an agent or an answer to one
function messageBox(path, placeholder, done) {
  const box = el("div", "editor"), ta = el("textarea");
  ta.rows = 2; ta.placeholder = placeholder; ta.setAttribute("aria-label", placeholder);
  const post = (wake) => async (b) => {
    if (!ta.value.trim()) return;
    b.disabled = true;
    try { toast((await api("POST", path, { text: ta.value, wake })).text); ta.value = ""; done(); }
    finally { b.disabled = false; }
  };
  const row = el("div", "btns");
  row.appendChild(btn("Send", "primary", post(false)));
  row.appendChild(btn("Send and run now", null, post(true)));
  box.append(ta, row);
  return box;
}

// the last 24 hours in one line; tap it for what failed and what got done
async function loadDigest() {
  const d = await api("GET", "/api/digest"), box = $("dash-digest"), open = !!box.querySelector("details[open]");
  box.textContent = "";
  const waiting = d.waiting.length + d.approvals.length, good = d.done.reduce((n, j) => n + j.runs - j.failures, 0);
  if (!waiting && !d.failed.length && !good) return;
  const c = el("details", "card digest"), row = (text, cls) => c.appendChild(el("p", cls || "post-text", text));
  c.open = open;
  c.appendChild(el("summary", null, `Last 24 hours: ${waiting} waiting for you · ${d.failed.length} failed · ${good} runs done`));
  for (const a of d.approvals)
    c.appendChild(btn(`Approve ${a.tool}? Open the chat`, "primary", async () => { showTab("chat"); await openSession(a.session); }));
  for (const j of d.failed) row(`✗ ${j.job}, ${j.failures} of ${j.runs} runs${j.ok ? ", working again" : ""}: ${j.why}`, "bad");
  for (const j of d.done) row(`✓ ${j.job}: ${j.said || "nothing to report"}`);
  box.appendChild(c);
}

// what agents sent or asked you; an answer goes to the agent's inbox
async function loadMessages() {
  const { messages } = await api("GET", "/api/messages"), box = $("dash-messages");
  if (box.contains(document.activeElement) && document.activeElement.value) return;      // don't wipe a half-written answer
  box.textContent = "";
  const again = () => loadMessages().catch(() => {});
  for (const m of messages) box.appendChild(messageCard(m, again));
}
function messageCard(m, again) {
  const c = el("div", "card post"), path = `/api/messages/${encodeURIComponent(m.id)}`;
  const agent = people.some((p) => p.who === "@" + m.from);
  c.appendChild(el("div", "muted small", `${m.question ? "Question" : "Message"} from ${agent ? person("@" + m.from).name : m.from} · ${when(m.ts)}`));
  if (m.quote) c.appendChild(el("p", "muted small", "You wrote: " + m.quote));
  c.appendChild(el("p", "post-text", m.text));
  const act = (body) => async () => { try { toast((await api("POST", path, body)).text); } finally { again(); } };
  if (m.options) {
    const row = el("div", "options");
    m.options.forEach((o, i) => row.appendChild(btn(o, "primary", act({ option: i }))));
    c.appendChild(row);
  }
  if (agent) c.appendChild(messageBox(path, m.options ? "Or answer in your own words" : "Reply", again));
  c.appendChild(btn("Dismiss", "link", act({ dismiss: true })));
  return c;
}

// the tasks agents and you share; reopening one takes it from whoever has it
async function loadBoard() {
  const { tasks } = await api("GET", "/api/board"), box = $("dash-board"), open = !!box.querySelector("details[open]");
  if ([...box.querySelectorAll("textarea")].some((t) => t.value)) return;      // don't wipe what you are typing
  box.textContent = "";
  const again = () => loadBoard().catch(() => {});
  const by = (n) => (n.includes(" ") || n === "you" ? n : "@" + n);
  const field = (path, placeholder, label, needed) => {
    const row = el("div", "editor"), ta = el("textarea");
    ta.rows = 2; ta.placeholder = placeholder; ta.setAttribute("aria-label", placeholder);
    row.append(ta, btn(label, "primary", async (b) => {
      if (needed && !ta.value.trim()) return;
      b.disabled = true;
      try { toast((await api("POST", path, { text: ta.value })).text); ta.value = ""; again(); } finally { b.disabled = false; }
    }));
    return row;
  };
  const c = el("details", "card digest"), n = (s) => tasks.filter((t) => t.status === s).length;
  c.open = open;
  c.appendChild(el("summary", null, tasks.length ? `Board: ${n("open")} open · ${n("doing")} in progress · ${n("waiting")} waiting for you` : "Board: no tasks yet"));
  c.appendChild(field("/api/board", "A task for any agent", "Add task", true));
  const done = tasks.filter((t) => t.status === "done").sort((a, b) => b.ts.localeCompare(a.ts)).slice(0, 10);
  for (const t of [...["waiting", "doing", "open"].flatMap((s) => tasks.filter((x) => x.status === s)), ...done]) {
    const row = el("div", "task"), who = t.who ? ` · ${by(t.who)} ${t.ts}` : "";
    row.appendChild(el("div", "muted small", `${t.id} · ${t.status}${who}${t.author === "you" ? "" : ` · from ${by(t.author)}`}`));
    row.appendChild(el("p", "post-text", t.text));
    for (const x of t.notes) row.appendChild(el("p", "muted small", x));
    const path = `/api/board/${encodeURIComponent(t.id)}`;
    if (t.status === "waiting") row.appendChild(field(path, "Your answer, for the next agent", "Open it again", false));
    else if (t.status !== "open") row.appendChild(btn(t.status === "doing" ? "Take it back" : "Open it again", "link", async () => { toast((await api("POST", path, {})).text); again(); }));
    c.appendChild(row);
  }
  box.appendChild(c);
}


let liveTimer = null;
function hms(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }); }
function liveLine(e) {
  const row = el("div", "live-row " + e.kind);
  row.appendChild(el("span", "t", hms(e.ts)));
  const body = el("div", "b");
  if (e.kind === "start") body.appendChild(el("span", null, "▶ Shift started"));
  if (e.kind === "assistant") {
    if (e.thinking) body.appendChild(el("p", "think", "💭 " + e.thinking));
    if (e.text) body.appendChild(el("p", "say", "💬 " + e.text));
    for (const c of e.calls || []) body.appendChild(el("p", "call", `🔧 ${c.name} ${c.args}`));
  }
  if (e.kind === "tool") body.appendChild(el("p", "res" + (e.error || e.decision !== "do" ? " bad" : ""),
      `${e.error || e.decision !== "do" ? "✗" : "↳"} ${e.name}${e.decision !== "do" ? " (" + e.decision + ")" : ""}: ${e.content}`));
  if (e.kind === "error" || e.kind === "notice") body.appendChild(el("p", "res bad", "⚠ " + (e.error || e.text)));
  if (e.kind === "end") body.appendChild(el("p", "say", `■ Finished (${e.stop})${e.text ? ": " + e.text : ""}`));
  row.appendChild(body);
  return e.kind === "thinking" ? null : row;
}
async function loadLive(name, box) {
  const d = await api("GET", `/api/agents/${encodeURIComponent(name)}/live`);
  if (openAgent !== name) return;
  box.textContent = "";
  if (d.running) box.appendChild(el("div", "live-now", "● " + (d.now || "Working")));
  if (d.stage && (d.running || d.stage.stage !== "Done"))
    box.appendChild(el("p", "muted small", `Video ${d.stage.ad}: ${d.stage.stage} (${hms(d.stage.ts)})`));
  if (!d.events.length) box.appendChild(el("p", "muted", "No live record yet: it starts with the next run."));
  const list = el("div", "live");
  for (const e of d.events.slice(-80)) { const r = liveLine(e); if (r) list.appendChild(r); }
  box.appendChild(list);
  clearTimeout(liveTimer);
  if (d.running) liveTimer = setTimeout(() => { if (openAgent === name) loadLive(name, box).catch(() => {}); }, 5000);
}

async function runNow(name, b, job) {             // job: its exact name in the schedule, an agent or not
  if (b) { b.disabled = true; b.textContent = "Starting…"; }
  const r = await api("POST", `/api/agents/${encodeURIComponent(name)}/run`, job ? { exact: true } : {});
  const full = job ? name : "@" + name;
  toast(r.running && r.running !== full ? `Queued: starts after ${r.running} finishes` : `${full} starts within a minute`);
  setTimeout(() => refreshHome().catch(() => {}), 5000);
}

async function showAgent(name) {
  openAgent = name;
  const [a, st] = await Promise.all([api("GET", "/api/agents/" + encodeURIComponent(name)), api("GET", "/api/state")]);
  if (openAgent !== name) return;              // another name was tapped meanwhile
  const page = $("agent-page");
  page.textContent = "";

  const head = el("div", "card");
  const badges = el("div", "badges");
  badges.appendChild(el("span", "badge", a.model ? brainLabel(a.model) : "Default brain"));
  const schedule = scheduleText(a);
  if (schedule) badges.appendChild(el("span", "badge hot", schedule + (a.next && !a.running ? " · next " + untilText(a.next) : "")));
  if (a.running) badges.appendChild(el("span", "badge run", "running now"));
  if (a.isolated) badges.appendChild(el("span", "badge", "🔒 sealed: own files only"));
  if (a.auto) badges.appendChild(el("span", "badge", "works on its own"));
  head.appendChild(badges);
  const btns = el("div", "btns");
  if (schedule) btns.appendChild(btn(a.running ? "Running…" : "Run now", "primary", (b) => runNow(a.name, b)));
  btns.appendChild(btn("Edit", null, () => openForm(a)));
  head.appendChild(btns);
  head.appendChild(el("p", "muted small", "Folder: " + a.workspace_path));
  page.appendChild(head);

  if (!a.isolated && (a.can_act || schedule)) {
    const write = section(page, "Leave a message", false);
    write.appendChild(el("p", "muted small", schedule ? "It reads this when its next run starts." : "It starts on this as soon as the model is free."));
    write.appendChild(messageBox(`/api/agents/${encodeURIComponent(a.name)}/message`, `Message for @${a.name}`, () => {}));
  }

  const liveSec = section(page, a.running ? "● Live now" : "Last run, step by step", a.running);
  const liveBox = el("div");
  liveSec.appendChild(liveBox);
  const fetchLive = () => loadLive(a.name, liveBox).catch((e) => toast(e.message));
  if (a.running) fetchLive(); else liveSec.addEventListener("toggle", () => { if (liveSec.open) fetchLive(); }, { once: true });

  // media first: it's what you came to see
  const media = section(page, `Made by @${a.name} (${a.media_items.length})`, true);
  if (!a.media_items.length) media.appendChild(el("p", "muted", "Nothing yet."));
  const grid = el("div", "grid");
  for (const m of a.media_items) grid.appendChild(thumb(a.name, m, false));
  media.appendChild(grid);

  const runs = section(page, `Runs (${a.runs.length})`, true);
  if (!a.runs.length) runs.appendChild(el("p", "muted", "No scheduled runs yet."));
  for (const r of a.runs) {
    const d = el("details", "run " + (r.ok ? "ok" : "fail"));
    d.appendChild(el("summary", null, `${r.ok ? "✓" : "✗"} ${whenIso(r.ts)} · ${Math.round(r.seconds)} s`));
    d.appendChild(el("p", "pre", String(r.result || r.error || "").replace(/^done:\s*/, "")));
    runs.appendChild(d);
  }

  const prompt = section(page, "Prompt", false);
  if (a.task) { prompt.appendChild(el("h4", null, "Each run it is told")); prompt.appendChild(el("p", "pre", a.task)); }
  prompt.appendChild(el("h4", null, "Instructions"));
  prompt.appendChild(el("p", "pre", a.role));
  if (a.tools) { prompt.appendChild(el("h4", null, "Tools")); prompt.appendChild(el("p", "pre", a.tools.join(", "))); }
  prompt.appendChild(btn("Edit prompt & settings", "wide", () => openForm(a)));

  if (a.memory.length) {
    const mem = section(page, "Memory", false);
    for (const f of a.memory) mem.appendChild(fileEditor(a.name, f));
  }

  const chats = section(page, "Conversations", false);
  const mine = st.sessions.filter((s) => s.model === "@" + a.name);
  if (!mine.length) chats.appendChild(el("p", "muted", "None yet."));
  for (const s of mine.slice(0, 30)) {
    const row = el("button", "row-btn", `${when(s.updated)} · ${s.first || "(scheduled run)"}`);
    row.onclick = () => { closeProfile(); openSession(s.id).catch((e) => notice(e.message)); };
    chats.appendChild(row);
  }

  const files = section(page, `Files (${a.files.length} newest)`, false);
  for (const f of a.files) {
    const row = el("button", "row-btn", `${f.path}  ·  ${when(f.ts)}`);
    row.onclick = () => openFile(a.name, f.path).catch((e) => toast(e.message));
    files.appendChild(row);
  }
}

function fileEditor(agent, f) {
  const box = el("div", "editor");
  box.appendChild(el("h4", null, f.path + (f.missing ? "  (not written yet)" : "  · " + when(f.ts))));
  const ta = el("textarea");
  if (f.truncated) {                            // only its beginning came: saving that would cut off the rest
    box.append(el("p", "muted small", "Too long to change here: this is the first 200 KB."), el("pre", "file", f.text));
    return box;
  }
  ta.value = f.text || ""; ta.rows = Math.min(18, Math.max(5, (f.text || "").split("\n").length + 1));
  box.appendChild(ta);
  box.appendChild(btn("Save", null, async (b) => {
    b.disabled = true;
    try { await api("POST", `/api/agents/${encodeURIComponent(agent)}/file`, { path: f.path, text: ta.value }); toast("Saved " + f.path); }
    finally { b.disabled = false; }
  }));
  return box;
}

async function openFile(agent, path) {
  const f = await api("GET", `/api/agents/${encodeURIComponent(agent)}/file?path=${encodeURIComponent(path)}`);
  openViewer(path.split("/").pop(), (body) => {
    body.append((!f.truncated && drawing(path, f.text)) || "", el("p", "muted small", path + (f.truncated ? " (first 200 KB)" : "")));
    if (f.truncated) body.appendChild(el("pre", "file", f.text));
    else body.appendChild(fileEditor(agent, f));
  });
}

// ── Media tab ────────────────────────────────────────────────────────────
let mediaItems = [], mediaAgent = "", galleryTimer, galleryRequest = 0;
async function loadMedia() {
  loadStudio().catch((e) => toast(e.message));
  await loadGallery();
}
async function loadGallery(background = false) {
  const request = ++galleryRequest;
  clearTimeout(galleryTimer);
  let items;
  try {
    items = (await api("GET", "/api/media")).items;
  } finally {
    if (request === galleryRequest && currentTab === "media")
      galleryTimer = setTimeout(() => {
        if (currentTab === "media") loadGallery(true).catch(() => {});
      }, 30000);
  }
  if (request !== galleryRequest || (background && JSON.stringify(items) === JSON.stringify(mediaItems))) return;
  mediaItems = items;
  drawGallery();
}
function drawGallery() {
  const agents = [...new Set(mediaItems.map((m) => m.agent))];
  if (!agents.includes(mediaAgent)) mediaAgent = "";
  const chips = $("media-filter");
  chips.textContent = "";
  for (const a of ["", ...agents]) {
    const c = el("button", "chip" + (a === mediaAgent ? " on" : ""), a ? (a === "_" ? "main" : "@" + a) : "All");
    c.onclick = () => { mediaAgent = a; drawGallery(); };
    chips.appendChild(c);
  }
  const grid = $("media-grid");
  grid.textContent = "";
  const rows = mediaItems.filter((m) => !mediaAgent || m.agent === mediaAgent);
  if (!rows.length) grid.appendChild(el("p", "muted", "Nothing made yet."));
  for (const m of rows) grid.appendChild(thumb(m.agent, m, true));
}

// ── Studio: make an ad from the phone ────────────────────────────────────
const CAMS = ["push in", "handheld", "orbit", "macro", "dolly", "pov", "crash zoom", "pull back", "tilt up", "fpv", "static", "talk"];
let studioPhotos = [], studioTimer = null, studioWhere = "";
function studioForm() {
  const v = (id) => $(id).value.trim();
  return { images: studioPhotos, image_urls: v("s-urls"), title: v("s-title"), price: v("s-price"), about: v("s-about"),
           idea: v("s-idea"), style: $("s-style").value, look: $("s-look").value, lines: v("s-lines"), hooks: v("s-hooks"), scenes: v("s-scenes"), voice: v("s-voice"), music: v("s-music"),
           caption: v("s-caption"), hashtags: v("s-tags").split(/[\s,]+/).filter(Boolean), to: $("s-to").value };
}
function showStudioPhotos() {
  const box = $("s-photos");
  box.textContent = "";
  studioPhotos.forEach((b64, i) => {
    const t = el("button", "ph");
    const im = el("img"); im.src = "data:image/jpeg;base64," + b64; t.appendChild(im);
    t.appendChild(el("span", "x", "×"));
    t.onclick = () => { studioPhotos.splice(i, 1); showStudioPhotos(); };
    box.appendChild(t);
  });
}
async function studioDraft(b) {
  b.disabled = true; b.textContent = "Writing… (about a minute)";
  try {
    const d = await api("POST", "/api/studio/draft", studioForm());
    if (d.title && !$("s-title").value.trim()) $("s-title").value = d.title;
    if (d.about && !$("s-about").value.trim()) $("s-about").value = d.about;
    if (d.price && !$("s-price").value.trim()) $("s-price").value = d.price;
    $("s-lines").value = d.lines.join("\n"); $("s-hooks").value = d.hooks.join("\n");
    $("s-scenes").value = d.scenes.join("\n"); $("s-voice").value = d.voice; $("s-music").value = d.music;
    $("s-caption").value = d.caption; $("s-tags").value = d.hashtags.map((t) => t.startsWith("#") ? t : "#" + t).join(" ");
    toast((d.style ? `Drafted as: ${d.style}. ` : "Drafted. ") + "Change anything you like, then Make video.");
    if (d.claims && d.claims.length) alert("Check before you make it:\n\n" + d.claims.join("\n\n"));
  } finally { b.disabled = false; b.textContent = "✨ Write it for me"; }
}
const KINDS = {
  cut: ["✂️ Edit my clips", "Your own videos and one sentence → a finished vertical video: your PC watches them, writes the script, picks the moments, and adds the voice, captions, pop-ups and music.",
        "What should it be?", "make it funny, start with the fall, end with: link in bio", "✂️ Edit it",
        "Queued. The finished video shows below."],
  reel: ["🎞️ Copy a reel", "Send a video you like. Your PC takes it apart: style, hook, story, turn, cuts, beat. Then it writes a new story of your own in that style, filmed or animated, for you to change before anything is made.",
         "What should yours be about? (optional)", "a woman and her guitar, just before the biggest show of her life", "🎞️ Take it apart",
         "Queued. The breakdown and the plan show below in a few minutes."],
  film: ["🎥 Film", "Tell the idea in your own words. The crew plans the cast, light, lens, shots and sound; you change what you like, see a still of every shot, touch it up, then film it.",
         "Your idea", "a tired waitress and a truck driver, late at night, something small and kind happens", "🖼️ Make the stills",
         "Queued. The stills show below first, so you can change them before filming."],
  animation: ["✏️ Animation", "A complete animated video drawn in code by your own model: explainers, stick figures, loops, tiny worlds. 15-40 min.",
         "Your idea", "an octopus has three hearts, and one stops when it swims", "✏️ Animate it",
         "Queued. The coding agent draws it; it shows below when it's done."],
  ad: ["🎬 Ad", "Your product photo or store link → a finished short ad: scenes, camera moves, voice, music. 15-30 min."],
  photo: ["Product photo", "Use one product per photo. Describe its new setting and check the result before animating.",
          "Describe the new setting", "On a cafe table by a rainy window, cool morning light", "Make product photo",
          "Queued a new setting."],
  clip: ["Clip", "Animate one vertical photo with local LTX. Five seconds of motion, ready to edit.",
         "Describe the movement", "Slow sideways camera slide. Keep the whole bear in view.", "Make clip",
         "Queued a five-second clip."],
  voice: ["Voiceover", "Create a WAV with a local voice. Put each phrase on a new line for timing.",
          "Narration (800 characters max)", "Save the seat by the window.", "Make voiceover",
          "Queued a voiceover."],
  image: ["🖼️ Image", "A photo-real picture from a description, a few seconds each. Pick a taught product to show it exactly.",
          "Describe the picture", "a red rose bear on a café table, morning light, phone photo", "🖼️ Make image",
          "Queued. Images take under a minute."],
  "3d": ["🧊 3D", "A product photo or link → a textured 3D model (.glb) you can spin, download, and use in games or Shopify. 3-5 min."],
  music: ["🎵 Music", "An instrumental or a sung song (add lyrics). For ads, intros, games. About a minute.",
          "Describe the music", "upbeat summer pop, female vocal, acoustic guitar, 118 bpm", "🎵 Make music",
          "Queued. Music takes about a minute."],
  train: ["🎓 Teach", "8-30 photos (or a store link) of one product → the image model learns it, for consistent images. ~45 min."],
  game: ["🎮 Game", "The coding agent builds a small game with Godot, play-tests it with a bot, and exports a version you can play here. Up to an hour or two.",
         "Describe the game", "tap to jump between lanes and dodge falling rose petals; score goes up each second", "🎮 Make game",
         "Queued. The coding agent is on it; it shows below when it's playable."],
};
let studioRef = "", studioReel = null, studioClips = [], studioLike = null;
const fileBase64 = (file) => new Promise((ok, no) => {
  const r = new FileReader();
  r.onload = () => ok(r.result.slice(r.result.indexOf(",") + 1)); r.onerror = () => no(new Error("The video could not be read."));
  r.readAsDataURL(file);
});
async function sendClips(b) {               // one at a time: together they would be too large for one request
  const names = [];
  for (const [i, f] of studioClips.entries()) {
    b.textContent = `Sending ${i + 1} of ${studioClips.length}…`;
    names.push((await api("POST", "/api/studio/clip", { video: await fileBase64(f) })).clip);
  }
  return names;
}
async function sendReel(b) {
  const link = $("s-reel-link").value.trim();
  if (!studioReel && !link) throw new Error("Paste the link or choose the video first.");
  b.disabled = true;
  const said = b.textContent;
  b.textContent = "Sending…";
  try {
    await api("POST", "/api/studio/reel", { ...(link ? { link } : { video: await fileBase64(studioReel) }), idea: $("s-prompt").value.trim(), product: $("s-placed").value, to: $("s-to").value });
    studioReel = null; $("s-reel-pick").value = ""; $("s-reel-link").value = ""; $("s-reel-name").textContent = "Sent.";
    $("studio").open = false;
    toast(KINDS.reel[5]);
    await loadStudio();
  } finally { b.disabled = false; b.textContent = said; }
}
function useReelPlan(j) {                // its plan opens in the Film room, where everything can be changed
  filmBrief = j.brief;
  if (j.bpm >= 50 && j.bpm <= 200) $("s-bpm").value = j.bpm;
  setKind("film");
  $("studio").open = true;
  $("s-brief").scrollIntoView({ behavior: "smooth", block: "start" });
}
function useReelStory(j) {               // the story opens in the Animation room: every line can be changed before it is drawn
  setKind("animation");
  $("s-prompt").value = j.story.order; studioLike = { id: j.id, title: j.story.title };
  $("s-code-style").value = j.story.style;
  const lengths = [...$("s-anim-seconds").options].map((o) => +o.value);
  $("s-anim-seconds").value = lengths.reduce((a, b) => Math.abs(b - j.story.seconds) < Math.abs(a - j.story.seconds) ? b : a);
  $("s-narrator").checked = true;
  $("studio").open = true;
  $("s-prompt").scrollIntoView({ behavior: "smooth", block: "center" });
}
async function studioReference(file) {
  studioRef = await shrink(file, 2048);
  const image = el("img");
  image.alt = "Selected reference";
  image.src = "data:image/jpeg;base64," + studioRef;
  const clear = btn("", "thumb", () => { studioRef = ""; $("s-ref").replaceChildren(); });
  clear.setAttribute("aria-label", "Remove reference");
  clear.append(image, el("span", "cap", "Remove"));
  $("s-ref").replaceChildren(clear);
}
let studioKind = "ad", studioShots = {};
const studioShot = { photo: {}, clip: {} };
function showShots() {                    // one row per control; tap to choose, tap again to clear
  const box = $("s-shot"), chosen = studioShot[studioKind];
  box.textContent = "";
  let tile = 0;
  for (const [group, names] of Object.entries(chosen ? studioShots[studioKind] || {} : {})) {
    const row = el("div", "shot-row");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", group);
    for (const name of names) {
      const b = btn("", "shot", () => {
        chosen[group] = chosen[group] === name ? "" : name;
        for (const x of row.children) x.setAttribute("aria-pressed", String(x.dataset.name === chosen[group]));
      });
      b.dataset.name = name;
      b.setAttribute("aria-pressed", String(chosen[group] === name));
      if (studioKind === "photo") {
        const pic = el("span", "shot-pic");
        pic.style.backgroundPositionX = -78 * tile++ + "px";
        b.append(pic);
      }
      b.append(el("span", null, name));
      row.append(b);
    }
    box.append(el("div", "shot-name", group[0].toUpperCase() + group.slice(1)), row);
  }
}
const studioPrompts = new Map();
function setKind(k) {
  studioPrompts.set(studioKind, $("s-prompt").value);
  studioKind = k;
  $("s-prompt").value = studioPrompts.get(k) || "";
  document.querySelectorAll("#studio [data-for]").forEach((e) => { e.hidden = !e.dataset.for.split(" ").includes(k); });
  document.querySelectorAll("#s-kinds .chip").forEach((c) => c.classList.toggle("on", c.dataset.k === k));
  const d = KINDS[k];
  $("s-kind-note").textContent = d[1];
  if (d[2]) { $("s-prompt-label").textContent = d[2]; $("s-prompt").placeholder = d[3]; $("s-go").textContent = d[4]; }
  showShots();
  showBrief();
}
// ── the film crew: a plan to read and change before anything is made ──
let filmBrief = null, filmMoves = [];
function showBrief() {
  const box = $("s-brief");
  box.textContent = "";
  $("s-go").disabled = studioKind === "film" && !filmBrief;
  if (!filmBrief) return;
  const b = filmBrief;
  const edit = (label, holder, key, rows = 2) => {
    const f = el("label", "field"); f.appendChild(el("span", null, label));
    const t = el("textarea"); t.rows = rows; t.value = holder[key] || ""; t.oninput = () => { holder[key] = t.value; };
    f.appendChild(t); return f;
  };
  box.append(el("h3", null, b.title || "Your film"), el("p", null, b.logline || ""), el("p", "muted small", "Medium: " + b.medium));
  box.appendChild(btn("✋ Open the plan in 3D", "wide", () => openIn3d({ brief: b, tall: $("s-film-shape").value !== "wide", done: (kept) => { filmBrief = kept; showBrief(); toast("The plan is saved."); } })));
  const look = el("details"); look.appendChild(el("summary", null, "Cast, place and look"));
  for (const c of b.cast) look.appendChild(edit(c.id, c, "look"));
  look.append(edit("Place", b.place, "look"), edit("Light", b.place, "light"), edit("Lens", b.camera, "lens", 1), edit("Film and colour", b.camera, "palette", 1));
  box.appendChild(look);
  b.shots.forEach((s, i) => {
    const c = el("div", "shot-card");
    const head = el("div", "row"); head.appendChild(el("b", null, `${i + 1}. ${s.size}`));
    const pick = el("select"); pick.setAttribute("aria-label", "Camera move");
    for (const m of filmMoves) { const o = el("option", null, m); o.selected = m === s.move; pick.appendChild(o); }
    pick.onchange = () => { s.move = pick.value; if (s.camera) delete s.camera.to; };
    head.appendChild(pick); c.appendChild(head);
    c.append(edit("What happens", s, "action", 3), edit("Spoken words", s, "line", 1));
    if (b.shots.length > 1) c.appendChild(btn("Remove this shot", "link", () => { b.shots.splice(i, 1); showBrief(); }));
    box.appendChild(c);
  });
}
async function openIn3d(plan) {           // the 3D code is large, so it is fetched when somebody wants it
  (await import("/plan.js")).openPlan(plan);
}
async function planFilm(b) {
  const idea = $("s-prompt").value.trim();
  if (!idea) throw new Error("Tell the idea first.");
  b.disabled = true;
  const said = b.textContent;
  b.textContent = "The crew is planning… about a minute";
  try {
    const r = await api("POST", "/api/studio/brief", { idea, medium: $("s-medium").value, shots: +$("s-count").value, product: $("s-placed").value });
    filmBrief = r.brief;
    showBrief();
    $("s-brief").scrollIntoView({ behavior: "smooth", block: "start" });
  } finally { b.disabled = false; b.textContent = said; }
}
async function filmStep(j, what) {
  await api("POST", "/api/studio/film", { job: j.id, ...what });
  toast(what.step === "touch" ? "Queued: about a minute." : "Queued. It shows here while it's being made.");
  await loadStudio();
}
function filmCard(j) {                   // the stills to look at and change, then the film
  const box = el("div");
  if (j.opts && j.opts.filmed) {
    const g = el("div", "grid");
    for (const v of j.videos) g.appendChild(thumb(j.to, { file: v.file, poster: v.poster, kind: "video", meta: { title: v.hook || j.title }, size: 0, ts: j.finished }));
    box.appendChild(g);
    if (j.videos.length > 1) box.appendChild(el("p", "muted small", "To use a known song, post the version without music and add the song inside Instagram, TikTok or Facebook. Posts that sell something need music cleared for business."));
    return box;
  }
  const old = j.videos.filter((v) => v.redraw).map((v) => v.shot + 1);
  if (!j.videos.length) {                // only the plan is there: it was changed before anything was drawn
    box.append(el("p", "muted small", "The new plan is built. Watch it, change it again, or go on."), btn("🖼️ Draw the stills", "wide primary", () => filmStep(j, { step: "stills" }).catch((e) => toast(e.message))));
    return box;
  }
  box.appendChild(el("p", "muted small", "The first frame of every shot. Change what you don't like, then film it."));
  if (old.length) box.appendChild(btn(old.length > 1 ? `🖼️ Draw ${old.length} stills again` : `🖼️ Draw shot ${old[0]} again`, "wide primary", () => filmStep(j, { step: "stills" }).catch((e) => toast(e.message))));
  for (const v of j.videos) {
    const s = el("div", "still-card"), pic = el("img");
    pic.src = mediaUrl(j.to, v.file); pic.loading = "lazy"; pic.alt = `Shot ${v.shot + 1}`;
    pic.onclick = () => openMedia(j.to, { file: v.file, kind: "image", meta: { title: `${j.title}, shot ${v.shot + 1}` }, size: 0, ts: j.finished });
    s.append(pic, el("p", "small", `${v.shot + 1}. ${v.hook}`));
    if (v.redraw) s.appendChild(el("p", "bad small", "The plan of this shot changed. This is the old picture."));
    if (v.review) s.appendChild(el("p", "bad small", "Look closely: " + v.review));
    if (v.mock) s.appendChild(btn("▶ Camera and moves", "", () => openMedia(j.to, { file: v.mock, kind: "video", meta: { title: `Shot ${v.shot + 1}: the 3D plan` }, size: 0, ts: j.finished })));
    const row = el("div", "touch"), t = el("input");
    t.placeholder = "Change something: make her smile"; t.setAttribute("aria-label", `Change shot ${v.shot + 1}`);
    row.append(t, btn("Touch up", "", () => filmStep(j, { step: "touch", shot: v.shot, note: t.value }).catch((e) => toast(e.message))));
    if (!v.redraw) s.appendChild(row);
    box.appendChild(s);
  }
  if (!old.length) box.appendChild(btn("🎬 Film it", "wide primary", () => filmStep(j, { step: "shoot" }).catch((e) => toast(e.message))));
  return box;
}
// ── what's the word for …: pictures and terms instead of remembering names ──
let wordTimer = null, wordShelf = "";
const SHELVES = { light: "Light", colour: "Colour", texture: "Film look", size: "Shot size", angle: "Angle", lens: "Lens", composition: "Framing" };
function pickShelf(k) {                  // tap a shelf to look through it, tap it again to close it
  wordShelf = wordShelf === k ? "" : k;
  if (wordShelf) $("s-word").value = "";
  for (const c of $("s-shelves").children) c.setAttribute("aria-pressed", String(c.dataset.k === wordShelf)), c.classList.toggle("on", c.dataset.k === wordShelf);
  findWords().catch((e) => toast(e.message));
}
const wordQuestion = () => wordShelf ? "#" + wordShelf : $("s-word").value.trim();
async function findWords() {
  const q = wordQuestion(), box = $("s-words");
  box.classList.toggle("pictures", !!wordShelf);
  if (q.length < 3) { box.textContent = ""; return; }
  const r = await api("GET", "/api/words?q=" + encodeURIComponent(q));
  if (q !== wordQuestion()) return;                 // a newer question is on its way
  box.textContent = "";
  if (!r.words.length) box.appendChild(el("p", "muted small", "Nothing fits. Try other words: scary, expensive, old film, goes around."));
  for (const w of r.words) {
    const b = btn("", "word", () => {
      const t = $("s-prompt");
      t.value = t.value.replace(/[\s,]*$/, "") + (t.value.trim() ? ", " : "") + w.name;
      b.setAttribute("aria-pressed", "true");
      toast("Added: " + w.name);
    });
    if (w.pic) { const i = el("img"); i.src = "/book/" + w.pic; i.alt = ""; i.loading = "lazy"; b.appendChild(i); }
    const text = el("span", "word-text");
    text.append(el("b", null, w.name), el("small", null, w.see), el("small", "muted", "for " + w.use));
    b.appendChild(text); box.appendChild(b);
  }
}
async function studioQuick(b) {
  if (studioKind === "reel") return sendReel(b);
  b.disabled = true;
  const label = b.textContent;
  try {
    const kind = studioKind;
    const payload = { kind, prompt: $("s-prompt").value.trim(), to: $("s-to").value };
    if (kind === "image") Object.assign(payload, { product: $("s-product").value, shape: $("s-shape").value });
    if (kind === "music") Object.assign(payload, { lyrics: $("s-lyrics").value, seconds: +$("s-seconds").value });
    if (kind === "cut") {
      if (!studioClips.length) throw new Error("Choose your videos first.");
      if (!payload.prompt) throw new Error("Say in a sentence what it should be.");
      Object.assign(payload, { clips: await sendClips(b), seconds: +$("s-cut-seconds").value, voice: $("s-cut-voice").value, look: $("s-cut-look").value });
    }
    if (kind === "voice") payload.speaker = $("s-speaker").value;
    if (kind === "film") Object.assign(payload, { brief: filmBrief, shape: $("s-film-shape").value, music: $("s-film-music").value, bpm: +$("s-bpm").value || 0, prompt: (filmBrief && filmBrief.title) || payload.prompt });
    if (kind === "animation") Object.assign(payload, { like: studioLike && payload.prompt.startsWith(studioLike.title) ? studioLike.id : "", style: $("s-code-style").value, seconds: +$("s-anim-seconds").value, narrator: $("s-narrator").checked, shape: $("s-film-shape").value });
    if (kind === "photo" || kind === "clip") {
      if (!studioRef) throw new Error("Choose one photo.");
      payload.images = [studioRef];
      payload.shot = Object.fromEntries(Object.entries(studioShot[kind]).filter(([, name]) => name));
      if (kind === "photo") payload.photo_model = $("s-photo-model").value;
    }
    await api("POST", "/api/studio/quick", payload);
    $("studio").open = false;
    toast(KINDS[kind][5]);
    await loadStudio();
  } finally { b.disabled = false; b.textContent = label; }
}
async function studioQueue(b, path, msg) {
  b.disabled = true;
  try {
    await api("POST", path, studioForm());
    $("studio").open = false;
    toast(msg);
    await loadStudio();
  } finally { b.disabled = false; }
}
function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text).then(() => toast("Copied"));
  const t = el("textarea"); t.value = text; document.body.appendChild(t); t.select();
  try { document.execCommand("copy"); toast("Copied"); } catch (e) { toast("Select and copy it by hand"); }
  t.remove();
}
function videoKit(job, v, text) {
  const box = el("div", "kit");
  const src = mediaUrl(job.to, v.file);
  const th = el("button", "thumb");
  const im = el("img"); im.src = mediaUrl(job.to, v.poster || v.file.replace(/\.\w+$/, ".jpg")); im.loading = "lazy"; im.onerror = () => im.remove(); th.appendChild(im);
  th.appendChild(el("span", "play", "▶")); th.appendChild(el("span", "cap", v.hook));
  th.onclick = () => openMedia(job.to, { file: v.file, poster: v.poster, kind: "video", ts: job.finished, size: 0,
                                         meta: { title: job.title, lines: job.lines } });
  box.appendChild(th);
  const side = el("div", "kit-side");
  side.appendChild(el("p", "small", v.hook || ""));
  if (v.review?.length) {
    side.appendChild(el("strong", "", "Hold for review"));
    for (const note of v.review) side.appendChild(el("p", "small", note));
  }
  const row = el("div", "btns");
  let file = null;
  const share = btn("Share…", "primary", async (b) => {
    if (!file) {                       // iPhone: fetch first, then share on the next tap
      b.textContent = "Getting video…";
      const blob = await (await fetch(src, { credentials: "same-origin" })).blob();
      file = new File([blob], v.file, { type: "video/mp4" });
      b.textContent = "Share now ↗";
      if (!(navigator.canShare && navigator.canShare({ files: [file] }))) { b.textContent = "Share…"; file = null; toast("Sharing isn't available in this browser: use Download"); }
      return;
    }
    try { await navigator.share({ files: [file], text }); } catch (e) { if (e.name !== "AbortError") toast(e.message); }
  });
  if (!v.review?.length) row.appendChild(share);
  const dl = downloadButton(src, v.file); row.appendChild(dl);
  side.appendChild(row);
  for (const p of v.posts || []) { const a = el("a", "src small", `✓ ${p.platform}: ${p.url}`); a.href = p.url; a.target = "_blank"; a.rel = "noopener noreferrer"; side.appendChild(a); }
  const posted = el("div", "posted");
  const plat = el("select"); for (const x of ["TikTok", "Instagram", "YouTube", "Facebook"]) plat.appendChild(new Option(x, x));
  const url = el("input"); url.placeholder = "Posted? Paste its link"; url.type = "url";
  posted.appendChild(plat); posted.appendChild(url);
  posted.appendChild(btn("Log", "", async () => {
    await api("POST", "/api/studio/posted", { job: job.id, file: v.file, platform: plat.value, url: url.value.trim() });
    toast("Logged"); await loadStudio();
  }));
  side.appendChild(posted);
  box.appendChild(side);
  return box;
}
let studioExpanded = false;
function studioMediaKind(kind) {
  return ({ "3d": "model", train: "image", image: "image", photo: "image", music: "audio", voice: "audio" })[kind] || "video";
}
function studioHistory(list, jobs) {
  const preview = el("div", "grid");
  const history = el("div");
  history.id = "studio-history";
  const toggle = btn("", "wide", () => {
    studioExpanded = !studioExpanded;
    update();
  });
  function update() {
    history.hidden = !studioExpanded;
    preview.hidden = studioExpanded;
    toggle.textContent = studioExpanded ? "Show less" : "Show more";
    toggle.setAttribute("aria-expanded", String(studioExpanded));
  }
  toggle.setAttribute("aria-controls", history.id);
  for (const job of jobs) {
    if (job.status !== "done" || job.kind === "game" || job.kind === "tool") continue;
    for (const v of job.videos || []) {
      if (preview.childElementCount === 2) break;
      const kind = studioMediaKind(job.kind);
      preview.appendChild(thumb(job.to, { file: v.file, poster: v.poster, kind, ts: job.finished,
        size: 0, meta: { title: v.review?.length ? "Hold for review" : v.hook || job.title, lines: job.lines } }));
    }
  }
  if (jobs.length) {
    const failed = jobs.filter(j => j.status === "error").length;
    list.appendChild(el("h3", null, failed ? `Recent Studio results (${failed} failed)` : "Recent Studio results"));
    list.appendChild(preview);
    list.appendChild(toggle);
    list.appendChild(history);
    update();
  }
  return history;
}
async function loadStudio() {
  const s = await api("GET", "/api/studio");
  studioWhere = s.where;
  filmMoves = s.moves || [];
  for (const [id, names] of [["s-medium", s.media], ["s-code-style", s.styles], ["s-placed", s.placed || []]])
    if ($(id).options.length === 1) for (const n of names || []) $(id).appendChild(el("option", null, n));
  if (JSON.stringify(s.shots || {}) !== JSON.stringify(studioShots)) { studioShots = s.shots || {}; showShots(); }
  const engines = s.photo_models || [];
  const picker = $("s-photo-model");
  for (const option of picker.options)
    option.disabled = option.value !== "auto" && !engines.includes(option.value);
  $("s-model-help").textContent = engines.length > 1
    ? "Auto prefers Ideogram for hero shots and close-ups, Qwen for wider scenes."
    : engines.length ? "Auto uses " + (engines[0] === "ideogram" ? "Ideogram." : "Qwen.")
      : "No product photo model available. Check local settings.";
  const to = $("s-to");
  if (!to.options.length) for (const t of s.targets) to.appendChild(new Option(t === "_" ? "main workspace" : "@" + t, t, false, t === s.default));
  const sel = $("s-product"), keep = sel.value;
  sel.length = 1;
  for (const p of s.products || []) sel.appendChild(new Option(p, p, false, p === keep));
  const list = $("studio-jobs");
  list.textContent = "";
  const mine = new Set(s.jobs.filter((j) => j.status === "running").map((j) => j.id.slice(0, 15)));
  for (const r of s.rendering || []) {
    if (mine.has(r.ad.slice(0, 15))) continue;       // a Studio job: its own card says the same
    const c = el("div", "card sjob running");
    c.appendChild(el("div", "live-now", "● Rendering now: " + r.ad.replace(/^\d{8}-\d{6}-/, "").replace(/-/g, " ")));
    c.appendChild(el("p", "muted small", `${r.stage} (updated ${hms(r.ts)}). Updates every 20 s.`));
    list.appendChild(c);
  }
  const done = s.jobs.filter(j => j.status === "done" || j.status === "error");
  const active = el("div");
  list.appendChild(active);
  const history = studioHistory(list, done);
  for (const j of s.jobs) {
    const c = el("div", "card sjob " + j.status);
    const head = el("div", "row");
    head.appendChild(el("h3", null, ({ "3d": "🧊 ", train: "🎓 ", image: "🖼️ ", music: "🎵 ", game: "🎮 ", tool: "🧰 " }[j.kind] || "🎬 ") + (j.title || j.lines[0] || "Ad")));
    const mins = Math.round(((j.finished || Date.now() / 1000) - (j.started || j.created)) / 60);
    const label = { queued: "waiting", running: `making… ${mins} min`, done: `done in ${mins} min`, error: "failed" }[j.status];
    head.appendChild(el("span", "badge" + (j.status === "running" ? " hot" : ""), label));
    c.appendChild(head);
    if (j.status === "error") c.appendChild(el("p", "bad small", j.error));
    if (j.status === "error" && j.kind !== "film")
      c.appendChild(btn("Try again", "wide", () => api("POST", "/api/studio/again", { job: j.id }).then(() => { toast("Queued again, with the same words and files."); return loadStudio(); }).catch((e) => toast(e.message))));
    if (j.status === "error" && j.kind === "film") {      // what is finished stays, so this goes on where it stopped
      const step = ["shoot", "plan"].includes(j.opts && j.opts.step) ? j.opts.step : "stills";
      c.appendChild(btn("Go on from here", "wide", () => filmStep(j, { step }).catch((e) => toast(e.message))));
    }
    if (j.status === "running") c.appendChild(el("p", "muted small", (j.stage ? "Now: " + j.stage + ". " : "") + "You can close the app."));
    if (j.kind === "film" && j.opts && j.opts.brief && j.opts.brief.set && !j.opts.filmed && j.status !== "running")
      c.appendChild(btn("✋ Change the plan in 3D", "wide", () => openIn3d({ brief: j.opts.brief, tall: j.opts.tall, job: j.id, done: () => { toast("Saved. The plan is built again now."); return loadStudio(); } })));
    if (j.set) c.appendChild(btn("🎥 Watch the camera on the set", "wide", () => openMedia(j.to, { file: j.set, kind: "video", meta: { title: `${j.title}: the set from outside` }, size: 0, ts: j.created })));
    if (j.plan) c.appendChild(btn("▶ Watch the 3D plan", "wide", () => openMedia(j.to, { file: j.plan, kind: "video", meta: { title: `${j.title}: the 3D plan` }, size: 0, ts: j.created })));
    if (j.status === "done") {
      const text = [j.caption, (j.hashtags || []).map((t) => t.startsWith("#") ? t : "#" + t).join(" ")].filter(Boolean).join("\n\n");
      if (text) {                          // one caption for the ad, then a row per hook version
        c.appendChild(el("p", "pre small", text));
        const r = el("div", "btns"); r.appendChild(btn("Copy caption", "", () => copyText(text))); c.appendChild(r);
      }
      if (j.kind === "3d") {
        const r = el("div", "btns");
        for (const v of j.videos) r.appendChild(btn(v.hook === "textured" ? "🧊 View 3D model" : "Shape only", "",
          () => openMedia(j.to, { file: v.file, poster: v.poster, kind: "model", meta: { title: j.title }, size: 0, ts: j.finished })));
        c.appendChild(r);
        c.appendChild(el("p", "muted small", "A .glb file: open it in Blender, a game engine, or Shopify's 3D product view."));
      } else if (["image", "music", "clip", "photo", "voice", "animation", "cut"].includes(j.kind)) {
        const r = el("div", "grid");
        for (const v of j.videos) r.appendChild(thumb(j.to, { file: v.file, kind: studioMediaKind(j.kind),
          meta: { title: j.title }, size: 0, ts: j.finished }));
        c.appendChild(r);
      } else if (j.kind === "film") {
        c.appendChild(filmCard(j));
      } else if (j.kind === "reel") {
        if (j.story) {                        // drawn, not filmed: the story to read, and one tap to the animation room
          c.append(el("p", "pre small", j.study || ""), el("h3", null, "Ours: " + j.story.title), el("p", null, j.story.logline),
            el("p", "pre small", j.story.lines.map((x, i) => `${i + 1}. ${x.say || "(silence)"}`).join("\n")),
            el("p", "small", "Other hooks: " + (j.story.hooks || []).slice(1).join(" / ")), btn("✏️ Make this animation", "wide primary", () => useReelStory(j)));
        } else c.append(el("p", "pre small", j.study || ""), el("h3", null, "Ours: " + ((j.brief && j.brief.title) || "")), el("p", null, (j.brief && j.brief.logline) || ""),
          btn("🎬 Open this plan", "wide primary", () => useReelPlan(j)));
      } else if (j.kind === "game") {
        if (j.videos[0] && j.videos[0].hook) c.appendChild(el("p", "pre small", j.videos[0].hook));
        const r = el("div", "btns");
        const play = el("a", "button primary", "🎮 Play"); play.href = j.play; play.target = "_blank"; play.rel = "noopener noreferrer";
        r.appendChild(play); c.appendChild(r);
        c.appendChild(el("p", "muted small", "The web build (index.html + .wasm + .pck) is in the workspace under games/" + j.id + "/game/build: upload that folder to itch.io or any web host."));
      } else if (j.kind === "train") {
        c.appendChild(el("p", "small", `Learned as “${j.name}”. Ask any agent: “make a photo of ${j.name} on a kitchen counter” ` +
          `(generate_image with product ${j.name}). Test photos:`));
        const r = el("div", "grid");
        for (const v of j.videos) r.appendChild(thumb(j.to, { file: v.file, kind: "image", meta: { title: v.hook }, size: 0, ts: j.finished }));
        c.appendChild(r);
      } else for (const v of j.videos) c.appendChild(videoKit(j, v, text));
      if (!j.kind || j.kind === "ad") c.appendChild(el("p", "muted small", studioWhere));
    }
    (done.includes(j) ? history : active).appendChild(c);
  }
  clearTimeout(studioTimer);
  if ((s.rendering || []).length || s.jobs.some((j) => j.status === "running" || j.status === "queued"))
    studioLater(list);
}
function studioLater(list) {             // not over what you are typing, and again after a moment without a connection
  clearTimeout(studioTimer);
  studioTimer = setTimeout(() => {
    if (currentTab !== "media") return;
    if ([...list.querySelectorAll("input")].some((i) => i.value)) studioLater(list);
    else loadStudio().catch(() => studioLater(list));
  }, 20000);
}
function initStudio() {
  $("s-cut-pick").onchange = (e) => {
    const all = [...e.target.files], ok = all.filter((f) => f.size <= 80e6);
    studioClips = ok.slice(0, 12);
    $("s-cut-name").textContent = `${studioClips.length} of ${all.length} chosen: ${studioClips.map((f) => f.name).join(", ")}` + (ok.length < all.length ? ". The others are over 80 MB; trim them first." : "");
  };
  $("s-reel-pick").onchange = (e) => {
    const f = e.target.files[0];
    studioReel = f && f.size <= 80e6 ? f : null;
    $("s-reel-name").textContent = !f ? "No video chosen." : studioReel ? `${f.name} (${Math.max(1, Math.round(f.size / 1e6))} MB)` : "That video is over 80 MB. Trim it or send a smaller copy.";
  };
  for (const c of CAMS) {
    const b = el("button", "chip", c);
    b.type = "button";
    b.onclick = () => {                 // starts a new shot line with that camera move
      const t = $("s-scenes");
      t.value = (t.value.trim() ? t.value.replace(/\s*$/, "\n") : "") + c + ": ";
      t.focus();
    };
    $("s-cams").appendChild(b);
  }
  for (const [label, part] of [["+ moves", " | moves: "], ["+ show", " | show: "]]) {
    const b = el("button", "chip", label);
    b.type = "button";
    b.onclick = () => {                 // adds that part to the shot being written
      const t = $("s-scenes");
      t.value = t.value.replace(/\s*$/, "") + part;
      t.focus();
    };
    $("s-cams").appendChild(b);
  }
  $("s-pick").addEventListener("change", async (ev) => {
    try { for (const f of [...ev.target.files].slice(0, 30 - studioPhotos.length)) studioPhotos.push(await shrink(f, studioPhotos.length < 3 ? 2048 : 1024)); }
    catch (e) { toast("could not read that photo: " + e.message); }
    ev.target.value = ""; showStudioPhotos();
  });
  $("s-ref-pick").onchange = async (event) => {
    const input = event.target;
    try { if (input.files[0]) await studioReference(input.files[0]); }
    catch { toast("Could not open this photo"); }
    finally { input.value = ""; }
  };
  for (const k of Object.keys(KINDS)) {
    const c = el("button", "chip", KINDS[k][0]); c.type = "button"; c.dataset.k = k;
    c.onclick = () => setKind(k); $("s-kinds").appendChild(c);
  }
  setKind("ad");
  $("s-go").onclick = (e) => { e.preventDefault(); studioQuick(e.target).catch((err) => toast(err.message)); };
  $("s-plan").onclick = (e) => { e.preventDefault(); planFilm(e.target).catch((err) => toast(err.message)); };
  for (const [k, name] of Object.entries(SHELVES)) {
    const c = btn(name, "chip", () => pickShelf(k)); c.dataset.k = k; c.setAttribute("aria-pressed", "false"); $("s-shelves").appendChild(c);
  }
  $("s-word").oninput = () => { if (wordShelf) pickShelf(wordShelf); clearTimeout(wordTimer); wordTimer = setTimeout(() => findWords().catch(() => {}), 250); };
  $("s-3d").onclick = (e) => { e.preventDefault(); studioQueue(e.target, "/api/studio/make3d",
    "Queued. A 3D model takes about 3-5 minutes; it shows below.").catch((err) => toast(err.message)); };
  $("s-train").onclick = (e) => { e.preventDefault(); studioQueue(e.target, "/api/studio/train",
    "Queued. Training takes about 30-60 minutes; two test photos show below when it's done.").catch((err) => toast(err.message)); };
  $("s-draft").onclick = (e) => { e.preventDefault(); studioDraft(e.target).catch((err) => toast(err.message)); };
  $("s-make").onclick = (e) => { e.preventDefault(); studioQueue(e.target, "/api/studio/make", "Queued. It shows below while it's being made.").catch((err) => toast(err.message)); };
}

// ── System tab ───────────────────────────────────────────────────────────
let systemTimer = null;
function titled(id, title) { const c = el("div", "card"); c.id = id; c.appendChild(el("h3", null, title)); return c; }
function gpuCard(s) {
  const g = titled("gpu-card", "GPU");
  if (s.gpu) {
    const pct = Math.round(100 * s.gpu.vram_used_mb / s.gpu.vram_total_mb);
    g.appendChild(el("p", null, `${s.gpu.name} · ${s.gpu.temp_c}°C · ${s.gpu.util_pct}% busy`));
    const bar = el("div", "meter"); const fill = el("div"); fill.style.width = pct + "%"; bar.appendChild(fill); g.appendChild(bar);
    g.appendChild(el("p", "muted small", `Memory ${(s.gpu.vram_used_mb / 1024).toFixed(1)} / ${(s.gpu.vram_total_mb / 1024).toFixed(1)} GB`));
    if (s.paused) g.appendChild(el("p", "live-now", s.using && !s.using.owner
      ? `Pausing. ${s.using.who} finishes its current step first.`
      : `Paused ${agoText(s.paused)}. Agents wait where they stopped; your chats still work.`));
    if (s.using && !(s.paused && !s.using.owner)) {
      g.appendChild(el("p", "live-now", `${s.using.who} is using it` + (s.using.since ? ` (${agoText(s.using.since)})` : "")));
      if (s.using.doing) g.appendChild(el("p", "small", "• " + s.using.doing));
    } else if (s.using === null && !s.paused) g.appendChild(el("p", "muted small", s.gpu.util_pct > 25
      ? "Busy with something outside VaultOne, such as a game or another app."
      : "Free: no agent, chat or render is using it."));
  } else g.appendChild(el("p", "muted", "nvidia-smi not answering"));
  if (s.spent && s.spent.span > 3600) {
    const h = (sec) => sec < 3600 ? Math.round(sec / 60) + " min" : (sec / 3600).toFixed(1) + " h";
    const d = el("details"); d.appendChild(el("summary", null, `Last ${h(s.spent.span)}: at work ${h(s.spent.used)}`));
    for (const b of s.spent.by.slice(0, 12)) d.appendChild(el("p", "small", `${b.who}: ${h(b.seconds)}` + (b.busy === null ? "" : `, card ${b.busy}% busy`) + (b.waited > 60 ? `, waited ${h(b.waited)}` : "")));
    g.appendChild(d);
  }
  if (s.paused !== undefined) g.appendChild(btn(s.paused ? "Resume agents" : "Pause agents", (s.paused ? "primary " : "") + "wide", async (b) => {
    b.disabled = true;
    try { await api("POST", "/api/gpu/pause", { on: !s.paused }); await loadSystem(); }
    finally { b.disabled = false; }
  }));
  return g;
}
function modelsCard(s) {
  const m = titled("models-card", "Models");
  m.appendChild(el("p", null, s.loaded_models.length ? "Loaded: " + s.loaded_models.map((x) => x.name + (x.vram_gb ? ` (${x.vram_gb} GB on GPU)` : "")).join(", ")
    : s.engine ? "None loaded. The next message loads one, which adds 5 to 30 seconds." : "No model server is answering."));
  m.appendChild(el("p", null, "Image/video engine (ComfyUI): " + (s.comfyui ? "running" : "stopped (starts when needed)")));
  m.appendChild(el("p", "muted small", `Disk: ${s.disk.free_gb} GB free of ${s.disk.total_gb} GB`));
  return m;
}
const GATES = [["do", "On its own"], ["ask", "Ask me"], ["never", "Never"]];
function showRules(card, r) {
  const open = card.querySelector("details")?.open, box = el("details", "gates"), top = el("summary");
  const count = (state) => r.things.filter((t) => t.state === state).length;
  box.open = !!open;
  top.append(el("h3", null, "Your rules"), el("p", "muted small",
    `${count("do")} things on their own, ${count("ask") + count("mixed")} ask you, ${count("never")} never. Tap to change.`));
  box.append(top, el("p", "muted small", "Only you can change this. It is enforced in code before every action."));
  for (const t of r.things) {
    const row = el("div", "gate"), pick = el("div", "seg");
    pick.setAttribute("role", "radiogroup");
    pick.setAttribute("aria-label", t.label);
    for (const [state, name] of GATES) {
      const b = btn(name, state === t.state ? "on is-" + state : "", async () => {
        showRules(card, await api("POST", "/api/rules", { label: t.label, to: state }));
        toast(`${t.label}: ${name.toLowerCase()}`);
      });
      b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(state === t.state));
      pick.append(b);
    }
    row.append(el("span", null, t.label + (t.state === "mixed" ? " (some of each)" : "")), pick);
    box.append(row);
  }
  if (r.allowed.length) box.append(el("p", "muted small", "Allowed without asking:"));
  for (const rule of r.allowed) {
    const row = el("div", "gate allowed"), i = rule.indexOf(":");
    row.append(el("span", null, (WANTS[rule.slice(0, i)] || [rule.slice(0, i)])[0] + ": " + rule.slice(i + 1).trim()),
      btn("Ask again", "small-btn", async () => showRules(card, await api("POST", "/api/rules", { forget: rule }))));
    box.append(row);
  }
  box.append(el("p", "muted small", "Agents set to “auto” work while you are away, so they take “Ask me” as yes. "
    + `“Never” stops everyone. ${r.never} more things are always blocked, such as reading your keys and changing these rules.`));
  card.replaceChildren(box);
}
async function refreshGpu() {             // only these two cards: the rest of the page may be in use
  const s = await api("GET", "/api/system");
  if ($("gpu-card")) { $("gpu-card").replaceWith(gpuCard(s)); $("models-card").replaceWith(modelsCard(s)); }
}
function watchGpu() {
  clearTimeout(systemTimer);
  systemTimer = setTimeout(() => {
    if (currentTab === "system" && !document.hidden) refreshGpu().catch(() => {}).finally(watchGpu);
    else if (currentTab === "system") watchGpu();
  }, 5000);
}
async function loadSystem() {
  if (!$("system-page").firstChild) $("system-page").appendChild(el("p", "muted", "Checking this PC…"));
  const s = await api("GET", "/api/system");
  const page = $("system-page");
  page.textContent = "";
  const card = (title) => { const c = el("div", "card"); c.appendChild(el("h3", null, title)); page.appendChild(c); return c; };

  const shell = el("a", "button", "Open the PC's terminal");
  shell.href = "/terminal";
  page.appendChild(shell);

  page.append(gpuCard(s), modelsCard(s));
  watchGpu();

  const w = card("Your rules");
  api("GET", "/api/rules").then((r) => showRules(w, r)).catch(() => w.remove());

  const j = card("Schedule");
  if (!s.jobs.length) j.appendChild(el("p", "muted", "Nothing planned. An agent with a schedule stands here."));
  for (const job of s.jobs) {
    const row = el("div", "job");
    row.appendChild(el("span", "grow", job.name + " \u00b7 " + scheduleText(job)));
    row.appendChild(el("span", "muted small", s.running === job.name ? (s.paused ? "paused" : "running now") : s.paused && job.gpu ? "after you resume" : job.next == null ? "waiting for event" : "next " + untilText(job.next)));
    row.appendChild(btn("Run", "small-btn", (b) => runNow(job.name, b, true)));
    j.appendChild(row);
  }

  const r = card("Recent runs");
  if (!s.runs.length) r.appendChild(el("p", "muted", "Nothing has run on its own yet."));
  for (const x of s.runs.slice(0, 25)) {
    const d = el("details", "run " + (x.ok ? "ok" : "fail"));
    d.appendChild(el("summary", null, `${x.ok ? "✓" : "✗"} ${x.job} · ${whenIso(x.ts)} · ${Math.round(x.seconds)} s`));
    d.appendChild(el("p", "pre", String(x.result || x.error || "").replace(/^done:\s*/, "")));
    r.appendChild(d);
  }

  const hf = card("Hugging Face");
  hf.append(el("p", s.huggingface ? null : "muted small", s.huggingface ? "Connected. Models behind an “Agree” page can be downloaded."
    : "Some free models ask you to agree to their terms first. On huggingface.co: Settings › Access Tokens › Create new token, type Read. Saved on this PC only; agents can't read it."));
  if (!s.huggingface) {
    const l = el("label", "field"), i = el("input");
    i.type = "password"; i.autocomplete = "off"; i.spellcheck = false; i.placeholder = "hf_…";
    l.append(el("span", null, "Token"), i);
    hf.append(l, btn("Connect", "primary wide", async (b) => {
      b.disabled = true;
      try {
        toast("Connected as " + (await api("POST", "/api/connect/huggingface", { token: i.value })).connected);
        loadSystem().catch(() => {});
      } finally { b.disabled = false; }
    }));
  }


  const pairing = el("div");
  page.append(btn("Connect another device", "wide", async (button) => {
    button.disabled = true;
    pairing.replaceChildren();
    try {
      const { rows } = await api("POST", "/api/pair");
      const canvas = el("canvas", "pair-code");
      canvas.width = canvas.height = (rows.length + 8) * 6;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "black";
      rows.forEach((row, y) => row.forEach((dark, x) => {
        if (dark) ctx.fillRect((x + 4) * 6, (y + 4) * 6, 6, 6);
      }));
      pairing.append(el("p", null, "Scan once within five minutes. Keep this code private."), canvas);
      pairing.scrollIntoView({ block: "nearest" });
      setTimeout(() => { if (canvas.isConnected) pairing.replaceChildren(); }, 300000);
    } catch (e) { pairing.textContent = e.message; }
    finally { button.disabled = false; }
  }), pairing);
  const out = btn("Log out of this device", "logout wide", async () => {
    if (!confirm("Log out of the gateway on this device?")) return;
    try { await api("POST", "/logout"); } catch (e) { /* 401 = already logged out */ }
    if (es) es.close();
    location.replace("/");
  });
  page.appendChild(out);
}

// ── Chats sheet and the agent form ───────────────────────────────────────
function showSheet(view) {
  $("sheet").hidden = false;
  $("agent-form").hidden = view !== "form";
  $("chats-view").hidden = view !== "chats";
  $("sheet-title").textContent = view === "chats" ? "Past chats" : (editing ? "Edit @" + editing : "New agent");
}

let chatRows = [];
function renderChats() {
  const q = $("chat-filter").value.trim().toLowerCase(), list = $("chat-list");
  list.textContent = "";
  const rows = chatRows.filter((s) => (s.model.startsWith("@") || s.folder ? s.model : "") === (who || "")).filter((s) => !q || (s.first + " " + s.model).toLowerCase().includes(q));
  if (!rows.length) list.appendChild(el("p", "muted", q ? "No chats match." : "No chats yet."));
  for (const s of rows) {
    const card = el("div", "card chat" + (s.id === sid ? " current" : ""));
    card.appendChild(el("h3", null, s.first || "(empty)"));
    card.appendChild(el("p", null, `${when(s.updated)} · ${s.model.startsWith("@") ? s.model : brainLabel(s.model)} · ${s.mode} · ${s.messages} msgs`));
    const btns = el("div", "btns"), open = el("button", null, "Open"), del = el("button", "danger", "Delete");
    open.onclick = () => { $("sheet").hidden = true; closeProfile(); openSession(s.id).catch((e) => notice(e.message)); };
    del.onclick = () => deleteChat(s).catch((e) => notice(e.message));
    btns.append(open, del); card.appendChild(btns);
    list.appendChild(card);
  }
}
async function openChats() {
  await refreshSessions();
  $("chat-filter").value = "";
  showSheet("chats"); renderChats();
}
async function deleteChat(s) {
  if (!confirm(`Delete "${(s.first || "(empty)").slice(0, 60)}"? This can't be undone.`)) return;
  await api("POST", `/api/sessions/${s.id}/delete`);
  chatRows = chatRows.filter((x) => x.id !== s.id);
  if (s.id === sid) {
    freshTalk(who || "");
  }
  await refreshSessions(); renderChats();
}

function fillForm(a) {
  $("a-desc").value = a.description || "";
  $("a-name").value = a.name || "";
  const sel = $("a-model");
  sel.textContent = "";
  for (const m of agentData.models) sel.appendChild(el("option", null, brainLabel(m))).value = m;
  sel.value = a.model || agentData.default_model || agentData.models[0];
  $("a-act").checked = !!a.can_act;
  $("a-cmd").checked = !!a.commands;
  $("a-web").checked = !!a.web;
  $("a-media").checked = !!a.media;
  $("a-auto").checked = !!a.auto;
  $("a-sched").checked = !!(a.every || a.at || a.on?.length);
  for (const kind of eventKinds) {
    $("a-" + kind).value = (a.on || []).map(e => e[kind]).filter(Boolean).join("\n");
  }
  const every = $("a-every");
  for (const o of [...every.options]) if (["custom", "at"].includes(o.value)) o.remove();
  if (a.every === "custom") every.appendChild(el("option", null, everyText(a) + " (as set)")).value = "custom";
  if (a.at) every.appendChild(el("option", null, "At " + a.at)).value = "at";
  every.value = a.at ? "at" : a.every || (a.on?.length ? "" : "daily");
  $("a-task").value = a.task || "";
  $("a-role").value = a.role || "";
  $("a-ws").value = a.workspace || "";
  syncChecks();
}

function syncChecks() {
  $("a-sched-box").hidden = !$("a-sched").checked;
  if ($("a-sched").checked) $("a-act").checked = true;      // scheduled work has to land somewhere
  $("a-cmd").disabled = !$("a-act").checked;
  if (!$("a-act").checked) $("a-cmd").checked = false;
  if ($("a-cmd").checked) $("a-web").checked = true;        // running programs includes the web
  $("a-web").disabled = !$("a-act").checked || $("a-cmd").checked;
  if (!$("a-act").checked) $("a-web").checked = false;
  if ($("a-cmd").checked) $("a-media").checked = true;
  $("a-media").disabled = $("a-web").disabled;
  if (!$("a-act").checked) $("a-media").checked = false;
}

async function openForm(a) {
  if (!agentData.models.length) agentData = await api("GET", "/api/agents");
  editing = a ? a.name : null;
  $("a-msg").textContent = "";
  $("a-delete").hidden = !a;
  fillForm(a || { auto: true, can_act: true });
  showSheet("form");
  $("agent-form").scrollTop = 0;
  installedAgents(!a).catch((e) => toast(e.message));
}

async function autoFill() {
  const text = $("a-desc").value.trim();
  if (!text) { $("a-msg").textContent = "First write a few sentences about what it should do."; return; }
  const b = $("a-fill");
  b.disabled = true; b.textContent = "✨ Writing… (about 20 seconds)"; $("a-msg").textContent = "";
  try {
    const d = await api("POST", "/api/agents/draft", { text });
    fillForm(Object.assign({}, d, { description: d.description || text, name: editing || d.name }));
  } catch (e) { $("a-msg").textContent = e.message; }
  finally { b.disabled = false; b.textContent = "✨ Fill in the rest for me"; }
}

async function saveAgent(ev) {
  ev.preventDefault();
  const scheduled = $("a-sched").checked;
  const every = scheduled ? $("a-every").value : "";
  const body = {
    original: editing, name: $("a-name").value, description: $("a-desc").value, role: $("a-role").value,
    model: $("a-model").value, can_act: $("a-act").checked, commands: $("a-cmd").checked, web: $("a-web").checked, media: $("a-media").checked, auto: $("a-auto").checked,
    scheduled, every: every === "at" ? "" : every, at: every === "at",
    on: scheduled ? eventKinds.flatMap(k => $("a-" + k).value.split("\n").map(v => v.trim()).filter(Boolean).map(v => ({[k]: v}))) : [],
    task: $("a-task").value, workspace: $("a-ws").value,
  };
  $("a-save").disabled = true; $("a-msg").textContent = "";
  try {
    const saved = await api("POST", "/api/agents", body);
    $("sheet").hidden = true;
    await Promise.all([refreshSessions(), refreshHome()]);
    closeProfile(); await openPerson("@" + saved.name);
  } catch (e) { $("a-msg").textContent = e.message; }
  finally { $("a-save").disabled = false; }
}

async function deleteAgent() {
  if (!editing || !confirm(`Delete the agent "${editing}"? Its past conversations and files stay.`)) return;
  try {
    await api("POST", `/api/agents/${encodeURIComponent(editing)}/delete`);
    $("sheet").hidden = true; closeProfile(); leaveTalk();
    await refreshSessions();
  } catch (e) { $("a-msg").textContent = e.message; }
}

function initTabs() {
  for (const b of document.querySelectorAll("#tabs button")) b.onclick = () => showTab(b.dataset.tab);
  $("chat-filter").addEventListener("input", renderChats);
  $("sheet-back").onclick = () => { $("sheet").hidden = true; };
  $("viewer-close").onclick = closeViewer;
  $("agents-refresh").onclick = () => loadDashboard().catch((e) => toast(e.message));
  $("media-refresh").onclick = () => loadMedia().catch((e) => toast(e.message));
  $("system-refresh").onclick = () => loadSystem().catch((e) => toast(e.message));
  $("agent-new").onclick = () => openForm(null).catch((e) => toast(e.message));
  $("a-fill").onclick = autoFill;
  $("agent-form").addEventListener("submit", saveAgent);
  $("a-delete").onclick = deleteAgent;
  for (const id of ["a-act", "a-cmd", "a-sched"]) $(id).addEventListener("change", syncChecks);
  const t = load("tab");
  if (t && t !== "chat" && $("tab-" + t)) showTab(t);
}

initTabs();
initStudio();
init().catch((e) => notice(e.message));
