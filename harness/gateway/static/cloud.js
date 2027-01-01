// Claude and Codex in the list: the project they work in, what they may see, and what they changed. The rest of a chat is app.js and home.js.
"use strict";
let room = null;                                // what the open chat with one of them is set to; before the first message only the page knows it
let halt = null;

const isCloud = (w) => !!w && person(w).provider === "cloud";
const leaf = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path;
const under = (path, root) => path === root || path.startsWith(root.replace(/[\\/]$/, "") + (root.includes("\\") ? "\\" : "/"));
const sees = (path) => room.see.some((r) => under(path, r)) && !room.hide.some((r) => under(path, r));

function cloudRoom(s) {                         // s: the chat as the server tells it, or null for a new one
  const last = JSON.parse(load("vo-room-" + who) || "null");
  room = !isCloud(who) ? null : s ? { ...s.cloud, fixed: true } : last ? { ...last, kept: false, fixed: false } : { folder: "", copy: false, see: [], hide: [], brain: "" };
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
  return { folder: room.folder, copy: room.copy, see: room.see, hide: room.hide, brain: room.brain || "", permission: $("bypass").getAttribute("aria-pressed") === "true" ? "full" : "edits" };
}
async function setRoom(name, value) {
  if (sid) await api("POST", `/api/sessions/${sid}/${name}`, { [name]: value });
  room[name] = value;
  remember(); drawRoom();
}

// the line over the message box: where it works, and Stop while it does
function drawRoom() {
  let bar = $("room");
  if (!bar) { bar = el("div", "room"); bar.id = "room"; $("composer").before(bar); }
  bar.hidden = !room;
  document.body.classList.toggle("in-room", !!room);      // no photos and no hands-free with these two yet
  if (!room) return;
  const inside = room.hide.length, folder = btn(room.folder ? leaf(room.folder) + (room.copy ? ", a copy" : "") : "Pick a project", "chip" + (room.folder ? "" : " on"), () => room.fixed ? openProfile().catch((e) => toast(e.message)) : pickFolder());
  const seen = btn(inside ? `${inside} hidden` : "Sees the whole project", "chip", () => pickSeen());
  const changes = btn("Changes", "chip", () => showChanges().catch((e) => toast(e.message)));
  halt = btn("Stop", "chip stop", () => api("POST", `/api/sessions/${sid}/stop`, {}).catch((e) => toast(e.message)));
  bar.replaceChildren(folder, ...(room.folder ? [seen] : []), ...(sid ? [changes] : []), halt);
  halt.hidden = !busy;
}

// ── one list for both: pick a project, or tick what it may see ───────────
const page = (title, box) => openViewer(title, (body) => body.append(box));

async function pickFolder(path) {
  try {
    const box = el("div", "folders");
    if (path === undefined) {
      const { projects } = await api("GET", "/api/projects");
      for (const p of projects) box.appendChild(line(p.name, p.path, () => useFolder(p.path)));
      if (projects.length) box.append(btn("Another folder", "wide", () => pickFolder("")));
      else return pickFolder("");
    } else {
      const d = await api("GET", "/api/folders?path=" + encodeURIComponent(path));
      if (d.path) box.append(btn(`Work in ${leaf(d.path)}`, "wide primary", () => useFolder(d.path)));
      if (d.up !== null) box.append(line("‹ Up", d.up, () => pickFolder(d.up)));
      for (const f of d.folders) box.append(line(f.name, f.git ? "project" : "", () => pickFolder(f.path)));
    }
    page("Where should it work?", box);
  } catch (e) { toast(e.message); }
}
function line(name, note, go) {
  const b = btn("", "row-btn", go);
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
  try {
    const d = await api("GET", "/api/folders?path=" + encodeURIComponent(path)), box = el("div", "folders");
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
async function tick(path, on) {
  const hide = room.hide.filter((h) => !under(h, path));
  if (!on) hide.push(path);
  else if (hide.some((h) => under(path, h))) throw new Error("The folder above it is not ticked. Tick that one first.");
  await setRoom("hide", hide);
}

async function showChanges() {
  const id = sid, c = await api("GET", `/api/sessions/${id}/changes`), box = el("div", "changes");
  if (!c.files.length) box.append(el("p", "muted", "Nothing changed."));
  for (const part of c.diff.split(/^(?=diff --git )/m).filter(Boolean)) {
    const d = el("details"), rows = part.split("\n"), pre = el("pre", "diff");
    const body = rows.slice(Math.max(0, rows.findIndex((r) => r.startsWith("@@")))), count = (c) => body.filter((r) => r.startsWith(c)).length;
    d.append(el("summary", null, `${(rows[0].match(/ b\/(.*)$/) || [0, rows[0]])[1]}  +${count("+")} −${count("-")}`), pre);
    for (const r of body) pre.append(el("span", r[0] === "+" ? "plus" : r[0] === "-" ? "minus" : r.startsWith("@@") ? "at" : "", r + "\n"));
    d.open = c.files.length < 4;
    box.append(d);
  }
  if (c.truncated) box.append(el("p", "muted", "There is more than fits here."));
  const act = (name, label, cls, done) => btn(label, "wide " + cls, async () => {
    try { await api("POST", `/api/sessions/${id}/${name}`, {}); closeViewer(); toast(done); } catch (e) { toast(e.message); }
  });
  if (room.copy && c.files.length && !room.kept) box.append(act("keep", "Keep: put it in the project", "primary", "It is in your project now, not committed."));
  if (room.copy) box.append(act("drop", "Throw the copy away", "", "The copy is gone."));
  else if (c.files.length) box.append(btn("Undo its last message", "wide", () => { closeViewer(); api("POST", `/api/sessions/${id}/send`, { text: "/undo" }).catch((e) => toast(e.message)); }));
  page("Changes", box);
}

// behind the name: the same page as everybody, with these three in place of a schedule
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
  pane.hidden = false;
  pane.replaceChildren(brain, where, copy, seen, ...(sid ? [btn("Changes", "wide", () => showChanges().catch((e) => toast(e.message)))] : []),
    el("p", "muted small", "It works on your own subscription, in the app you already have on this computer."));
  return true;
}
