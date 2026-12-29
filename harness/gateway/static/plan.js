// The 3D plan of a film, live: the set to walk around, people and furniture to push about, the film camera's own picture beside it.
// The set, the figures and the camera are the ones of the mock-ups (filmset.js), so what is seen here is what gets drawn. app.js loads this file
// when a plan is opened; api, btn, el, load, store and toast are its functions.
import { T, COLOURS, board, filmset } from "./filmset.js";

const SIZE = { "extreme wide shot": "Whole place", "wide shot": "Full body", "medium shot": "Waist up", "medium close-up": "Chest up", "close-up": "Face", "extreme close-up": "Very close" };
const ANGLE = { "eye level": "Eye level", "low angle": "From below", "high angle": "From above", overhead: "Straight down", "over the shoulder": "Over the shoulder", "from behind": "From behind", "side view": "From the side" };
const LENS = [[18, "Very wide"], [28, "Wide"], [40, "Natural"], [65, "Long"], [100, "Very long"]];
const MOVE = { static: "Stays still", "push in": "Goes closer", "pull back": "Goes back", "side tracking": "Goes beside", "backward tracking": "Goes ahead", "arc 180": "Goes around", "arc 360": "Goes far around",
  "vertical arc": "Rises over them", "crane up": "Goes up", "crane down": "Comes down", drone: "Flies high", fpv: "Flies low and fast", pov: "Somebody's eyes", selfie: "Held at arm's length", pendulum: "Swings left and right", handheld: "Held in the hand" };
const POSE = { stand: "Stands", sit: "Sits", floor: "Sits on the floor", lean: "Leans forward", walk: "Walks", run: "Runs", reach: "Reaches out", startle: "Throws the arms up", lie: "Lies down", fall: "Lies face down" };
const STAY = ["static", "handheld", "selfie", "pov", "pendulum"];        // moves that stay about where they start
const rad = Math.PI / 180, V = (x, y, z) => new T.Vector3(x, y, z);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v)), round = (v, n = 3) => +v.toFixed(n), list = (v) => v.toArray().map((x) => round(x, 4));
const copy = (o) => JSON.parse(JSON.stringify(o)), wrap = (d) => ((d + 540) % 360 + 360) % 360 - 180;
const name = (t) => { const s = String(t || "block"); return s.charAt(0).toUpperCase() + s.slice(1); };
const span = (m) => { const a = { x: m.x, z: m.z, y: m.y || 0, face: m.face || 0, pose: m.pose }; return [a, { ...a, ...m.to }]; };       // somebody at the start and at the end of a shot
const apart = (a, b) => Math.hypot(a.x - b.x, a.z - b.z), walks = (m) => apart(...span(m)) > .15;

// `brief` in the shape `tall` or wide. `job`: the film in the queue it belongs to, if it is there. `done(brief)` gets the saved plan.
export function openPlan({ brief, tall, job, done }) {
  const opened = JSON.stringify(brief), draft = "plan3d:" + (job || "room"), AR = tall ? 1088 / 1920 : 1920 / 1088;
  let plan = copy(brief), base = opened, past = [], shot = 0, k = 0, sel = null, big = "set", tab = "size", playing = 0;       // k: the moment, 0 to 1. sel: {who} or {i}, a block
  let film = null, extras = null, dirty = true, stale = true, refit = false, alive = true, rev = 0, timer = 0, quiet = 0, known = null, told = "", shown = false, g = null;      // g: the gesture under way
  const S = () => plan.shots[shot], person = () => (sel && sel.who ? S().marks.find((m) => m.who === sel.who) : null);
  const figure = (m) => film.folk[S().marks.indexOf(m)], hue = (who) => COLOURS[Math.max(0, plan.cast.findIndex((c) => c.id === who)) % 4][1];
  const eye = new T.PerspectiveCamera(38, 1, .05, 300), view = { yaw: 40, up: 32, far: 9, at: V(0, .8, 0) }, ray = new T.Raycaster();
  const glass = new T.MeshBasicMaterial({ color: "#5d6670", transparent: true, opacity: .14, depthWrite: false });

  // ── the page ──────────────────────────────────────────────────────────────
  const sheet = el("div", "sheet plan"), bar = el("div", "sheet-bar"), stage = el("div", "stage"), dock = el("div", "dock");
  const stem = el("span", "stem"), segs = el("div", "segs"), chips = el("div", "chips picks"), time = el("div", "time"), nav = el("div", "nav");
  const slider = el("input"), clock = el("span", "clock"), pipName = el("span"), hint = el("p", "hint"), count = el("b", "count"), grips = new Map();
  const labelled = (b, text) => { b.setAttribute("aria-label", text); b.title = text; return b; };
  const save = btn("Save", "save primary", keep), undo = btn("↶ Undo", "undo", back);
  const play = btn("▶", "icon", () => { playing = playing ? 0 : performance.now() - (k > .99 ? 0 : k) * S().seconds * 1000; dirty = true; });
  const prev = labelled(btn("‹", "icon", () => step(-1)), "Shot before"), next = labelled(btn("›", "icon", () => step(1)), "Next shot");
  const fitBtn = labelled(btn("⛶", "fit", () => { fit(); dirty = true; }), "Show the whole set");
  const pip = btn("", "pip", () => {
    big = big === "set" ? "film" : "set"; dirty = true;
    say(big === "set" ? "Drag a person or a thing. Drag the floor to look around." : "Drag the picture to frame it. Pinch to go closer or further away.");
  });
  sheet.setAttribute("role", "dialog"); sheet.setAttribute("aria-label", "The film plan in 3D"); hint.setAttribute("aria-live", "polite"); slider.setAttribute("aria-label", "Moment of the shot");
  Object.assign(slider, { type: "range", min: 0, max: 1, step: .005, value: 0 });
  slider.oninput = () => { playing = 0; shown = false; k = +slider.value; if (person()) panel(); dirty = true; };
  bar.append(btn("‹ Back", "link", leave), el("h2", null, plan.title || "The plan"), save);
  pip.appendChild(pipName); time.append(play, slider, clock); nav.append(undo, prev, count, next); dock.append(segs, chips, time, nav); sheet.append(bar, stage, dock);
  let R;
  try { R = board({}); } catch (e) { throw new Error("This device can't show the plan in 3D."); }
  document.body.appendChild(sheet);
  stage.append(R.domElement, stem, pip, fitBtn, hint);
  R.setPixelRatio(Math.min(2, devicePixelRatio)); R.shadowMap.autoUpdate = false; R.setScissorTest(true);
  R.domElement.addEventListener("webglcontextrestored", () => { stale = true; });
  const wide = () => stage.clientWidth, high = () => stage.clientHeight, resize = () => { R.setSize(wide(), high()); dirty = true; }, sized = new ResizeObserver(resize), set = filmset(R, 90, 90, AR);
  function say(text) {                                                           // a warning stays until it is dealt with, the rest makes room again
    hint.textContent = told = text; hint.hidden = !text; dirty = true;
    clearTimeout(quiet); if (!text.startsWith("Look out")) quiet = setTimeout(() => { hint.hidden = dirty = true; }, 7000);
  }

  // ── the plan ──────────────────────────────────────────────────────────────
  // Every change goes through here: one touch is one step back.
  function change(fn) { say(""); const was = JSON.stringify(plan); fn(); commit(was); }
  function commit(was) { if (was !== JSON.stringify(plan)) { past.push({ plan: was, shot }); changed(); } }
  function back() { const p = past.pop(); if (p) { plan = JSON.parse(p.plan); shot = p.shot; if (sel && sel.who && !person()) sel = null; say(""); changed(); } }
  function changed() {
    rev++; stale = true; buttons(); panel();
    store(draft, save.disabled ? "" : JSON.stringify({ opened, plan }));         // the app reloads itself when the PC has a newer one: nothing is lost
    clearTimeout(timer); timer = setTimeout(check, 400);
  }
  function buttons() { undo.disabled = !past.length; save.disabled = JSON.stringify(plan) === base; }
  // The crew reads the plan after every change, not only at the end: a problem is seen while the hand that made it is still there.
  async function check() {
    const mine = rev;
    try {
      const r = await api("POST", "/api/studio/plan", { job, brief: plan });
      if (!alive || mine !== rev) return;
      if (g) { timer = setTimeout(check, 400); return; }
      const plain = (t) => t.split(/[.:] /)[0].replace(/\.$/, "").replace("no mark says where to", "nobody does in the plan").replace("no mark does", "nobody does in the plan");
      const notes = r.notes.map(plain), fresh = notes.filter((t) => known && !known.includes(t));
      const same = JSON.stringify(r.brief) === JSON.stringify(plan);
      if (!same) { plan = r.brief; stale = true; panel(); }
      if (!known && !past.length) base = JSON.stringify(plan);
      known = known || notes; buttons();
      // what the hand just did is told first, the advice after it
      if (fresh.length) timer = setTimeout(() => { if (alive) say(`Look out: ${plan.cast.reduce((t, c) => t.replace(new RegExp(`\\b${c.id}\\b`, "g"), name(c.id)), fresh[0])}.`); }, told && !told.startsWith("Drag") && !told.startsWith("Look out") ? 3000 : 0);
      else if (told.startsWith("Look out")) say("");
    } catch (e) { if (alive && mine === rev) say("Look out: " + e.message); }
  }
  function write(m, a, b) {                                                      // "to" holds only what is different at the end
    const to = {};
    if (apart(a, b) > .15) Object.assign(to, { x: b.x, z: b.z });
    if (Math.abs(a.y - b.y) > .01) to.y = b.y;
    if (Math.abs(wrap(a.face - b.face)) > 1) to.face = b.face;
    if (a.pose !== b.pose) to.pose = b.pose;
    delete m.to; Object.assign(m, a, Object.keys(to).length ? { to } : {});
  }
  // The seat, bed or step under a place: nobody has to set a height.
  function over(p, x, z, more) { const a = (p.turn || 0) * rad, dx = x - p.x, dz = z - p.z; return Math.abs(dx * Math.cos(a) - dz * Math.sin(a)) < p.w / 2 + more && Math.abs(dx * Math.sin(a) + dz * Math.cos(a)) < p.d / 2 + more; }
  function ground(x, z, pose) {
    const tops = plan.set.filter((p) => over(p, x, z, .05)).map((p) => (p.y || 0) + p.h).filter((t) => (pose === "sit" ? t > .3 && t < 1 : t < (pose === "lie" ? 1 : .35)));
    return tops.length ? round(Math.max(0, Math.max(...tops) - (pose === "sit" ? .45 : 0))) : 0;
  }
  // Where a shot ends the next one starts, so whoever is moved is moved on both sides of the cut, and through every shot they spend in that place: a plan
  // where people jump can't be made by hand. side 0 is the start of this shot, 1 its end. Gives back the other shots it touched.
  function put(who, side, v) {
    const at = plan.shots.map((s, i) => ({ i, m: s.marks.find((m) => m.who === who) })).filter((x) => x.m), spans = at.map((x) => span(x.m)), me = at.findIndex((x) => x.i === shot), touched = new Set();
    const like = (a, b, cut) => ("x" in v ? apart(a, b) < (cut ? .6 : .15) : "face" in v ? Math.abs(wrap(a.face - b.face)) < (cut ? 60 : 1) : a.pose === b.pose);
    const give = (n, s) => { const p = spans[n][s]; Object.assign(p, v); if (!("face" in v)) p.y = ground(p.x, p.z, p.pose); touched.add(at[n].i + 1); };
    const old = { ...spans[me][side] }, rest = like(...spans[me]);
    give(me, side); if (!side && rest) give(me, 1);
    for (let n = me + 1, on = side || rest; on && n < at.length && like(spans[n][0], old, true); n++) { on = like(...spans[n]); give(n, 0); if (on) give(n, 1); }
    for (let n = me - 1, on = !side; on && n >= 0 && like(spans[n][1], old, true); n--) { on = like(...spans[n]); give(n, 1); if (on) give(n, 0); }
    at.forEach((x, n) => write(x.m, ...spans[n])); touched.delete(shot + 1);
    return [...touched];
  }
  function also(shots) {
    const n = [...new Set(shots)].sort((a, b) => a - b);
    if (n.length) say(`Changed in shot${n.length > 1 ? "s" : ""} ${n.join(", ").replace(/, (\d+)$/, " and $1")} too, so nobody jumps at the cut.`);
  }
  // Size and angle ask the film's own camera to find its place, so a camera placed by hand makes way for it.
  function choose(what, value) {
    change(() => {
      const s = S(); s.own = true; s[what] = value;
      if (what === "size" || what === "angle") delete s.camera;
      if (what === "move" && s.camera) delete s.camera.to;
      if (!s.size.includes("close-up")) s.hands = false;
    });
    refit = true;                                                                // wherever the camera went, it stays in view
  }
  // The film camera as places a hand can take: where it starts and, when it travels, where it ends.
  function byHand() {
    const p = copy(plan), s = p.shots[shot], place = ([P, A]) => ({ at: list(P), aim: list(A) });
    s.own = true; s.lens = Math.round(film.c.getFocalLength());
    if (!s.camera) s.camera = place(film.move(0));
    if (!s.camera.to && !STAY.includes(s.move)) s.camera.to = place(film.move(1));
    return p;
  }

  // ── drawing ───────────────────────────────────────────────────────────────
  // The film's picture keeps its shape; the view that is not worked on is the small one.
  const small = () => (tall ? { w: 104, h: Math.round(104 / AR) } : { w: 168, h: Math.round(168 / AR) });
  function boxes() {
    const w = wide(), h = high(), p = { ...small(), y: 10 }; p.x = w - p.w - 10;
    if (big === "set") return { set: { x: 0, y: 0, w, h }, film: p };
    if (tall) { const fw = Math.min(w - p.w - 30, (h - 20) * AR); return { film: { x: 10, y: 10, w: fw, h: fw / AR }, set: { ...p, h: p.w } }; }
    const f = { x: 0, y: Math.max(0, (h - w / AR - 116) / 2), w, h: w / AR };
    return { film: f, set: { x: w - 160, y: f.y + f.h + 12, w: 150, h: 104 } };
  }
  function build() {
    const old = film, lay = (geo, colour, x, y, z) => { const m = new T.Mesh(geo, new T.MeshBasicMaterial({ color: colour })); m.rotation.x = -Math.PI / 2; m.position.set(x, y, z); extras.add(m); return m; };
    film = set(plan, shot, !!g); extras = new T.Group(); film.S.add(extras);
    const grid = new T.GridHelper(24, 24, "#6d6a64", "#6d6a64"), way = film.path(), trail = film.trail(way);      // squares of a metre: how far is far
    Object.assign(grid.material, { transparent: true, opacity: .25 }); grid.position.y = .005;
    film.rig = film.machine(); film.rig.traverse((o) => { o.castShadow = false; }); film.ends = [way[0], way[40]];
    extras.add(grid, film.rig, ...(trail ? [trail] : []));
    for (const m of S().marks) if (walks(m)) {
      const [a, b] = span(m), line = lay(new T.PlaneGeometry(.07, apart(a, b)), hue(m.who), (a.x + b.x) / 2, .012, (a.z + b.z) / 2);
      line.rotation.set(-Math.PI / 2, Math.atan2(b.x - a.x, b.z - a.z), 0, "YXZ");
      for (const p of [a, b]) lay(new T.CircleGeometry(.13, 24), hue(m.who), p.x, .014, p.z);
    }
    if (person()) film.ring = lay(new T.RingGeometry(.36, .43, 40), "#ffffff", 0, 0, 0);
    if (sel && !sel.who) {
      const b = film.blocks[sel.i], edge = new T.LineSegments(new T.EdgesGeometry(b.geometry), new T.LineBasicMaterial({ color: "#ffffff" }));
      edge.position.copy(b.position); edge.rotation.copy(b.rotation); edge.scale.setScalar(1.015); extras.add(edge);
    }
    if (old) old.dispose();
  }
  function lookFrom() {
    const flat = Math.cos(view.up * rad) * view.far;
    eye.position.set(view.at.x + Math.sin(view.yaw * rad) * flat, view.at.y + Math.sin(view.up * rad) * view.far, view.at.z + Math.cos(view.yaw * rad) * flat);
    eye.lookAt(view.at); eye.updateMatrixWorld(true);
  }
  function fit() {                                                               // everybody and the camera's whole way in view, from beside the camera
    const w = wide(), h = high(), p = small(), pts = film.ends.slice(), from = film.ends[0].clone().sub(film.mid), tan = Math.tan(eye.fov * rad / 2);
    for (const m of S().marks) for (const p of span(m)) pts.push(V(p.x, 0, p.z), V(p.x, 1.8, p.z));
    if (pts.length === 2) pts.push(V(0, 0, 0));
    new T.Box3().setFromPoints(pts).getCenter(view.at); Object.assign(view, { yaw: Math.atan2(from.x, from.z) / rad + 48, up: 34, far: 1 }); lookFrom();
    const [x, y, z] = [0, 1, 2].map((i) => V().setFromMatrixColumn(eye.matrixWorld, i));
    // the film picture and the line of words cover a part: what is left beside or below the picture is what counts
    const room = [{ x: 0, y: 20, w: w - p.w - 10, h: h - 90 }, { x: 0, y: p.h + 42, w, h: h - p.h - 112 }].map((r) => {
      const far = Math.max(...pts.map((q) => { const v = q.clone().sub(view.at); return Math.max((Math.abs(v.dot(x)) + .4) / (tan * r.w / h), (Math.abs(v.dot(y)) + .4) / (tan * r.h / h)) + v.dot(z); }));
      return { ...r, far };
    }).sort((a, b) => a.far - b.far)[0];
    view.far = clamp(room.far, 6, 40); lookFrom(); slide(view.at, room.x + room.w / 2 - w / 2, room.y + room.h / 2 - h / 2, eye, view.far, h);
  }
  function screen(v) { const p = v.clone().project(eye); return { x: (p.x + 1) / 2 * wide(), y: (1 - p.y) / 2 * high(), ahead: p.z < 1 }; }
  function paint() {
    if (stale) { build(); stale = false; }
    if (refit && big === "set") { refit = false; lookFrom(); if ([...film.ends, ...S().marks.flatMap(span).map((q) => V(q.x, q.y, q.z))].some((p) => { const s = screen(p); return !s.ahead || s.x < 20 || s.y < 20 || s.x > wide() - 20 || s.y > high() - 20; })) { fit(); lookFrom(); } }
    const at = boxes(), H = high();
    const draw = (cam, b) => { const r = [b.x, H - b.y - b.h, b.w, b.h]; R.setViewport(...r); R.setScissor(...r); R.shadowMap.needsUpdate = true; R.render(film.S, cam); };
    const filmed = () => { extras.visible = false; if (film.far) film.far.visible = true; draw(film.c, at.film); };
    film.aim(k);
    if (big === "set") { outside(() => draw(eye, at.set), at.set); filmed(); } else { R.setScissor(0, 0, wide(), H); R.setClearColor("#0c0c0e"); R.clear(); filmed(); outside(() => draw(eye, at.set), at.set); }
    const p = big === "set" ? at.film : at.set;
    Object.assign(pip.style, { left: p.x + "px", top: p.y + "px", width: p.w + "px", height: p.h + "px" }); fitBtn.hidden = big !== "set";
    pipName.textContent = big === "set" ? "Film picture" : "The set"; labelled(pip, big === "set" ? "Make the film picture big" : "Make the set big");
    slider.value = k; clock.textContent = `${(k * S().seconds).toFixed(1)} s`; play.textContent = playing ? "❚❚" : "▶"; labelled(play, playing ? "Pause" : "Play the shot");
    handles();
  }
  // From outside, what stands in the way is glass: the room can be looked into from every side, and what the film leaves out is still there to take hold of.
  function outside(draw, b) {
    eye.aspect = b.w / b.h; eye.updateProjectionMatrix(); lookFrom(); extras.visible = true; if (film.far) film.far.visible = false;
    film.rig.position.copy(film.c.position); film.rig.quaternion.copy(film.c.quaternion);
    if (film.ring) film.ring.position.copy(figure(person()).position).setY(figure(person()).position.y + .02);
    const off = new Set(film.blocks.filter((q) => !q.visible)), tallOnes = film.blocks.filter((q) => q.userData.wall || q.position.y > 1.9);
    tallOnes.forEach((q) => { q.visible = true; });
    for (const p of [view.at, ...film.folk.map((f) => f.position.clone().setY(1.2))]) {
      const v = p.clone().sub(eye.position), d = v.length(); ray.set(eye.position, v.normalize()); ray.near = 0; ray.far = d * .97;
      for (const h of ray.intersectObjects(tallOnes, false)) { h.object.userData.hides = true; }
    }
    const was = film.blocks.map((q) => [q.material, !off.has(q)]);
    for (const q of film.blocks) { q.userData.glass = off.has(q) || !!q.userData.hides; q.visible = true; if (q.userData.glass) { q.material = glass; q.castShadow = false; } }
    draw();
    film.blocks.forEach((q, i) => { [q.material, q.visible] = was[i]; q.castShadow = true; q.userData.hides = false; });
  }
  // Handles are real buttons of 48 px over the picture, big enough for a thumb however far away the thing is (Fitts's law), and only those of what is chosen.
  function handles() {
    const want = [], m = person();
    const pin = (key, text, title, v, up = 0) => { const p = screen(v); if (p.ahead) want.push({ key, text, title, x: p.x, y: p.y - up }); };
    const knob = (c, face, far) => {
      const a = screen(c), b = screen(V(c.x + Math.sin(face * rad) * far, c.y, c.z + Math.cos(face * rad) * far)), n = Math.max(1, Math.hypot(b.x - a.x, b.y - a.y)), l = Math.max(n, 62);
      want.push({ key: "turn", text: "↻", title: "Turn", x: a.x + (b.x - a.x) / n * l, y: a.y + (b.y - a.y) / n * l, on: a });
    };
    if (big === "set") {
      for (const q of S().marks) { const f = figure(q); pin("name:" + q.who, name(q.who), "", f.position.clone().setY(f.position.y + f.userData.eye + .34)); }
      if (m) {
        const [a, b] = span(m);
        if (walks(m)) { pin("from", "start", "Where the walk starts", V(a.x, a.y, a.z)); pin("to", "end", "Where the walk ends", V(b.x, b.y, b.z)); }
        knob(figure(m).position, figure(m).rotation.y / rad, .8);
      } else if (sel) { const p = plan.set[sel.i]; if (!p.round) knob(V(p.x, p.y || 0, p.z), p.turn || 0, p.d / 2 + .5); } else {
        const moves = film.ends[0].distanceTo(film.ends[1]) > .05;
        pin("cam0", "🎥", moves ? "Where the camera starts" : "The camera", film.ends[0]); if (moves) pin("cam1", "🎥 end", "Where the camera ends", film.ends[1]);
        pin("lift", "↕", "Camera height", film.ends[moves && k > .5 ? 1 : 0], 54);
      }
    }
    const taken = [], film2 = small(), edge = wide() - film2.w - 38, low = high() - (hint.hidden ? 26 : hint.offsetHeight + 34);
    const inside = (w) => { const pad = w.text.length > 3 ? 38 : 26; w.x = clamp(w.x, pad, wide() - pad); w.y = clamp(w.y, 26, low); };
    for (const w of want) {
      if (w.title) {                                                             // always in reach: never outside the view, under the film picture or on top of each other
        inside(w);
        if (w.x > edge && w.y < film2.h + 60) { if (w.x - edge < film2.h + 60 - w.y) w.x = edge; else w.y = film2.h + 60; }
        if (w.key === "lift") { const c = taken[0]; if (c && c.y < 78) w.y = c.y + 52; }                      // no room above the camera: below it
        for (const o of taken) { const dx = w.x - o.x, dy = w.y - o.y, d = Math.hypot(dx, dy); if (d < 46) { w.x = o.x + (d > 1 ? dx / d : 1) * 46; w.y = o.y + (d > 1 ? dy / d : 0) * 46; } }
        inside(w); if (taken.some((o) => Math.hypot(w.x - o.x, w.y - o.y) < 40)) w.y += w.y > low - 52 ? -52 : 52;          // pushed back by the edge: past it, up or down
        taken.push(w);
      }
      let b = grips.get(w.key);
      if (!b) {
        b = w.title ? labelled(el("button", "grip"), w.title) : el("span", "who", w.text);
        if (w.title) { b.dataset.grip = w.key; b.appendChild(el("i", null, w.text)); } else b.style.borderColor = hue(w.key.slice(5));
        grips.set(w.key, b); stage.insertBefore(b, pip);
      }
      if (w.key === "from" || w.key === "to") b.firstChild.style.background = hue(sel.who);
      b.style.transform = `translate(${round(w.x, 1)}px, ${round(w.y, 1)}px) translate(-50%, -50%)`;
    }
    const knobbed = want.find((w) => w.on); stem.hidden = !knobbed;              // a line says whose handle it is
    if (knobbed) { const { on, x, y } = knobbed; stem.style.width = Math.hypot(x - on.x, y - on.y) + "px"; stem.style.transform = `translate(${on.x}px, ${on.y}px) rotate(${Math.atan2(y - on.y, x - on.x)}rad)`; }
    for (const [key, b] of grips) if (!want.some((w) => w.key === key) && !b.classList.contains("held")) { b.remove(); grips.delete(key); }
  }

  // ── what can be chosen ────────────────────────────────────────────────────
  function panel() {
    const s = S(), m = person(), last = plan.shots.length - 1;
    segs.textContent = ""; chips.textContent = ""; count.textContent = `Shot ${shot + 1} of ${last + 1}`; prev.disabled = !shot; next.disabled = shot === last;
    const two = (b, label, value) => { b.append(el("small", null, label), el("span", null, value)); segs.appendChild(b); return b; };
    const seg = (key, label, value, on) => two(btn("", "seg" + (tab === key ? " on" : ""), () => { tab = key; shown = false; if (on) on(); panel(); dirty = true; }), label, value).setAttribute("aria-pressed", String(tab === key));
    const chip = (text, on, fn) => {
      const c = btn(text, "chip" + (on ? " on" : ""), fn); c.setAttribute("aria-pressed", String(!!on)); chips.appendChild(c);
    };
    const all = (text) => labelled(two(btn("", "seg", () => pick(null)), "‹ Back to shot", text), `${text}. Back to the shot`);
    if (m) {
      const [a, b] = span(m), far = apart(a, b), side = k > .5 ? 1 : 0; if (tab !== "walk") tab = side ? "to" : "from";
      all(name(m.who)); seg("from", "At the start", POSE[a.pose], () => { k = 0; }); seg("to", "At the end", POSE[b.pose], () => { k = 1; }); seg("walk", "Walk", far > .15 ? far.toFixed(1) + " m" : "None");
      if (tab === "walk") {
        chip("Stays in place", far <= .15, () => change(() => { k = 0; also(put(m.who, 1, { x: a.x, z: a.z })); }));
        chip("Walks somewhere", far > .15, () => {
          if (far > .15) return;
          const ways = [0, 45, -45, 90, -90, 135, -135, 180].map((d) => ({ x: round(a.x + Math.sin((a.face + d) * rad) * 1.2), z: round(a.z + Math.cos((a.face + d) * rad) * 1.2) }));
          const free = ways.find((w) => !plan.set.some((p) => (p.y || 0) < 1.6 && (p.y || 0) + p.h > .35 && over(p, w.x, w.z, .25))) || ways[0];           // ahead, unless something stands there
          change(() => { k = 1; if (["sit", "floor", "lie"].includes(b.pose)) put(m.who, 1, { pose: "stand" }); put(m.who, 1, free); }); refit = true; say("Drag “end” to where the walk goes.");
        });
      } else for (const p of Object.keys(POSE)) chip(POSE[p], [a, b][side].pose === p, () => change(() => also(put(m.who, side, { pose: p }))));
    } else if (sel) { all(name(plan.set[sel.i].thing)); segs.appendChild(el("p", "muted small", "Drag it over the floor. It stands there in every shot."));
      for (const [text, d] of plan.set[sel.i].round ? [] : [["↺ Turn left", -15], ["↻ Turn right", 15]]) chip(text, false, () => change(() => { const b = plan.set[sel.i]; b.turn = wrap((b.turn || 0) + d); }));
    } else {
      if (!["size", "angle", "lens", "move"].includes(tab)) tab = "size";
      const mm = film.said.camera.lens, off = (x) => Math.abs(Math.log(x[0] / mm)), near = LENS.reduce((a, b) => (off(b) < off(a) ? b : a)), hand = !!s.camera, path = hand && !!s.camera.to;
      seg("size", "How close", hand ? "By hand" : SIZE[s.size]); seg("angle", "From where", hand ? "By hand" : ANGLE[s.angle]); seg("lens", "Lens", near[1]); seg("move", "Camera", path ? "Your own way" : MOVE[s.move]);
      if (tab === "size") for (const x of Object.keys(SIZE)) chip(SIZE[x], !hand && s.size === x, () => choose("size", x));
      if (tab === "angle") for (const x of Object.keys(ANGLE)) if (x !== "over the shoulder" || s.marks.length > 1) chip(ANGLE[x], !hand && s.angle === x, () => choose("angle", x));
      if (tab === "lens") for (const x of LENS) chip(x[1], x === near, () => choose("lens", x[0]));
      if (tab === "move") for (const x of Object.keys(MOVE)) chip(MOVE[x], !path && s.move === x, () => choose("move", x));
    }
    show();
  }
  function show() { const c = chips.querySelector(".on"); chips.scrollLeft = c ? c.offsetLeft - (chips.clientWidth - c.offsetWidth) / 2 : 0; }
  function pick(x) { if (shown) k = 0; shown = false; sel = x; stale = true; panel(); }
  function step(d) {
    shot = clamp(shot + d, 0, plan.shots.length - 1); k = playing = 0; if (sel && sel.who && !person()) sel = null;
    stale = refit = true; build(); panel(); say(S().action || "");
  }

  // ── fingers ───────────────────────────────────────────────────────────────
  // No tools to switch: what a finger does depends on what is under it. A person or a thing moves, the floor turns the view, two fingers zoom and shift.
  const fingers = new Map();
  const spot = (e) => { const r = stage.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const same = (a, b) => !!a && !!b && a.who === b.who && a.i === b.i;
  function cast(p, cam = eye, b = { x: 0, y: 0, w: wide(), h: high() }) { ray.near = 0; ray.far = 200; ray.setFromCamera(new T.Vector2((p.x - b.x) / b.w * 2 - 1, 1 - (p.y - b.y) / b.h * 2), cam); return ray; }
  function level(p, y) { const r = cast(p).ray, t = (y - r.origin.y) / r.direction.y; return t > 0 && t < 60 ? r.at(t, V()) : null; }       // the point under the finger, at that height
  function under(p) {                                                            // {who} or {i}, and how high it was touched
    const inFilm = big === "film", b = boxes().film;
    if (inFilm && (p.x > b.x + b.w || p.y < b.y || p.y > b.y + b.h)) return null;
    const r = inFilm ? cast(p, film.c, b) : cast(p), man = r.intersectObjects(film.folk, true)[0];
    const hit = r.intersectObjects(film.blocks.filter((x, i) => (inFilm ? x.visible : !x.userData.glass || (sel && sel.i === i))), false)[0];
    if (man && (!hit || man.distance < hit.distance)) { let o = man.object; while (!film.folk.includes(o)) o = o.parent; return { who: S().marks[film.folk.indexOf(o)].who, y: man.point.y }; }
    if (!inFilm && (!hit || hit.object.userData.wall)) {                         // a thumb is wider than a person far away: close is good enough
      const miss = (f) => { const a = screen(f.position), z = screen(f.position.clone().setY(f.position.y + 1.6)), vx = z.x - a.x, vy = z.y - a.y, t = clamp(((p.x - a.x) * vx + (p.y - a.y) * vy) / (vx * vx + vy * vy || 1), 0, 1); return [Math.hypot(p.x - a.x - vx * t, p.y - a.y - vy * t), f.position.y + 1.6 * t]; };
      const near = film.folk.map((f, i) => [...miss(f), i]).sort((x, y) => x[0] - y[0])[0];
      if (near && near[0] < 24) return { who: S().marks[near[2]].who, y: near[1] };
    }
    if (!hit) return null;
    return { i: film.blocks.indexOf(hit.object), y: hit.point.y, wall: hit.object.userData.wall };
  }
  function down(e) {
    if (e.target.closest(".pip, .fit") || (e.pointerType === "mouse" && e.button)) return;
    e.preventDefault(); stage.setPointerCapture(e.pointerId); const p = spot(e); fingers.set(e.pointerId, p);
    if (fingers.size > 1) {
      if (fingers.size > 2 || (g && g.holds)) return;                            // a second finger never lets go of what the first one holds
      if (g && g.moved) finish();
      g = { kind: big === "set" ? "zoom" : "dolly", was: JSON.stringify(plan), moved: true }; if (big === "film") frame();
      return;
    }
    playing = 0; if (!told.startsWith("Look out") && !(told.startsWith("Drag") && !past.length)) say("");
    g = { from: p, was: JSON.stringify(plan) };
    const grip = e.target.closest("[data-grip]");
    if (grip) { grip.classList.add("held"); Object.assign(g, { kind: grip.dataset.grip, holds: true, el: grip }); take(); return; }
    g.hit = under(p); g.kind = big === "film" ? "frame" : g.hit && (!g.hit.wall || same(g.hit, sel)) ? "thing" : "orbit";      // a wall is what one drags past: it moves only once it is chosen
  }
  function frame() { k = k > .5 && (S().camera ? S().camera.to || !STAY.includes(S().move) : !STAY.includes(S().move)) ? 1 : 0; g.base = byHand(); }
  function take() {                                                              // a handle shows the moment it is about, so the film picture answers at once
    if (g.kind === "from" || g.kind === "cam0") k = 0;
    if (g.kind === "to" || g.kind === "cam1") k = shown = 1;                     // nobody asked for the end by name: the next thing chosen is at the start again
    if (g.kind === "from" || g.kind === "to") { g.side = k; g.at = span(person())[k]; g.y = g.at.y; }
    if (["cam0", "cam1", "lift"].includes(g.kind)) { g.base = byHand(); const c = g.base.shots[shot].camera; g.side = k > .5 && !!c.to; g.y = (g.side ? c.to : c).at[1]; }
    if (person()) panel();
    dirty = true;
  }
  function move(e) {
    if (!fingers.has(e.pointerId) || !g) return;
    const old = fingers.get(e.pointerId), p = spot(e), dx = p.x - old.x, dy = p.y - old.y, other = [...fingers].find(([id]) => id !== e.pointerId); fingers.set(e.pointerId, p);
    if (g.kind === "zoom" || g.kind === "dolly") { if (other) pinch(old, p, other[1]); return; }
    if (!g.moved && Math.hypot(p.x - g.from.x, p.y - g.from.y) < (g.el ? 2 : 8)) return;                // a tap that trembles is still a tap
    if (!g.moved) { g.moved = true; if (g.kind === "thing") { g.holds = true; hold(); } if (g.kind === "frame") frame(); }
    if (g.kind === "orbit") { view.yaw -= dx * .45; view.up = clamp(view.up + dy * .35, 10, 88); dirty = true; return; }
    // the picture is its own handle: it goes where the finger goes, and the camera does what that takes
    if (g.kind === "frame") { aimed((at, aim, far) => { const was = aim.clone(); slide(aim, dx, dy, film.c, far, boxes().film.h); if ((aim.x - at.x) * (was.x - at.x) + (aim.z - at.z) * (was.z - at.z) <= 0) aim.copy(was); }); return; }
    if (g.kind === "lift") {
      const c = lens(), d = eye.position.distanceTo(V(...c.at)); c.at[1] = round(clamp(c.at[1] + (g.from.y - p.y) * 2 * d * Math.tan(eye.fov * rad / 2) / high() / Math.max(.3, Math.cos(view.up * rad)), .15, 15)); stale = true; return;
    }
    if (g.kind === "turn") { turn(p); return; }
    const from = level(g.from, g.y), to = level(p, g.y); if (!from || !to) return;
    const goes = (a, most = 20) => ({ x: round(clamp(a.x + to.x - from.x, -most, most)), z: round(clamp(a.z + to.z - from.z, -most, most)) });
    if (g.kind === "cam0" || g.kind === "cam1") { const c = lens(), q = goes({ x: c.at[0], z: c.at[2] }, 40); c.at[0] = q.x; c.at[2] = q.z; } else {
      plan = JSON.parse(g.was); const m = person();
      if (g.kind === "from" || g.kind === "to") g.also = put(m.who, g.side, goes(g.at));
      else if (m && walks(m) && k > .02 && k < .98) { const [a, b] = span(m); g.also = [...put(m.who, 0, goes(a)), ...put(m.who, 1, goes(b))]; }                // half-way: the whole walk
      else if (m) { const side = k >= .98 ? 1 : 0; g.also = put(m.who, side, goes(span(m)[side])); } else for (const i of g.load) Object.assign(plan.set[i], goes(plan.set[i]));
    }
    stale = true;
  }
  function lens() { plan = copy(g.base); const c = S().camera; return g.side ? c.to : c; }              // the camera this gesture holds, as it was when it began
  function pinch(old, p, q) {
    const f = clamp(Math.hypot(old.x - q.x, old.y - q.y) / Math.max(20, Math.hypot(p.x - q.x, p.y - q.y)), .8, 1.25), dx = (p.x - old.x) / 2, dy = (p.y - old.y) / 2;
    if (g.kind === "zoom") { view.far = clamp(view.far * f, 1.5, 45); slide(view.at, dx, dy, eye, view.far, high()); view.at.y = clamp(view.at.y, -1, 5); dirty = true; return; }
    aimed((at, aim, far) => { at.sub(aim).setLength(Math.max(.3, far * f)).add(aim); for (const x of [at, aim]) slide(x, dx, dy, film.c, far, boxes().film.h); });
  }
  function slide(v, dx, dy, cam, far, h) {
    const u = 2 * far * Math.tan(cam.getEffectiveFOV() * rad / 2) / h;
    v.addScaledVector(V().setFromMatrixColumn(cam.matrixWorld, 0), -dx * u).addScaledVector(V().setFromMatrixColumn(cam.matrixWorld, 1), dy * u);
  }
  function aimed(fn) {
    const all = g.base.shots[shot].camera, c = k > .5 && all.to ? all.to : all, at = V(...c.at), aim = V(...c.aim);
    fn(at, aim, at.distanceTo(aim)); at.y = clamp(at.y, .15, 20); c.at = list(at); c.aim = list(aim); plan = copy(g.base); stale = true;
  }
  function hold() {                                                              // what stands on a table goes along with it, as it would in the room
    if (!same(g.hit, sel)) { sel = g.hit.who ? { who: g.hit.who } : { i: g.hit.i }; panel(); }
    g.y = g.hit.y; if (sel.who) return;
    const q = plan.set[sel.i], on = (p) => !g.hit.wall && Math.abs((p.y || 0) - (q.y || 0) - q.h) < .06 && Math.abs(p.x - q.x) < q.w / 2 && Math.abs(p.z - q.z) < q.d / 2;
    g.load = plan.set.map((p, i) => i).filter((i) => i === sel.i || on(plan.set[i]));
  }
  function turn(p) {
    plan = JSON.parse(g.was); const m = person(), b = plan.set[sel.i], at = m ? figure(m).position : V(b.x, b.y || 0, b.z), q = level(p, at.y);
    if (!q) return;
    const face = Math.atan2(q.x - at.x, q.z - at.z) / rad;
    if (m) { if (walks(m)) k = k > .5 ? 1 : 0; g.also = put(m.who, k > .5 ? 1 : 0, { face: Math.round(face) }); } else b.turn = Math.round(face / 5) * 5;
    stale = true;
  }
  function finish() {
    const was = g, touched = was.was !== JSON.stringify(plan); g = null;
    if (was.el) was.el.classList.remove("held");
    if (!was.moved) { if (!was.el && (was.hit || sel)) pick(was.hit ? (was.hit.who ? { who: was.hit.who } : { i: was.hit.i }) : null); return; }
    if (touched && ["cam0", "cam1", "lift", "frame", "dolly"].includes(was.kind)) {                    // the models that only read words are told what this camera comes nearest to
      build(); Object.assign(S(), film.called(...film.move(0))); if (!S().size.includes("close-up")) S().hands = false;
      say("The camera stays where you put it. “How close” lets it find its own place again.");
    } else if (was.also && was.also.length) also(was.also); else if (told.startsWith("Drag")) say("");
    commit(was.was); dirty = true;
  }
  function up(e) { if (fingers.delete(e.pointerId) && g && (!fingers.size || g.kind === "zoom" || g.kind === "dolly")) finish(); }
  for (const [kind, fn] of [["pointerdown", down], ["pointermove", move], ["pointerup", up], ["pointercancel", up]]) stage.addEventListener(kind, fn);
  stage.addEventListener("wheel", (e) => { e.preventDefault(); view.far = clamp(view.far * (e.deltaY > 0 ? 1.1 : .9), 1.5, 45); dirty = true; }, { passive: false });

  // ── leaving ───────────────────────────────────────────────────────────────
  function close() { alive = false; clearTimeout(timer); clearTimeout(quiet); sized.disconnect(); if (film) film.dispose(); glass.dispose(); R.dispose(); R.forceContextLoss(); sheet.remove(); }
  async function keep() {
    save.disabled = true;
    try { const r = await api("POST", "/api/studio/plan", { job, brief: plan, save: true }); store(draft, ""); close(); done(r.brief); } catch (e) { save.disabled = false; say("Look out: " + e.message); }
  }
  function leave() {
    if (save.disabled) { close(); return; }
    const ask = el("div", "leave"), gone = (fn) => () => { ask.remove(); return fn && fn(); };
    ask.append(el("b", null, "Save your changes?"), btn("Save", "primary wide", gone(keep)), btn("Throw them away", "danger wide", gone(() => { store(draft, ""); close(); })), btn("Keep changing", "wide", gone()));
    sheet.appendChild(ask);
  }

  // ── start ─────────────────────────────────────────────────────────────────
  resize(); sized.observe(stage); build(); stale = false; fit(); buttons(); panel(); say("Drag a person or a thing. Drag the floor to look around, pinch to zoom.");
  try {
    const d = JSON.parse(load(draft) || "null");
    if (d && d.opened === opened) { past.push({ plan: opened, shot: 0 }); plan = d.plan; changed(); say("Your unsaved changes are back."); }
  } catch (e) { /* a draft that can't be read is no draft */ }
  check();
  (function loop(now) {
    if (!alive) return;
    requestAnimationFrame(loop);
    if (playing) {
      k = clamp((now - playing) / 1000 / S().seconds, 0, 1); dirty = true;
      if (k === 1) { playing = 0; setTimeout(() => { if (alive && !playing && !g && k === 1) { k = 0; dirty = true; if (person()) panel(); } }, 700); }                // back to the start, where a change counts for the whole shot
    }
    if (dirty || stale) { dirty = false; paint(); }
  })(performance.now());
  return { get plan() { return plan; }, get film() { return film; }, get k() { return k; }, view, screen, close };                // for the tests
}
