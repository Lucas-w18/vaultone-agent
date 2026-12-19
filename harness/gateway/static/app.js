// VaultOne gateway page. No framework, no build step.
// All model/tool text is rendered with textContent (never innerHTML).
"use strict";

const CSRF = document.querySelector('meta[name="csrf"]').content;
const APP_VERSION = (document.querySelector('meta[name="app-version"]') || {}).content || "";
const $ = (id) => document.getElementById(id);
const logEl = $("log");
let sid = null, sidModel = "", es = null, models = [], busy = false, streamEl = null, typingEl = null;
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
  const r = await fetch(path, opt);
  if (r.status === 401) { location.reload(); throw new Error("logged out"); }
  const ver = r.headers.get("X-App-Version");          // the PC has a newer app: load it (once a minute at most)
  if (ver && ver !== APP_VERSION && Date.now() - Number(load("reloaded") || 0) > 60000) {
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
function nearBottom() { return logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 120; }
function add(node) {
  const stick = nearBottom();
  if (typingEl && typingEl.parentNode) logEl.insertBefore(node, typingEl); else logEl.appendChild(node);
  if (stick) logEl.scrollTop = logEl.scrollHeight;
  return node;
}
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
  if (u.seconds) parts.push(u.seconds.toFixed(1) + " s");
  add(el("div", "stats", parts.join(" · ")));
}

function setBusy(b) {
  busy = b;
  $("send").disabled = b;
  if (b && !typingEl) { typingEl = el("div", "typing", "…"); logEl.appendChild(typingEl); }
  if (!b && typingEl) { typingEl.remove(); typingEl = null; }
}

function setMode(mode) {
  document.body.classList.toggle("agent", mode === "agent");
  for (const b of document.querySelectorAll(".modes button")) b.classList.toggle("on", b.dataset.mode === mode);
  $("mode-note").textContent = mode === "agent"
    ? "Agent: can use tools. If it needs your OK, Approve/Deny buttons appear here."
    : "Chat: talk only. Nothing on your PC can run.";
}

function toolLine(d) {
  const c = d.call || {};
  const line = el("div", "line");
  const dec = el("b", "d-" + d.decision, d.decision + " ");
  line.appendChild(dec);
  line.appendChild(document.createTextNode(c.name + " " + JSON.stringify(c.arguments).slice(0, 200)));
  add(line);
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

function askCard(a) {
  if (asks.has(a.id)) return;
  const card = el("div", "ask");
  card.appendChild(el("h3", null, "Approve this action?"));
  card.appendChild(el("pre", null, a.tool + "\n" + JSON.stringify(a.arguments, null, 2)));
  card.appendChild(el("div", "why", a.reason || ""));
  const timer = el("div", "timer");
  card.appendChild(timer);
  const btns = el("div", "btns");
  const yes = el("button", "approve", "Approve"), no = el("button", "deny", "Deny");
  btns.append(yes, no);
  card.appendChild(btns);
  const st = { el: card, left: a.expires_in, timer: null };
  const tick = () => {
    timer.textContent = st.left > 0 ? `expires in ${Math.floor(st.left / 60)}:${String(st.left % 60).padStart(2, "0")} (then denied)` : "expired: denied";
    st.left--;
  };
  tick();
  st.timer = setInterval(tick, 1000);
  const answer = async (ok) => {
    yes.disabled = no.disabled = true;
    try { await api("POST", "/api/approvals/" + a.id, { approve: ok }); }
    catch (e) { notice(e.message); yes.disabled = no.disabled = false; }
  };
  yes.onclick = () => answer(true);
  no.onclick = () => answer(false);
  asks.set(a.id, st);
  add(card);
}

function resolveAsk(d) {
  const st = asks.get(d.id);
  if (!st) return;
  clearInterval(st.timer);
  st.el.classList.add("done");
  st.el.querySelector(".timer").textContent = d.how === "approved" ? "approved" : d.how === "expired" ? "expired: denied" : "denied";
}

function onEvent(e) {
  const d = e.data || {};
  switch (e.kind) {
    case "user": add(el("div", "msg user", d.text + (d.images ? `  📷×${d.images}` : ""))); setBusy(true); break;
    case "thinking": setBusy(true); break;
    case "delta":
      if (!streamEl) streamEl = add(el("div", "msg assistant", ""));
      streamEl.textContent += d.text;
      if (nearBottom()) logEl.scrollTop = logEl.scrollHeight;
      break;
    case "assistant":
      if (streamEl) { streamEl.textContent = d.text; streamEl = null; }
      else if (d.text) add(el("div", "msg assistant" + (d.calls && d.calls.length ? " dim" : ""), d.text));
      stats(d.usage);
      break;
    case "tool": toolLine(d); break;
    case "notice": notice(d.text); break;
    case "ask": askCard(d); break;
    case "ask_resolved": resolveAsk(d); break;
    case "mode": setMode(d.mode); info("mode → " + d.mode); break;
    case "model": $("model").value = sidModel = d.model; info("model → " + d.model); break;
    case "info": info(d.text); break;
    case "error": notice("error: " + d.error); break;
    case "done":
      streamEl = null; setBusy(false);
      if (d.stop && d.stop !== "done") info("stopped: " + d.stop + (d.reason ? " — " + d.reason : ""));
      refreshSessions();
      break;
  }
}

function subscribe(after) {
  if (es) es.close();
  es = new EventSource(`/api/sessions/${sid}/events?after=${after}`);
  es.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (err) {} };
}

async function openSession(id) {
  const s = await api("GET", "/api/sessions/" + id);
  sid = s.id; store("sid", sid);
  logEl.textContent = ""; asks.clear(); streamEl = null; typingEl = null;
  for (const t of s.transcript) {
    if (t.role === "tool") { add(el("div", "line", t.text)); showMedia(t.text); }
    else add(el("div", "msg " + t.role, t.text));
  }
  for (const p of s.pending) askCard(p);
  setMode(s.mode); $("model").value = sidModel = s.model; setBusy(s.busy);
  $("session").value = sid;
  logEl.scrollTop = logEl.scrollHeight;
  subscribe(s.next_event);
}

async function newSession() {
  const mode = document.querySelector(".modes button.on")?.dataset.mode || "chat";
  const s = await api("POST", "/api/sessions", { model: $("model").value, mode });
  await refreshSessions();
  await openSession(s.id);
}

async function refreshSessions() {
  const st = await api("GET", "/api/state");
  models = st.models;
  const msel = $("model"), keep = msel.value;
  msel.textContent = "";
  const groups = { agent: el("optgroup"), model: el("optgroup") };
  groups.agent.label = "Your agents"; groups.model.label = "Models";
  for (const m of models) {
    const g = m.provider === "agent" ? groups.agent : groups.model;
    g.appendChild(el("option", null, m.provider === "agent" ? m.name : brainLabel(m.name))).value = m.name;
  }
  for (const g of [groups.agent, groups.model]) if (g.children.length) msel.appendChild(g);
  msel.value = keep || (models.find((m) => m.default) || models[0] || {}).name;
  const ssel = $("session");
  ssel.textContent = "";
  for (const s of st.sessions) {
    const label = `${s.id.slice(4, 8)} ${s.id.slice(9, 13)} · ${s.mode} · ${s.first || "(empty)"}`;
    ssel.appendChild(el("option", null, label.slice(0, 70))).value = s.id;
  }
  if (sid) ssel.value = sid;
  return st;
}

// photos: shrunk on the phone to <= 1280 px JPEG before they are sent
let photos = [];
async function shrink(file, side = 1280) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, side / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85).split(",")[1];
}
function showPhotos() { $("photo-count").textContent = photos.length ? `📷 ${photos.length}` : "📷"; }
async function pickPhotos(ev) {
  try {
    for (const f of [...ev.target.files].slice(0, 4 - photos.length)) photos.push(await shrink(f));
  } catch (e) { notice("could not read that photo: " + e.message); }
  ev.target.value = "";
  showPhotos();
}

async function send(ev) {
  ev.preventDefault();
  const t = $("text"), text = t.value.trim();
  if ((!text && !photos.length) || busy) return;
  try {
    await api("POST", `/api/sessions/${sid}/send`, photos.length ? { text, images: photos } : { text });
    t.value = ""; t.style.height = "";
    photos = []; showPhotos();
  } catch (e) { notice(e.message); }
}

async function init() {
  const st = await refreshSessions();
  const last = load("sid");
  const known = st.sessions.map((s) => s.id);
  if (last && known.includes(last)) await openSession(last);
  else if (known.length) await openSession(known[0]);
  else { setMode("chat"); await newSession(); }

  $("composer").addEventListener("submit", send);
  $("photo").addEventListener("change", pickPhotos);
  $("text").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && window.matchMedia("(pointer: fine)").matches) send(e);
  });
  $("text").addEventListener("input", (e) => { e.target.style.height = ""; e.target.style.height = e.target.scrollHeight + "px"; });
  $("new").onclick = () => newSession().catch((e) => notice(e.message));
  $("session").onchange = (e) => openSession(e.target.value).catch((err) => notice(err.message));
  $("model").onchange = (e) => {
    // an isolated agent keeps its own conversations: going to or from one starts a new chat
    const sealed = (name) => !!(models.find((m) => m.name === name) || {}).isolated;
    const go = sealed(e.target.value) || sealed(sidModel)
      ? newSession() : api("POST", `/api/sessions/${sid}/model`, { model: e.target.value });
    go.catch((err) => notice(err.message));
  };
  for (const b of document.querySelectorAll(".modes button")) {
    b.onclick = () => api("POST", `/api/sessions/${sid}/mode`, { mode: b.dataset.mode }).catch((err) => notice(err.message));
  }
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
function untilText(ts) {
  if (!ts) return "";
  const s = ts - Date.now() / 1000;
  if (s <= 60) return "any moment";
  if (s < 3600) return `in ${Math.round(s / 60)} min`;
  return `in ${(s / 3600).toFixed(1)} h`;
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
  b.onclick = (e) => { e.stopPropagation(); Promise.resolve(fn(b)).catch((err) => toast(err.message)); };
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
  currentTab = name;
  for (const s of document.querySelectorAll(".tab")) s.hidden = s.id !== "tab-" + name;
  for (const b of document.querySelectorAll("#tabs button")) b.classList.toggle("on", b.dataset.tab === name);
  store("tab", name);
  const load = { agents: loadDashboard, media: loadMedia, system: loadSystem }[name];
  if (load) load().catch((e) => toast(e.message));
  if (name === "chat") logEl.scrollTop = logEl.scrollHeight;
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
    if (m.poster) { const i = el("img"); i.src = mediaUrl(agent, m.poster); i.loading = "lazy"; t.appendChild(i); }
    else { const v = el("video"); v.src = mediaUrl(agent, m.file) + "#t=0.5"; v.muted = true; v.preload = "metadata"; v.playsInline = true; t.appendChild(v); }
    t.appendChild(el("span", "play", "▶"));
  } else {
    const i = el("img"); i.src = mediaUrl(agent, m.file); i.loading = "lazy"; t.appendChild(i);
  }
  const cap = (m.meta && (m.meta.title || (m.meta.lines && m.meta.lines[0]) || m.meta.prompt)) || m.file;
  if (m.versions && m.versions.length > 1) t.appendChild(el("span", "count", `${m.versions.length} hooks`));
  t.appendChild(el("span", "cap", (withAgent && agent !== "_" ? "@" + agent + " · " : "") + cap));
  t.onclick = () => openMedia(agent, m);
  return t;
}

// ── Agents tab: dashboard → one agent's page ─────────────────────────────
let agentData = { agents: [], models: [] }, editing = null, openAgent = null;

async function loadDashboard() {
  if (openAgent) return showAgent(openAgent);
  const [d, a] = await Promise.all([api("GET", "/api/dashboard"), api("GET", "/api/agents")]);
  agentData = a;
  const list = $("dash-list");
  list.textContent = "";
  $("agent-page").hidden = true; $("agents-dash").hidden = false; $("agent-back").hidden = true;
  $("agents-title").textContent = "Agents";
  if (!d.agents.length) list.appendChild(el("p", "muted", "No agents yet. Make one: describe it in a few sentences and tap ✨."));
  for (const ag of d.agents) list.appendChild(agentCard(ag, d.scheduler));
  loadPosts().catch(() => {});
  clearTimeout(dashTimer);
  if (d.agents.some((a) => a.running))
    dashTimer = setTimeout(() => { if (currentTab === "agents" && !openAgent) loadDashboard().catch(() => {}); }, 10000);
  $("agent-warn").textContent = d.warnings.length ? "Skipped: " + d.warnings.join("; ") : "";
}

// posts an agent drafted: nothing goes out until you tap Post
async function loadPosts() {
  const p = await api("GET", "/api/posts"), box = $("dash-posts");
  box.textContent = "";
  for (const post of p.pending) {
    const c = el("div", "card post");
    c.appendChild(el("div", "muted small", `Post for Facebook · from ${post.agent ? "@" + post.agent : "an agent"} · ${whenIso(post.created)}`));
    if (post.media) {
      const url = `/api/posts/${encodeURIComponent(post.id)}/media`;
      const m = /\.(mp4|mov)$/i.test(post.media) ? el("video") : el("img");
      m.src = url; m.className = "post-media";
      if (m.tagName === "VIDEO") { m.controls = true; m.playsInline = true; m.preload = "metadata"; }
      c.appendChild(m);
    }
    c.appendChild(el("p", "post-text", post.text));
    const row = el("div", "row");
    const answer = async (b, yes) => {
      b.disabled = true; b.textContent = yes ? "Posting…" : "Rejecting…";
      try {
        await api("POST", `/api/posts/${encodeURIComponent(post.id)}`, { approve: yes });
        toast(yes ? "Posted to your Page" : "Rejected");
      } finally { loadPosts().catch(() => {}); }
    };
    row.appendChild(btn("Post", "primary", (b) => answer(b, true)));
    row.appendChild(btn("Reject", "", (b) => answer(b, false)));
    c.appendChild(row);
    if (!p.connected) c.appendChild(el("p", "muted small", "Facebook isn't connected yet (FB_PAGE_ID and FB_PAGE_TOKEN in your home's .env)."));
    box.appendChild(c);
  }
}

let dashTimer = null, liveTimer = null;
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
  if (d.running) liveTimer = setTimeout(() => { if (openAgent === name && currentTab === "agents") loadLive(name, box).catch(() => {}); }, 5000);
}

function statusLine(ag) {
  if (ag.running) return ["● " + (ag.now || "running now…"), "run"];
  if (!ag.last) return [ag.every_raw ? "never ran yet" : "on demand", ""];
  const r = ag.last, res = String(r.result || r.error || "").replace(/^done:\s*/, "").replace(/HEARTBEAT_OK/, "nothing to report");
  return [`${r.ok ? "✓" : "✗"} ${whenIso(r.ts)} · ${Math.round(r.seconds)} s · ${res.slice(0, 140)}`, r.ok ? "ok" : "fail"];
}

function agentCard(ag, sched) {
  const card = el("div", "card agent-card");
  card.onclick = () => showAgent(ag.name).catch((e) => toast(e.message));
  const top = el("div", "card-top");
  if (ag.latest_media) {
    const m = ag.latest_media, src = m.kind === "video" ? (m.poster ? mediaUrl(ag.name, m.poster) : "") : mediaUrl(ag.name, m.file);
    if (src) { const i = el("img", "mini"); i.src = src; i.loading = "lazy"; top.appendChild(i); }
  }
  const head = el("div", "grow");
  head.appendChild(el("h3", null, "@" + ag.name + (ag.isolated ? "  🔒" : "")));
  head.appendChild(el("p", null, ag.description || ag.role.split("\n")[0].slice(0, 110)));
  top.appendChild(head);
  card.appendChild(top);
  const [st, cls] = statusLine(ag);
  card.appendChild(el("div", "status " + cls, st));
  const badges = el("div", "badges");
  badges.appendChild(el("span", "badge", ag.model ? brainLabel(ag.model) : "Default brain"));
  if (ag.every_raw) badges.appendChild(el("span", "badge hot", everyText(ag) + (ag.next && !ag.running ? " · next " + untilText(ag.next) : "")));
  if (ag.auto) badges.appendChild(el("span", "badge", "works on its own"));
  card.appendChild(badges);
  const btns = el("div", "btns");
  btns.appendChild(btn("Chat", "primary", () => chatWith(ag.name)));
  if (ag.every_raw && sched) btns.appendChild(btn(ag.running ? "Running…" : "Run now", null, (b) => runNow(ag.name, b)));
  card.appendChild(btns);
  return card;
}

async function runNow(name, b) {
  if (b) { b.disabled = true; b.textContent = "Starting…"; }
  const r = await api("POST", `/api/agents/${encodeURIComponent(name)}/run`);
  toast(r.running && r.running !== "@" + name ? `Queued: starts after ${r.running} finishes` : `@${name} starts within a minute`);
  setTimeout(() => (currentTab === "agents" ? loadDashboard() : null), 5000);
}

async function showAgent(name) {
  openAgent = name;
  const a = await api("GET", "/api/agents/" + encodeURIComponent(name));
  const page = $("agent-page");
  page.textContent = "";
  $("agents-dash").hidden = true; page.hidden = false; $("agent-back").hidden = false;
  $("agents-title").textContent = "@" + a.name;

  const head = el("div", "card");
  head.appendChild(el("p", null, a.description || ""));
  const badges = el("div", "badges");
  badges.appendChild(el("span", "badge", a.model ? brainLabel(a.model) : "Default brain"));
  if (a.every_raw) badges.appendChild(el("span", "badge hot", everyText(a) + (a.next && !a.running ? " · next " + untilText(a.next) : "")));
  if (a.running) badges.appendChild(el("span", "badge run", "running now"));
  if (a.isolated) badges.appendChild(el("span", "badge", "🔒 sealed: own files only"));
  if (a.auto) badges.appendChild(el("span", "badge", "works on its own"));
  head.appendChild(badges);
  const btns = el("div", "btns");
  btns.appendChild(btn("Chat", "primary", () => chatWith(a.name)));
  if (a.every_raw) btns.appendChild(btn(a.running ? "Running…" : "Run now", null, (b) => runNow(a.name, b)));
  btns.appendChild(btn("Edit", null, () => openForm(agentData.agents.find((x) => x.name === a.name) || a)));
  head.appendChild(btns);
  head.appendChild(el("p", "muted small", "Folder: " + a.workspace_path));
  page.appendChild(head);

  const liveSec = section(page, a.running ? "● Live now" : "Last run, step by step", a.running);
  const liveBox = el("div");
  liveSec.appendChild(liveBox);
  const fetchLive = () => loadLive(a.name, liveBox).catch((e) => toast(e.message));
  if (a.running) fetchLive(); else liveSec.addEventListener("toggle", () => { if (liveSec.open) fetchLive(); }, { once: true });

  // media first: it's what you came to see
  const media = section(page, `Made by @${a.name} (${a.media.length})`, true);
  if (!a.media.length) media.appendChild(el("p", "muted", "Nothing yet."));
  const grid = el("div", "grid");
  for (const m of a.media) grid.appendChild(thumb(a.name, m, false));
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
  prompt.appendChild(btn("Edit prompt & settings", "wide", () => openForm(agentData.agents.find((x) => x.name === a.name) || a)));

  if (a.memory.length) {
    const mem = section(page, "Memory", false);
    for (const f of a.memory) mem.appendChild(fileEditor(a.name, f));
  }

  const chats = section(page, "Conversations", false);
  const st = await api("GET", "/api/state");
  const mine = st.sessions.filter((s) => s.model === "@" + a.name);
  if (!mine.length) chats.appendChild(el("p", "muted", "None yet."));
  for (const s of mine.slice(0, 30)) {
    const row = el("button", "row-btn", `${when(s.updated)} · ${s.first || "(scheduled run)"}`);
    row.onclick = () => { showTab("chat"); openSession(s.id).catch((e) => notice(e.message)); };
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
    body.appendChild(el("p", "muted small", path + (f.truncated ? " (first 200 KB)" : "")));
    if (f.truncated) body.appendChild(el("pre", "file", f.text));
    else body.appendChild(fileEditor(agent, f));
  });
}

async function chatWith(name) {
  $("sheet").hidden = true;
  showTab("chat");
  const s = await api("POST", "/api/sessions", { model: "@" + name, mode: "agent" });
  await refreshSessions();
  await openSession(s.id);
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
let studioRef = "";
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
let studioKind = "ad";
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
}
async function studioQuick(b) {
  b.disabled = true;
  try {
    const kind = studioKind;
    const payload = { kind, prompt: $("s-prompt").value.trim(), to: $("s-to").value };
    if (kind === "image") Object.assign(payload, { product: $("s-product").value, shape: $("s-shape").value });
    if (kind === "music") Object.assign(payload, { lyrics: $("s-lyrics").value, seconds: +$("s-seconds").value });
    if (kind === "voice") payload.speaker = $("s-speaker").value;
    if (kind === "photo" || kind === "clip") {
      if (!studioRef) throw new Error("Choose one photo.");
      payload.images = [studioRef];
      if (kind === "photo") payload.photo_model = $("s-photo-model").value;
    }
    await api("POST", "/api/studio/quick", payload);
    $("studio").open = false;
    toast(KINDS[kind][5]);
    await loadStudio();
  } finally { b.disabled = false; }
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
async function studioMake(b) {
  b.disabled = true;
  try {
    await api("POST", "/api/studio/make", studioForm());
    $("studio").open = false;
    toast("Queued. It shows below while it's being made.");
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
  const im = el("img"); im.src = mediaUrl(job.to, v.poster); im.loading = "lazy"; th.appendChild(im);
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
    toast("Logged: the income agent tracks its views from here"); await loadStudio();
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
    if (job.status !== "done" || job.kind === "game") continue;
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
    head.appendChild(el("h3", null, ({ "3d": "🧊 ", train: "🎓 ", image: "🖼️ ", music: "🎵 ", game: "🎮 " }[j.kind] || "🎬 ") + (j.title || j.lines[0] || "Ad")));
    const mins = Math.round(((j.finished || Date.now() / 1000) - (j.started || j.created)) / 60);
    const label = { queued: "waiting", running: `making… ${mins} min`, done: `done in ${mins} min`, error: "failed" }[j.status];
    head.appendChild(el("span", "badge" + (j.status === "running" ? " hot" : ""), label));
    c.appendChild(head);
    if (j.status === "error") c.appendChild(el("p", "bad small", j.error));
    if (j.status === "running") c.appendChild(el("p", "muted small", (j.stage ? "Now: " + j.stage + ". " : "") + "You can close the app."));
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
      } else if (["image", "music", "clip", "photo", "voice"].includes(j.kind)) {
        const r = el("div", "grid");
        for (const v of j.videos) r.appendChild(thumb(j.to, { file: v.file, kind: studioMediaKind(j.kind),
          meta: { title: j.title }, size: 0, ts: j.finished }));
        c.appendChild(r);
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
    studioTimer = setTimeout(() => { if (currentTab === "media") loadStudio().catch(() => {}); }, 20000);
}
function initStudio() {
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
  $("s-3d").onclick = (e) => { e.preventDefault(); studioQueue(e.target, "/api/studio/make3d",
    "Queued. A 3D model takes about 3-5 minutes; it shows below.").catch((err) => toast(err.message)); };
  $("s-train").onclick = (e) => { e.preventDefault(); studioQueue(e.target, "/api/studio/train",
    "Queued. Training takes about 30-60 minutes; two test photos show below when it's done.").catch((err) => toast(err.message)); };
  $("s-draft").onclick = (e) => { e.preventDefault(); studioDraft(e.target).catch((err) => toast(err.message)); };
  $("s-make").onclick = (e) => { e.preventDefault(); studioMake(e.target).catch((err) => toast(err.message)); };
}

// ── System tab ───────────────────────────────────────────────────────────
async function loadSystem() {
  if (!$("system-page").firstChild) $("system-page").appendChild(el("p", "muted", "Checking this PC…"));
  const s = await api("GET", "/api/system");
  const page = $("system-page");
  page.textContent = "";
  const card = (title) => { const c = el("div", "card"); c.appendChild(el("h3", null, title)); page.appendChild(c); return c; };

  const g = card("GPU");
  if (s.gpu) {
    const pct = Math.round(100 * s.gpu.vram_used_mb / s.gpu.vram_total_mb);
    g.appendChild(el("p", null, `${s.gpu.name} · ${s.gpu.temp_c}°C · ${s.gpu.util_pct}% busy`));
    const bar = el("div", "meter"); const fill = el("div"); fill.style.width = pct + "%"; bar.appendChild(fill); g.appendChild(bar);
    g.appendChild(el("p", "muted small", `VRAM ${(s.gpu.vram_used_mb / 1024).toFixed(1)} / ${(s.gpu.vram_total_mb / 1024).toFixed(1)} GB`));
  } else g.appendChild(el("p", "muted", "nvidia-smi not answering"));

  const m = card("Models");
  m.appendChild(el("p", null, s.ollama ? (s.loaded_models.length ? "Loaded: " + s.loaded_models.map((x) => `${x.name} (${x.vram_gb} GB on GPU)`).join(", ") : "Nothing loaded (loads on the next message)") : "Ollama is not answering"));
  m.appendChild(el("p", null, "Image/video engine (ComfyUI): " + (s.comfyui ? "running" : "stopped (starts when needed)")));
  m.appendChild(el("p", "muted small", `Disk: ${s.disk.free_gb} GB free of ${s.disk.total_gb} GB`));

  const j = card("Schedule");
  if (!s.jobs.length) j.appendChild(el("p", "muted", "The scheduler is not running in this gateway."));
  for (const job of s.jobs) {
    const row = el("div", "job");
    row.appendChild(el("span", "grow", `${job.name} · every ${job.every >= 86400 ? job.every / 86400 + " d" : job.every / 3600 + " h"}`));
    row.appendChild(el("span", "muted small", s.running === job.name ? "running now" : "next " + untilText(job.next)));
    const name = job.name.replace(/^@/, "");
    row.appendChild(btn("Run", "small-btn", (b) => runNow(name, b)));
    j.appendChild(row);
  }

  const r = card("Recent runs");
  for (const x of s.runs.slice(0, 25)) {
    const d = el("details", "run " + (x.ok ? "ok" : "fail"));
    d.appendChild(el("summary", null, `${x.ok ? "✓" : "✗"} ${x.job} · ${whenIso(x.ts)} · ${Math.round(x.seconds)} s`));
    d.appendChild(el("p", "pre", String(x.result || x.error || "").replace(/^done:\s*/, "")));
    r.appendChild(d);
  }

  const fb = card("Facebook Page");
  const posts = await api("GET", "/api/posts").catch(() => ({}));
  if (posts.available === false) fb.remove();          // an engine without the posting layer
  if (posts.connected) fb.appendChild(el("p", null, "Connected. Agents can post and answer comments."));
  else {
    fb.appendChild(el("p", "muted small", "From developers.facebook.com: App ID and App Secret (App settings › Basic), and the token from the Graph API Explorer (Get Page Access Token, tick your Page). Saved on this PC only; agents can't read it."));
    const field = (label, type) => { const l = el("label", "field"); l.appendChild(el("span", null, label));
      const i = el("input"); i.type = type; i.autocomplete = "off"; i.spellcheck = false; l.appendChild(i); fb.appendChild(l); return i; };
    const id = field("App ID", "text"), secret = field("App Secret", "password"), tok = field("Token from the Explorer", "password");
    id.inputMode = "numeric";
    const pick = el("select"); pick.hidden = true; fb.appendChild(pick);
    fb.appendChild(btn("Connect", "primary wide", async (b) => {
      b.disabled = true;
      try {
        const r = await api("POST", "/api/connect/facebook", { app_id: id.value, app_secret: secret.value,
                                                               user_token: tok.value, page: pick.hidden ? "" : pick.value });
        if (r.choose) {
          pick.textContent = "";
          for (const p of r.choose) { const o = el("option", null, p.name); o.value = p.id; pick.appendChild(o); }
          pick.hidden = false; toast("Pick the Page, then tap Connect again");
        } else { toast("Connected to " + r.connected); loadSystem().catch(() => {}); }
      } finally { b.disabled = false; }
    }));
  }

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
  $("sheet-title").textContent = view === "chats" ? "Chats" : (editing ? "Edit @" + editing : "New agent");
}

let chatRows = [];
function renderChats() {
  const q = $("chat-filter").value.trim().toLowerCase(), list = $("chat-list");
  list.textContent = "";
  const rows = chatRows.filter((s) => !q || (s.first + " " + s.model).toLowerCase().includes(q));
  if (!rows.length) list.appendChild(el("p", "muted", q ? "No chats match." : "No chats yet."));
  for (const s of rows) {
    const card = el("div", "card chat" + (s.id === sid ? " current" : ""));
    card.appendChild(el("h3", null, s.first || "(empty)"));
    card.appendChild(el("p", null, `${when(s.updated)} · ${s.model.startsWith("@") ? s.model : brainLabel(s.model)} · ${s.mode} · ${s.messages} msgs`));
    const btns = el("div", "btns"), open = el("button", null, "Open"), del = el("button", "danger", "Delete");
    open.onclick = () => { $("sheet").hidden = true; openSession(s.id).catch((e) => notice(e.message)); };
    del.onclick = () => deleteChat(s).catch((e) => notice(e.message));
    btns.append(open, del); card.appendChild(btns);
    list.appendChild(card);
  }
}
async function openChats() {
  chatRows = (await refreshSessions()).sessions;
  $("chat-filter").value = "";
  showSheet("chats"); renderChats();
}
async function deleteChat(s) {
  if (!confirm(`Delete "${(s.first || "(empty)").slice(0, 60)}"? This can't be undone.`)) return;
  await api("POST", `/api/sessions/${s.id}/delete`);
  chatRows = chatRows.filter((x) => x.id !== s.id);
  if (s.id === sid) {
    sid = null;
    if (chatRows.length) await openSession(chatRows[0].id); else await newSession();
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
  $("a-sched").checked = !!a.every;
  const every = $("a-every");
  for (const o of [...every.options]) if (o.value === "custom") o.remove();
  if (a.every === "custom") every.appendChild(el("option", null, everyText(a) + " (as set)")).value = "custom";
  every.value = a.every || "daily";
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
  const body = {
    original: editing, name: $("a-name").value, description: $("a-desc").value, role: $("a-role").value,
    model: $("a-model").value, can_act: $("a-act").checked, commands: $("a-cmd").checked, web: $("a-web").checked, media: $("a-media").checked, auto: $("a-auto").checked,
    every: $("a-sched").checked ? $("a-every").value : "", task: $("a-task").value, workspace: $("a-ws").value,
  };
  $("a-save").disabled = true; $("a-msg").textContent = "";
  try {
    const saved = await api("POST", "/api/agents", body);
    $("sheet").hidden = true;
    await refreshSessions();
    openAgent = saved.name;
    showTab("agents");
  } catch (e) { $("a-msg").textContent = e.message; }
  finally { $("a-save").disabled = false; }
}

async function deleteAgent() {
  if (!editing || !confirm(`Delete the agent "${editing}"? Its past conversations and files stay.`)) return;
  try {
    await api("POST", `/api/agents/${encodeURIComponent(editing)}/delete`);
    $("sheet").hidden = true; openAgent = null;
    await refreshSessions(); showTab("agents");
  } catch (e) { $("a-msg").textContent = e.message; }
}

function initTabs() {
  for (const b of document.querySelectorAll("#tabs button")) b.onclick = () => showTab(b.dataset.tab);
  $("open-chats").onclick = () => openChats().catch((e) => notice(e.message));
  $("chat-filter").addEventListener("input", renderChats);
  $("sheet-back").onclick = () => { $("sheet").hidden = true; };
  $("viewer-close").onclick = closeViewer;
  $("agent-back").onclick = () => { openAgent = null; loadDashboard().catch((e) => toast(e.message)); };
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
