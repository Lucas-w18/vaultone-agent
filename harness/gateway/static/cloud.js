// Claude and Codex in the list: the project they work in, what they may see, and what they changed. The rest of a chat is app.js and home.js.
"use strict";
let room = null;                                // what the open chat with one of them is set to; before the first message only the page knows it
let halt = null;

const isCloud = (w) => !!w && person(w).provider === "cloud";
const leaf = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path;
const under = (path, root) => path === root || path.startsWith(root.replace(/[\\/]$/, "") + (root.includes("\\") ? "\\" : "/"));
const sees = (path) => room.see.some((r) => under(path, r)) && !room.hide.some((r) => under(path, r));

function cloudRoom(s) {                         // s: the chat as the server tells it, or null for a new one
  both = "";
  let last = null;
  if (!s && isCloud(who)) {
    try { last = JSON.parse(load("vo-room-" + who) || "null"); } catch { /* start with no project */ }
    if (typeof last?.folder !== "string" || !Array.isArray(last.see) || !Array.isArray(last.hide)) last = null;
  }
  room = !isCloud(who) ? null : s ? { ...s.cloud, repeat: s.repeat, fixed: true } : last ? { ...last, kept: false, fixed: false } : { folder: "", copy: false, see: [], hide: [], brain: "" };
  drawRoom();
}
function remember() {
  const { folder, copy, see, hide, brain } = room;
  store("vo-room-" + who, JSON.stringify({ folder, copy, see, hide, brain: brain || "" }));
}
function cloudForm() {
  if (!room) return {};
  if (!room.folder) { pickFolder(); throw new Error("Pick a project first."); }
  remember();
  return { folder: room.folder, copy: room.copy || !!both, see: room.see, hide: room.hide, brain: room.brain || "", talk: $("mode-chat").classList.contains("on"), permission: $("bypass").getAttribute("aria-pressed") === "true" ? "full" : "edits" };
}
async function setRoom(name, value) {
  const at = visit, target = room;
  if (sid) await api("POST", `/api/sessions/${sid}/${name}`, { [name]: value });
  if (at !== visit || target !== room) return;
  room[name] = value;
  remember(); drawRoom();
}

// the line over the message box: where it works, and Stop while it does
function drawRoom() {
  let bar = $("room");
  if (!bar) { bar = el("div", "room"); bar.id = "room"; $("composer").before(bar); }
  bar.hidden = !room;
  document.body.classList.toggle("in-room", !!room);      // hands-free is for your own models
  if (!room) return;
  const inside = room.hide.length, folder = btn(room.folder ? leaf(room.folder) + (room.copy ? ", a copy" : "") : "Pick a project", "chip" + (room.folder ? "" : " on"), () => room.fixed ? openProfile().catch((e) => toast(e.message)) : pickFolder());
  const seen = btn(inside ? `${inside} hidden` : "Sees the whole project", "chip", () => pickSeen());
  const changes = btn("Changes", "chip", () => showChanges().catch((e) => toast(e.message)));
  const also = room.folder && !sid ? others().map((p) => btn(`Ask ${p.name} too`, "chip" + (both === p.who ? " on" : ""), () => { both = both === p.who ? "" : p.who; drawRoom(); })) : [];
  halt = btn("Stop", "chip stop", () => api("POST", `/api/sessions/${sid}/stop`, {}).catch((e) => toast(e.message)));
  const todo = room.folder && !sid ? [btn("From GitHub", "chip", () => pickTask())] : [];
  bar.replaceChildren(folder, ...(room.folder ? [seen] : []), ...todo, ...also, ...(sid ? [changes] : []), halt);
  halt.hidden = !busy;
}

// ── one list for both: pick a project, or tick what it may see ───────────
const page = (title, box) => openViewer(title, (body) => body.append(box));

async function pickFolder(path) {
  const at = room;                         // not `visit`: that is already the next chat's while it is on its way
  try {
    const box = el("div", "folders");
    if (path === undefined) {
      const { projects } = await api("GET", "/api/projects");
      if (at !== room) return;
      for (const p of projects) box.appendChild(line(p.name, p.path, () => useFolder(p.path)));
      if (projects.length) box.append(btn("Another folder", "wide", () => pickFolder("")));
      else return pickFolder("");
    } else {
      const d = await api("GET", "/api/folders?path=" + encodeURIComponent(path));
      if (at !== room) return;
      if (d.path) box.append(btn(`Work in ${leaf(d.path)}`, "wide primary", () => useFolder(d.path)));
      if (d.up !== null) box.append(line("‹ Up", d.up, () => pickFolder(d.up)));
      for (const f of d.folders) box.append(line(f.name, f.git ? "project" : "", () => pickFolder(f.path)));
    }
    page("Where should it work?", box);
  } catch (e) { toast(e.message); }
}
function line(name, note, go) {
  const b = btn("", "row-btn", go);
  b.type = "button";                            // in the New agent form a tap also sent the form
  b.append(el("b", null, name), ...(note ? [el("span", "muted small", note)] : []));
  return b;
}
function useFolder(path) {
  closeViewer();
  const brain = room.brain;
  if (sid) { closeProfile(); freshTalk(who); }      // a chat belongs to its project: another one is a new chat
  Object.assign(room, { folder: path, see: [path], hide: [], brain });
  remember(); drawRoom(); $("text").focus();
}

async function pickSeen(path = room.folder) {
  const at = room;
  try {
    const d = await api("GET", "/api/folders?path=" + encodeURIComponent(path)), box = el("div", "folders");
    if (at !== room) return;
    box.append(el("p", "muted", "Ticked is what it may open. What it opens goes to the company behind it. Your VaultOne chats, notes and keys are never on this list."));
    if (path !== room.folder) box.append(line("‹ " + leaf(room.folder), "", () => pickSeen()));
    for (const [f, isFolder] of [...d.folders.map((x) => [x, true]), ...d.files.map((x) => [x, false])]) {
      const row = el("div", "tick"), check = el("input"), label = el("label", null);
      check.type = "checkbox"; check.checked = sees(f.path);
      check.onchange = () => tick(f.path, check.checked).catch((e) => { check.checked = !check.checked; toast(e.message); });
      label.append(check, el("span", null, f.name));
      row.append(label, ...(isFolder ? [btn("›", "link", () => pickSeen(f.path))] : []));
      box.append(row);
    }
    page("Can see", box);
  } catch (e) { toast(e.message); }
}
let ticking = null;
function tick(path, on) {
  const at = visit, target = room;
  const saved = (ticking || Promise.resolve()).then(() => { if (visit === at && target === room) return updateTick(path, on); })
    .finally(() => { if (ticking === saved) ticking = null; });
  ticking = saved;
  return saved;
}
async function updateTick(path, on) {
  const hide = room.hide.filter((h) => !under(h, path));
  if (!on) hide.push(path);
  else if (hide.some((h) => under(path, h))) throw new Error("The folder above it is not ticked. Tick that one first.");
  await setRoom("hide", hide);
}

// an issue or a pull request becomes the first message: you read it before it is sent
async function pickTask() {
  const at = visit, target = room;
  try {
    const { tasks } = await api("GET", "/api/tasks?path=" + encodeURIComponent(room.folder)), box = el("div", "folders");
    if (at !== visit || target !== room) return;
    if (!tasks.length) box.append(el("p", "muted", "No open issues or pull requests."));
    for (const t of tasks) {
      const issue = t.kind === "issue";
      box.append(line(`#${t.number} ${t.title}`, `${issue ? "Issue" : "Pull request"} by ${t.by}`, () =>
        putInBox(`${issue ? "Work on this issue" : `Review this pull request (branch ${t.branch})`}: #${t.number} ${t.title}\n${t.url}\n\n${t.body}`.trim())));
    }
    page("Open on GitHub", box);
  } catch (e) { toast(e.message); }
}

// ── what changed: comment on a line, commit it, make a pull request ──────
function notesText(notes) {
  return notes.map((n) => `${n.file}:${n.at}\n> ${n.line}\n${n.text}`).join("\n\n");
}
function putInBox(text) {                       // you read it before it is sent
  const t = $("text");
  t.value = [t.value.trim(), text].filter(Boolean).join("\n\n");
  t.dispatchEvent(new Event("input"));
  closeViewer(); closeProfile(); t.focus();
}
function diffFile(part, file, notes, redraw) {
  const rows = part.split("\n"), first = rows.findIndex((r) => r.startsWith("@@"));
  const body = first < 0 ? [] : rows.slice(first).filter((r, i, all) => r || i < all.length - 1), count = (c) => body.filter((r) => r[0] === c).length;
  const d = el("details"), sum = el("summary"), tickBox = el("input"), pre = el("div", "diff");
  tickBox.type = "checkbox"; tickBox.checked = true; tickBox.value = file; tickBox.setAttribute("aria-label", "Commit " + file);
  tickBox.onclick = (e) => e.stopPropagation();
  sum.append(tickBox, el("b", null, file), el("span", "muted", ` +${count("+")} −${count("-")}`));
  let was = 0, now = 0;
  for (const r of body) {
    const at = r.match(/^@@ -(\d+)\S* \+(\d+)/);
    if (at) { was = +at[1]; now = +at[2]; pre.append(el("span", "at", r)); continue; }
    if (r[0] === "\\") { pre.append(el("span", "at", r)); continue; }
    const nr = r[0] === "-" ? was++ : (r[0] === "+" || was++, now++), one = el("span", r[0] === "+" ? "plus" : r[0] === "-" ? "minus" : "", r);
    one.dataset.nr = nr; one.tabIndex = 0; one.setAttribute("role", "button");
    one.onclick = () => {
      if (one.nextSibling?.className === "note") return one.nextSibling.querySelector("textarea").focus();
      const box = el("div", "note"), words = el("textarea"), note = { file, at: nr, line: r.slice(1).trim().slice(0, 200), text: "" };
      words.placeholder = `What should change in line ${nr}?`; words.rows = 2;
      words.oninput = () => { note.text = words.value.trim(); const i = notes.indexOf(note); if (note.text && i < 0) notes.push(note); if (!note.text && i >= 0) notes.splice(i, 1); redraw(); };
      box.append(words); one.after(box); words.focus();
    };
    one.onkeydown = (e) => { if (e.key === "Enter") one.click(); };
    pre.append(one);
  }
  d.append(sum, pre);
  return d;
}

async function showChanges(id = sid) {
  const at = visit;
  const s = await api("GET", "/api/sessions/" + id), chat = s.cloud, c = await api("GET", `/api/sessions/${id}/changes`), box = el("div", "changes"), notes = [];
  const name = person(s.model).name, mine = id === sid;
  const act = (path, label, cls, body, done) => btn(label, "wide " + cls, async (b) => {
    b.disabled = true;
    try { const result = await api("POST", `/api/sessions/${id}/${path}`, body()); if (at === visit) done(result); } catch (e) { toast(e.message); } finally { b.disabled = false; }
  });
  if (chat.pair) {                              // the same task, two answers
    const other = await api("GET", "/api/sessions/" + chat.pair).catch(() => null);
    if (other) {
      const tabs = el("div", "modes pair");
      for (const [who2, sid2] of [[s.model, id], [other.model, other.id]].sort()) tabs.append(btn(person(who2).name + (sid2 === other.id && other.busy ? ", working" : ""), sid2 === id ? "on" : "", () => showChanges(sid2)));
      box.append(tabs);
    }
  }
  if (at !== visit) return;
  const send = btn("", "wide primary", () => putInBox(notesText(notes))), redraw = () => { send.hidden = !notes.length || !mine; send.textContent = `Send ${notes.length} comment${notes.length > 1 ? "s" : ""} to ${name}`; };
  const parts = c.diff.split(/^(?=diff --git )/m).filter(Boolean);
  if (!parts.length) box.append(el("p", "muted", s.busy ? "Nothing changed yet." : "Nothing changed."));
  else if (mine) box.append(el("p", "muted", "Tap a line to comment on it."));
  const names = c.files.filter((x) => !x.startsWith("left out ")).map((x) => x.slice(2));
  for (const [i, part] of parts.entries()) { const d = diffFile(part, names[i], notes, redraw); d.open = parts.length < 4; box.append(d); }
  if (c.truncated) box.append(el("p", "muted", "There is more than fits here."));
  for (const f of c.files.filter((x) => x.startsWith("left out "))) box.append(el("p", "muted small", f.replace("left out", "Not shown:")));
  redraw(); box.append(send);

  if (c.branch && !chat.kept) {
    const words = el("input"), field = el("label", "field"), files = () => [...box.querySelectorAll("summary input:checked")].map((x) => x.value);
    words.value = (s.transcript.find((t) => t.role === "user") || { text: "" }).text.split("\n")[0].slice(0, 72);
    field.append(el("span", null, "What changed"), words);
    const body = () => ({ message: words.value, files: files() });
    if (parts.length) box.append(field, act("commit", `Commit on ${c.branch}`, "", body, (r) => { toast(`Committed ${r.commit} on ${r.branch}.`); showChanges(id).catch((e) => toast(e.message)); }));
    if (c.origin) {
      if (!parts.length) box.append(field);
      const where = el("p", "muted small");
      box.append(act("pr", "Push and open a pull request", "", body, (r) => {
        where.replaceChildren(el("span", null, `Pushed to ${r.branch}. `));
        if (/^https:\/\//.test(r.url)) { const a = el("a", null, "Open the pull request"); a.href = r.url; a.target = "_blank"; a.rel = "noopener"; where.append(a); }
      }), where, btn("What came back: checks and comments", "wide", async () => {
        const f = await api("GET", `/api/sessions/${id}/feedback`);
        if (at !== visit) return;
        if (f.text && mine) return putInBox(f.text);
        const open = f.checks.filter((x) => !["success", "skipped", "neutral"].includes(x.state)).length;
        toast(open ? `${open} of ${f.checks.length} checks still running.` : `Nothing to fix: ${f.checks.length} checks passed, no comments.`);
      }));
    }
  }
  if (chat.copy && parts.length && !chat.kept) box.append(act("keep", `Keep ${name}'s: put it in the project`, "primary", () => ({}), () => { closeViewer(); toast("It is in your project now, not committed."); }));
  if (chat.copy) box.append(act("drop", "Throw this copy away", "", () => ({}), () => { closeViewer(); toast("The copy is gone."); }));
  else if (parts.length && mine) box.append(btn("Undo its last message", "wide", () => { closeViewer(); api("POST", `/api/sessions/${id}/send`, { text: "/undo" }).catch((e) => toast(e.message)); }));
  page("Changes", box);
}

// one task to both, each in its own copy: the better answer is kept
let both = "";
const others = () => people.filter((p) => p.provider === "cloud" && p.who !== who);
async function alsoAsk(id, text, images, other, { folder, see, hide, permission, talk }) {
  try {                                         // the first one is on its way: a failure here is not a message that was not sent
    const twin = await api("POST", "/api/sessions", { model: other, mode: "agent", folder, see, hide, copy: true, permission, talk, pair: id });
    await api("POST", `/api/sessions/${id}/pair`, { pair: twin.id });
    await api("POST", `/api/sessions/${twin.id}/send`, images.length ? { text, images } : { text });
    toast(`${person(other).name} works on it too. Changes shows both.`);
  } catch (e) { toast(`${person(other).name} did not start: ${e.message}`); }
}

function limitsLine(p) {
  const now = Date.now() / 1000;
  return (p.limits || []).filter((l) => l.resets > now).map((l) => `${l.name}: ${Math.round(l.used * 100)}% used, full again ${when(l.resets)}`).join(" · ");
}

// behind the name: the same page as everybody, with these three in place of a schedule
// coding agents this computer already has: one tap makes each a chat, nothing is installed
async function installedAgents(fresh) {
  const form = $("agent-form");
  form.querySelector(".installed")?.remove();
  if (!fresh) return;
  const { found } = await api("GET", "/api/apps");
  if (!found.length || form.querySelector(".installed")) return;
  const box = el("div", "field installed folders");
  box.append(el("span", null, "Already on this computer"));
  for (const a of found) box.append(line(a.name, "Add ›", async () => {
    try { await api("POST", "/api/apps", { id: a.id }); await refreshHome(); $("sheet").hidden = true; toast(`${a.name} is in your chats.`); } catch (e) { toast(e.message); }
  }));
  box.append(el("p", "muted small", "These use your own account with them. What they read goes to the company behind them."));
  form.prepend(box);
}
function leaveChats(p) {
  return btn("Take out of my chats", "wide", async () => {
    if (!confirm(`Take ${p.name} out of your chats? The app itself stays on the computer.`)) return;
    try { await api("POST", "/api/apps", { id: who, remove: true }); closeProfile(); leaveTalk(); await refreshHome(); } catch (e) { toast(e.message); }
  });
}

function cloudProfile() {
  const on = isCloud(who);
  $("model").closest(".field").hidden = on;
  if (!on) return false;
  const pane = $("agent-page"), p = person(who);
  const brain = el("label", "field"), pick = el("select");
  for (const [id, name] of [["", "The usual one"], ...(p.brains || [])]) pick.append(Object.assign(el("option", null, name), { value: id }));
  pick.value = room.brain || "";
  pick.onchange = () => setRoom("brain", pick.value).catch((e) => { pick.value = room.brain || ""; toast(e.message); });
  brain.append(el("span", null, "Answered by"), pick);
  const where = el("div", "field"), copy = el("label", "field check"), box = el("input");
  where.append(el("span", null, "Works in"), line(room.folder ? leaf(room.folder) : "Pick a project", room.folder ? "Change ›" : "", () => pickFolder()));
  box.type = "checkbox"; box.checked = room.copy; box.disabled = !!room.fixed;
  box.onchange = () => { room.copy = box.checked; remember(); drawRoom(); };
  copy.append(box, el("span", null, "In a copy, so you can keep or throw away"));
  const seen = el("div", "field");
  seen.append(el("span", null, "Can see"), line(room.hide.length ? `The project without ${room.hide.map(leaf).join(", ")}` : "The whole project", "Change ›", () => room.folder ? pickSeen() : pickFolder()));
  const left = limitsLine(p);
  const daily = el("div", "field");
  if (sid) {
    const at = el("input"), words = el("textarea"), now = room.repeat || {}, here = visit;
    const save = (body, said) => async () => {
      const result = await api("POST", `/api/sessions/${sid}/repeat`, body());
      if (visit !== here) return;
      room.repeat = result.repeat; toast(said); cloudProfile();
    };
    at.type = "time"; at.value = (now.at || "").padStart(5, now.at ? "0" : ""); at.setAttribute("aria-label", "Time");
    words.rows = 2; words.value = now.text || ""; words.placeholder = "What it should do then, for example: update the dependencies and run the tests";
    daily.append(el("span", null, "Every day at"), at, words, btn(now.at ? "Save" : "Start", "wide", save(() => ({ at: at.value, text: words.value }), "It will do that every day.")),
      ...(now.at ? [btn("Stop doing that", "wide", save(() => ({}), "Stopped."))] : []));
  }
  pane.hidden = false;
  pane.replaceChildren(...(left ? [el("p", "muted small", left)] : []), brain, where, copy, seen, ...(sid ? [daily, btn("Changes", "wide", () => showChanges().catch((e) => toast(e.message)))] : []),
    ...(["claude", "codex"].includes(who) ? [] : [leaveChats(p)]),
    el("p", "muted small", "It works on your own subscription, in the app you already have on this computer."));
  return true;
}
