// Home: the main chat and every agent like contacts, one chat with each. The dial around a letter shows what somebody is doing; everything
// you can set about them is behind their name. Nothing here asks you to pick a session, a mode or a model first.
"use strict";

let people = [], doing = {}, who = null, homeTimer = null, homeSeen = "";
let teaching = null;                           // is it watching the PC? null: this computer cannot
let visit = 0;                                 // grows with every chat opened or left: what was asked for an earlier one comes too late
let asked = 0, shown = 0;                      // the same for the list
const drafts = {};                             // what you wrote or attached and did not send, by whom it is for
const wide = window.matchMedia("(min-width: 900px)");
const person = (w) => people.find((p) => p.who === w) || { who: w, name: w ? w.slice(1) : "VaultOne", about: "", state: "rest", line: "", ts: 0 };

function face(p, big) {                      // a vault dial: the ring turns while somebody works. Colour comes from the name, so it is always the same one
  let h = 7;
  for (const c of p.who) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const f = el("span", `dial c${p.who ? 1 + h % 8 : 0}` + (big ? " big" : ""));
  f.dataset.state = p.state;
  f.setAttribute("aria-hidden", "true");
  f.append(el("i"), el("b", null, p.name.slice(0, 1).toUpperCase()));
  return f;
}

function shortTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000), days = Math.floor((new Date().setHours(24, 0, 0, 0) - d) / 864e5);
  return days < 1 ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : days < 2 ? "Yesterday"
    : days < 7 ? d.toLocaleDateString([], { weekday: "short" }) : d.toLocaleDateString([], { month: "short", day: "numeric" });
}
function rhythm(p) { const t = scheduleText({ every_raw: p.every, at: p.at, on: p.on }); return t && t + (p.next ? ", next " + untilText(p.next) : ""); }

// ── the list ─────────────────────────────────────────────────────────────
async function refreshHome() {
  clearTimeout(homeTimer);
  homeTimer = setTimeout(() => refreshHome().catch(() => {}), document.hidden ? 60000 : 5000);
  if (document.hidden || (currentTab !== "chat" && people.length)) return;
  const n = ++asked, finding = $("home-find").value.trim();
  const [d] = await Promise.all([api("GET", "/api/contacts"), finding ? refreshSessions() : null]);
  if (n < shown) return;
  shown = n;
  people = d.contacts; doing = d.doing; teaching = d.teach;
  $("agent-warn").textContent = d.warnings.length ? "Skipped: " + d.warnings.join("; ") : "";
  drawHome(); drawHead(); drawTeach();
  if (isGroup(who)) { const w = who; drawGroup(w, await api("GET", "/api/rooms/" + w.slice(1))); }
}

function drawHome() {
  const q = $("home-find").value.trim().toLowerCase(), seen = JSON.parse(load("seen") || "{}");
  const now = JSON.stringify([people, q, who, load("seen"), q && chatRows]);
  if (now === homeSeen) return;                                 // an unchanged list is not built again: a tap in between got lost
  homeSeen = now;
  const list = $("home-list"), at = document.activeElement?.dataset?.key;
  list.textContent = "";
  for (const p of people.filter((x) => !q || (x.name + " " + x.about).toLowerCase().includes(q))) {
    const row = el("button", "person" + (p.who === who ? " on" : "")), mid = el("span", "person-text"), top = el("span", "person-top");
    const fresh = p.ts > (seen[p.who] ?? p.ts) && p.who !== who;
    row.classList.toggle("fresh", fresh);
    top.append(el("b", null, p.name + (p.isolated ? " 🔒" : "")), el("time", null, shortTime(p.ts)));
    mid.append(top, el("span", "person-line " + p.state, p.line || p.about));
    row.append(face(p), mid);
    row.dataset.key = p.who || "main";
    row.onclick = () => openPerson(p.who).catch((e) => toast(e.message));
    list.appendChild(row);
  }
  if (q) for (const s of chatRows.filter((x) => !x.scheduled && (x.first + " " + x.last).toLowerCase().includes(q)).slice(0, 20)) {
    const row = el("button", "person old"), mid = el("span", "person-text"), top = el("span", "person-top");
    top.append(el("b", null, s.first || "(empty)"), el("time", null, shortTime(s.updated)));
    mid.append(top, el("span", "person-line", person(s.model.startsWith("@") || s.folder ? s.model : "").name + ": " + s.last));
    row.appendChild(mid);
    row.dataset.key = s.id;
    row.onclick = () => openSession(s.id).catch((e) => toast(e.message));
    list.appendChild(row);
  }
  if (!list.children.length) list.appendChild(el("p", "muted center", "Nobody and nothing by that name."));
  if (at) [...list.children].find((x) => x.dataset.key === at)?.focus();      // the list is new, the keyboard stays where it was
  // the first look at somebody counts as read
  for (const p of people) if (!(p.who in seen) || p.who === who) seen[p.who] = p.ts;
  store("seen", JSON.stringify(seen));
}

// ── one chat ─────────────────────────────────────────────────────────────
function drawHead(text) {                     // `text`: what the open chat says about itself, newer than the list
  if (who === null) return;
  const p = person(who), waits = !!logEl.querySelector(".ask:not(.done)");
  const state = waits ? "asks" : busy ? "works" : p.state === "asks" || (p.state === "works" && who) ? p.state : "rest";
  let f = $("talk-face").firstChild;
  if (!f || f.dataset.who !== who) { f = face(p); f.dataset.who = who; $("talk-face").replaceChildren(f); }
  f.dataset.state = state;
  $("talk-name").textContent = p.name;
  if (text) drawHead.said = text; else if (!busy) drawHead.said = "";
  $("talk-state").textContent = state === "asks" ? "Waiting for you" : state === "works" ? (goalRound ? `Working on your goal, round ${goalRound}` : "") || drawHead.said || (busy ? "Thinking" : p.line)
    : p.group ? "Group chat" : p.bare ? "Has no model yet" : rhythm(p) || ($("bypass").getAttribute("aria-pressed") === "true" ? "Ready, asks no permission" : "Ready");
}

function putAway() { if (who !== null) drafts[who] = { text: $("text").value, photos }; }
function takeOut(w) {
  ({ text: $("text").value, photos } = drafts[w] || { text: "", photos: [] });
  showPhotos();
}
function enterTalk(w) {
  if (w !== who) { putAway(); takeOut(w); closeViewer(); }
  who = w;
  document.body.classList.add("talking");
  document.body.classList.toggle("in-group", isGroup(w));
  const now = { who: w, sid }, was = history.state;
  if (!was || was.who !== w || was.sid !== sid || was.profile) history[wide.matches || (was && "who" in was) ? "replaceState" : "pushState"](now, "");
  drawHead(); drawHome();
}
function leaveTalk() {
  visit++; putAway(); takeOut(null);
  conversation?.stop();
  if (es) { es.close(); es = null; }
  who = null; sid = null; goalRound = 0; busy = false;
  cloudRoom(null);
  document.body.classList.remove("talking");
  refreshHome().catch(() => {});
}

function emptyTalk(p) {
  const box = el("div", "hello");
  box.append(face({ ...p, state: "rest" }, true), el("h2", null, p.name), el("p", null, p.about));
  if (rhythm(p)) box.appendChild(el("p", "muted small", "Works " + rhythm(p)));
  const row = el("div", "starts");
  for (const s of p.group ? [] : isCloud(p.who) ? ["Explain this project to me", "Find a bug and fix it"] : p.who ? ["What did you do last?", "What can you do for me?"] : ["What can you do?", "Make a short video about ", "Look something up: "])
    row.appendChild(btn(s.trim(), "chip", () => { $("text").value = s; $("text").dispatchEvent(new Event("input")); $("text").focus(); }));
  if (p.mode !== "chat" && !isCloud(p.who) && !p.group) row.appendChild(btn("Work until done", "chip", () => {
    $("text").value = "/goal "; $("text").dispatchEvent(new Event("input")); $("text").focus();
  }));
  if (!p.who && teaching !== null) row.appendChild(btn("Teach it a task", "chip", () => teach(true)));
  box.appendChild(row);
  add(box);
}

// do it once on the PC, and it becomes a skill: what was seen is put in the message box, so you read it before it is sent
async function teach(on) {
  try {
    const r = await api("POST", "/api/teach", { on });
    teaching = r.on;
    if (!on) {
      if (who !== "") await openPerson("");
      if (r.text) { $("text").value = [$("text").value.trim(), r.text].filter(Boolean).join("\n\n"); $("text").dispatchEvent(new Event("input")); }
      toast(r.text ? "This is what it saw. Take out what it should not know, then send it." : "It saw no clicks. Nothing was kept.");
    }
  } catch (e) { toast(e.message); }
  drawTeach();
}
function drawTeach() { $("teach").hidden = !teaching; }

// what they did on their own, and what they wrote to you, stands in the chat with them
async function theirNews(p, since) {
  if (p.run && p.run.ts > since && p.run.text) {
    const c = el("details", "ran" + (p.run.ok ? "" : " bad"));
    c.append(el("summary", null, `${p.run.ok ? "Worked on its own" : "A run failed"} · ${when(p.run.ts)}`), el("p", "pre", p.run.text));
    c.open = p.run.text.length < 400;
    add(c);
  }
  if (!p.who || p.state !== "asks") return;
  const { messages } = await api("GET", "/api/messages");
  if (who !== p.who) return;
  for (const m of messages.filter((x) => "@" + x.from === p.who)) { const c = messageCard(m, () => { c.remove(); refreshHome().catch(() => {}); }); add(c); }
}

async function openPerson(w) {
  if (isGroup(w)) return openGroup(w);
  const p = person(w);
  if (!p.sid) freshTalk(w); else if (!await openSession(p.sid)) return;
  await theirNews(p, p.sid ? (chatRows.find((s) => s.id === p.sid) || {}).updated || 0 : 0);
  logEl.scrollTop = logEl.scrollHeight;
}

// a new chat is made with its first message, so looking at somebody leaves no empty one behind
function freshTalk(w) {
  const p = person(w);
  visit++;
  conversation?.stop();
  if (es) { es.close(); es = null; }
  sid = null; sidModel = ""; clearLog(); setBusy(false);
  setMode(p.mode || "agent"); setBypass(!!p.auto); if (w && !isGroup(w)) $("model").value = w; else if ($("model").value.startsWith("@")) $("model").value = (models.find((m) => m.default) || {}).name;
  enterTalk(w); cloudRoom(null); emptyTalk(person(w));
  if (!wide.matches) return;
  $("text").focus();
}
let creating = null;
function ensureSession() {
  if (sid) return Promise.resolve(sid);
  if (creating?.at !== visit) {
    const at = visit;
    creating = { at, id: createSession().finally(() => { if (creating?.at === at) creating = null; }) };
  }
  return creating.id;
}
async function createSession() {
  const at = visit, s = await api("POST", "/api/sessions", { model: who || ($("model").value.startsWith("@") ? null : $("model").value), mode: document.querySelector(".modes button.on")?.dataset.mode || "agent", ...cloudForm() });
  if (at !== visit || !await openSession(s.id, s)) throw new Error("Not sent: you opened another chat.");
  return s.id;
}

// ── a group: the sealed agents of one room, and you ──────────────────────
const isGroup = (w) => !!w && w.startsWith("#");
async function openGroup(w) {
  freshTalk(w);
  await drawGroup(w, await api("GET", "/api/rooms/" + w.slice(1)));
  logEl.scrollTop = logEl.scrollHeight;
}
function drawGroup(w, d) {
  const at = JSON.stringify(d.notes);
  if (who !== w || logEl.notes === at && logEl.querySelector(".msg")) return;
  const low = nearBottom(), names = person(w).group || {};
  clearLog();
  if (!d.notes.length) emptyTalk(person(w));
  for (const n of d.notes) {
    if (n.from === "you") { logEl.appendChild(el("div", "msg user", n.text)); continue; }
    logEl.append(el("p", "muted small by", `${names[n.from] || n.from} · ${when(n.ts)}`), rich(n.text));
  }
  logEl.notes = at;
  if (low) logEl.scrollTop = logEl.scrollHeight;
}
async function sayToGroup(w, text) {
  drawGroup(w, await api("POST", "/api/rooms/" + w.slice(1), { text }));
  logEl.scrollTop = logEl.scrollHeight;
  refreshHome().catch(() => {});
}

// ── behind the name ──────────────────────────────────────────────────────
async function openProfile() {
  if (isGroup(who)) return;                    // everything to set is behind each one's own name
  const p = person(who);
  history.pushState({ ...history.state, profile: true }, "");
  behind(true);
  $("profile-title").textContent = p.name;
  $("profile-face").replaceChildren(face({ ...p, state: "rest" }, true));
  $("profile-about").textContent = p.about;
  $("agent-page").hidden = !who;
  $("agent-page").textContent = "";
  $("profile").hidden = false;
  $("profile-close").focus();
  if (!cloudProfile() && who) await showAgent(who.slice(1));
}
function behind(on) { for (const x of document.querySelectorAll("section.tab, #tabs")) x.inert = on; }      // Tab stays in what is open
function closeProfile() {
  if ($("profile").hidden) return false;
  $("profile").hidden = true; openAgent = null; clearTimeout(liveTimer);
  behind(false); $("talk-who").focus();
  return true;
}

function backTo(s) {                            // a reload and the back gesture: the very chat that was open, not the newest with the same one
  if (!s || !("who" in s)) return leaveTalk();
  return (s.sid ? openSession(s.sid).catch(() => openPerson(s.who)) : openPerson(s.who)).catch((e) => toast(e.message));
}

function initHome() {
  $("home-find").addEventListener("input", drawHome);
  $("talk-back").onclick = () => { if (history.state && "who" in history.state && !wide.matches) history.back(); else leaveTalk(); };
  $("talk-who").onclick = () => openProfile().catch((e) => toast(e.message));
  $("profile-close").onclick = () => history.back();
  $("new").onclick = () => freshTalk(who || "");
  $("teach-done").onclick = () => teach(false);
  $("past").onclick = () => openChats().catch((e) => toast(e.message));
  window.addEventListener("popstate", (e) => {
    $("sheet").hidden = true; closeViewer();              // a project picked after going back was for no chat
    if (closeProfile() && e.state && e.state.who === who && e.state.sid === sid) return;      // back from behind the name, not from the chat
    backTo(e.state);
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshHome().catch(() => {}); });
}
