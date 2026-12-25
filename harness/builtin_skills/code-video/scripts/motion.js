/* motion.js: films drawn from t. Part of VaultOne (MIT). No dependencies, no clock, no random: the same t is the same picture.
   film(seconds, {...})            size, colours, grain
   cut(at, "#next", {...})         hard cut, {match:["#a","#b"]}, {from:"#a"} or {push:"up"}
   move(what, at, {...})           {x y scale sx sy turn rx ry z skew show blur draw count wght wdth --any}: a number to go to, or [from, to]
   words(what, at, {...})          type arrives by word, letter or line and leaves again
   look(at, where, {...})          the camera of the .world around `where`
   each((t, frame) => ...)         anything else, drawn by you (frame: t without the blur, for numbers);  sound(name, at, volume);  beat(bpm, start)(n)
   inside each: P(t, a, b) 0 to 1, ease(p, "settle"), through(t, [[time, value], ...]), mix(a, b, k), box(element), now(what, "y", t) */
(() => {
const D = document, W = window, HERE = D.currentScript.src.replace(/[^/]*$/, "");
const cl = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), mix = (a, b, k) => a + (b - a) * k, P = (t, a, b) => cl((t - a) / (b - a));
const wrong = m => console.error(m);

/* ---- time: curves and springs -------------------------------------------------------------------------------------- */
const bezier = (x1, y1, x2, y2) => p => {
  if (p <= 0 || p >= 1) return cl(p);
  let lo = 0, hi = 1, s = p;
  const at = (a, b, s) => 3 * a * s * (1 - s) ** 2 + 3 * b * s * s * (1 - s) + s ** 3;
  for (let i = 0; i < 24; i++) { at(x1, x2, s) < p ? lo = s : hi = s; s = (lo + hi) / 2; }
  return at(y1, y2, s);
};
const spring = z => p => {                         // a real damped spring, at rest when p = 1; z: 1 no overshoot, .8 taut, .5 playful
  if (p <= 0 || p >= 1) return cl(p);
  const k = 6.5, f = q => { if (z >= 1) return 1 - (1 + 9 * q) * Math.exp(-9 * q);
    const w = k * Math.sqrt(1 - z * z) / z; return 1 - Math.exp(-k * q) * (Math.cos(w * q) + k / w * Math.sin(w * q)); };
  return Math.max(0, f(p) + (1 - f(1)) * p ** 6);
};
const EASE = {
  settle: bezier(.16, 1, .3, 1),                   // arrivals: fast in, a long tail
  glide: bezier(.62, 0, .12, 1),                   // the camera, and anything heavy that starts and stops
  leave: bezier(.6, 0, .9, .35),                   // exits: gathers speed and is gone
  swing: bezier(.5, -.35, .2, 1.12),               // draws back first, then goes a little past
  snap: spring(.8), bounce: spring(.5), pass: p => p < .5 ? 8 * p ** 4 : 1 - 8 * (1 - p) ** 4, linear: p => cl(p),
};
const ease = e => typeof e === "function" ? e : typeof e === "number" ? spring(e) : Array.isArray(e) ? bezier(...e)
  : EASE[e] || (wrong(`no ease called "${e}"; there is ${Object.keys(EASE).join(", ")}`), EASE.settle);

const through = (t, stops) => {                     // one smooth path through [[time, value], ...] that never overshoots a stop
  const n = stops.length - 1; if (t <= stops[0][0]) return stops[0][1]; if (t >= stops[n][0]) return stops[n][1];
  const d = stops.slice(1).map((s, i) => (s[1] - stops[i][1]) / (s[0] - stops[i][0])), m = stops.map((_, i) => !i || i === n || d[i - 1] * d[i] <= 0 ? 0 : 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]));
  let i = 0; while (t > stops[i + 1][0]) i++;
  const h = stops[i + 1][0] - stops[i][0], u = (t - stops[i][0]) / h;
  return stops[i][1] * (1 + 2 * u) * (1 - u) ** 2 + m[i] * h * u * (1 - u) ** 2 + stops[i + 1][1] * u * u * (3 - 2 * u) + m[i + 1] * h * u * u * (u - 1);
};

/* ---- colour: a set from one, with the contrast checked ------------------------------------------------------------- */
const hex2rgb = h => { h = h.replace("#", ""); if (h.length === 3) h = [...h].map(c => c + c).join(""); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255); };
const lin = c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4, gam = c => c <= .0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - .055;
const lch = h => { const [r, g, b] = hex2rgb(h).map(lin), l = Math.cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b),
  m = Math.cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b), s = Math.cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b),
  A = 1.9779984951 * l - 2.428592205 * m + .4505937099 * s, B = .0259040371 * l + .7827717662 * m - .808675766 * s;
  return [.2104542553 * l + .793617785 * m - .0040720468 * s, Math.hypot(A, B), Math.atan2(B, A)]; };
const hex = (L, C, H) => { for (; ; C *= .94) { const A = C * Math.cos(H), B = C * Math.sin(H), l = (L + .3963377774 * A + .2158037573 * B) ** 3,
  m = (L - .1055613458 * A - .0638541728 * B) ** 3, s = (L - .0894841775 * A - 1.291485548 * B) ** 3,
  c = [4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s, -.0041960863 * l - .7034186147 * m + 1.707614701 * s];
  if (C < .002 || c.every(x => x > -.002 && x < 1.002)) return "#" + c.map(x => Math.round(gam(cl(x)) * 255).toString(16).padStart(2, "0")).join(""); } };
const lum = h => { const [r, g, b] = hex2rgb(h).map(lin); return .2126 * r + .7152 * g + .0722 * b; };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
const until = (c, bg, need) => { let [L, C, H] = lch(c); const up = lum(bg) < .18; while (contrast(c, bg) < need && L > .02 && L < .99) c = hex(L += up ? .01 : -.01, C, H); return c; };
const mixed = (a, b, k) => { const [x, y] = [hex2rgb(a), hex2rgb(b)]; return "#" + x.map((v, i) => Math.round(gam(mix(lin(v), lin(y[i]), k)) * 255).toString(16).padStart(2, "0")).join(""); };
function palette(accent, paper, ink) {
  const [L, C, H] = lch(accent);
  paper = paper || hex(.955, Math.min(.016, C / 5), H); ink = ink || hex(.2, Math.min(.03, C / 4), H);
  const set = bg => { const fg = contrast(bg, paper) > contrast(bg, ink) ? paper : ink;
    const pop = bg === accent ? fg : until(accent, bg, 3); return { bg, fg, pop, soft: until(mixed(bg, fg, .45), bg, 4.5), line: mixed(bg, fg, .16), accent, on: contrast(accent, paper) > contrast(accent, ink) ? paper : ink }; };
  return { paper: set(paper), night: set(lum(ink) < lum(paper) ? ink : paper), accent: set(accent), deep: set(hex(.3, Math.min(C * .6, .09), H)), tint: set(mixed(paper, accent, .16)) };
}

/* ---- the film ------------------------------------------------------------------------------------------------------- */
const S = { size: [1080, 1920], seconds: 0, moves: [], type: [], cuts: [], looks: [], draw: [], sounds: [] };
const tracks = new Map(), base = new Map(), REST = { scale: 1, sx: 1, sy: 1, show: 1, draw: 1 };
let k = 1, set = {};
const find = (q, who) => { const f = typeof q === "string" ? [...D.querySelectorAll(q)] : q instanceof Element ? [q] : [...q || []]; if (!f.length) wrong(`${who}: nothing on the page matches "${q}"`); return f; };
const box = e => { const r = e.getBoundingClientRect(); return { x: (r.left + r.right) / 2 / k, y: (r.top + r.bottom) / 2 / k, w: r.width / k, h: r.height / k, l: r.left / k, t: r.top / k }; };

const value = (e, prop, t) => {                    // every move blends from wherever the one before it has got to
  let v = 0, first = true;
  for (const m of tracks.get(e)?.[prop] || []) {
    if (first) { v = m.from ?? REST[prop] ?? 0; first = false; }
    if (t < m.at) break;
    v = mix(m.from ?? v, m.to, m.ease(m.for ? cl((t - m.at) / m.for) : 1));
  }
  return first ? REST[prop] ?? 0 : v;
};
const track = (e, prop, m) => { if (!tracks.has(e)) tracks.set(e, {}); (tracks.get(e)[prop] ||= []).push(m); tracks.get(e)[prop].sort((a, b) => a.at - b.at); };
const KNOWN = ["x", "y", "scale", "sx", "sy", "turn", "rx", "ry", "z", "skew", "show", "blur", "draw", "count", "wght", "wdth"];
const HOW = ["for", "ease", "every", "order", "pivot", "drag", "as", "stay"];

function addMove(q, at, o) {
  const els = find(q, "move"), n = els.length, props = Object.keys(o).filter(p => KNOWN.includes(p) || p.startsWith("--"));
  for (const p in o) if (!props.includes(p) && !HOW.includes(p)) wrong(`move("${q}"): no option "${p}"; there is ${KNOWN.join(" ")} ${HOW.join(" ")}`);
  els.forEach((e, i) => {
    const place = o.order === "end" ? n - 1 - i : o.order === "centre" ? Math.abs(i - (n - 1) / 2) : i;
    const start = at + place * (o.every || 0), goes = {};
    for (const p of props) { let v = typeof o[p] === "function" && p !== "as" ? o[p](i, n) : o[p]; goes[p] = Array.isArray(v) ? v : [undefined, v]; }
    const leaving = props.some(p => (p === "show" || p === "scale") && goes[p][1] === 0), dur = o.for ?? (leaving ? .35 : .7);
    const arriving = !o.stay && !goes.show && ["x", "y", "z", "scale", "sx", "sy"].some(p => goes[p]?.[0] !== undefined && goes[p][1] === (REST[p] ?? 0) && goes[p][0] !== goes[p][1]);
    if (!tracks.has(e)) base.set(e, null);
    for (const p of props) track(e, p, { at: start, for: dur, from: goes[p][0], to: goes[p][1], ease: p === "show" || p === "blur" ? EASE.linear : ease(o.ease || (leaving ? "leave" : "settle")) });
    if (arriving && !tracks.get(e).show) track(e, "show", { at: start, for: Math.min(.12, dur / 4), from: 0, to: 1, ease: EASE.linear });
    const b = base.get(e) || {}; base.set(e, b);
    if (o.pivot) b.pivot = o.pivot; if (o.drag) b.drag = o.drag; if (o.as) b.as = o.as;
  });
}

function prepare(e) {                              // what the element looked like before anything moved it
  const b = base.get(e) || {}, c = getComputedStyle(e); base.set(e, b);
  if (b.done) return; b.done = true;
  b.t = c.transform === "none" ? "" : c.transform; b.o = +c.opacity; b.f = c.filter === "none" ? "" : c.filter; b.axes = [+c.fontWeight || 400, parseFloat(c.fontStretch) || 100];
  if (e instanceof SVGElement && e.tagName !== "svg") { e.style.transformBox = Array.isArray(b.pivot) ? "view-box" : "fill-box"; e.style.transformOrigin = "50% 50%"; }
  if (b.pivot) e.style.transformOrigin = Array.isArray(b.pivot) ? b.pivot.map(v => v + "px").join(" ") : b.pivot;
  if (tracks.get(e)?.draw) { b.len = e.getTotalLength ? e.getTotalLength() : 0; if (!b.len) wrong(`draw needs a line, not <${e.tagName}>`); }
}
function apply(e, t, frame) {
  const m = tracks.get(e), b = base.get(e), v = (p, u = t) => value(e, p, u), s = e.style;
  let turn = v("turn");
  if (b.drag) turn += b.drag * (["x", "y"].reduce((a, p) => a + (m[p] ? v(p, t - .02) - v(p, t - .13) : 0), 0)) / 100;       // the body trails behind its own path
  let f = `translate(${v("x")}px,${v("y")}px)`;
  if (m.z || m.rx || m.ry) f = `perspective(1800px) ` + f + ` translateZ(${v("z")}px)`;
  f += " " + b.t; if (turn) f += ` rotate(${turn}deg)`; if (m.rx) f += ` rotateX(${v("rx")}deg)`; if (m.ry) f += ` rotateY(${v("ry")}deg)`; if (m.skew) f += ` skewX(${v("skew")}deg)`;
  const z = v("scale"); f += ` scale(${z * v("sx")},${z * v("sy")})`;
  s.transform = f;
  if (m.show) { const o = cl(v("show")); s.opacity = o * b.o; s.visibility = o < .004 ? "hidden" : ""; }
  if (m.blur) { const r = Math.max(0, v("blur")); s.filter = (r > .05 ? `blur(${r}px) ` : "") + b.f; }
  if (m.draw) { const d = cl(v("draw")); s.strokeDasharray = `${b.len * d} ${b.len * 2}`; s.strokeOpacity = d < .0005 ? 0 : ""; }
  if (m.count) e.textContent = (b.as || (n => Math.round(n).toLocaleString("en-US")))(v("count", frame));
  if (m.wght || m.wdth) { s.fontWeight = Math.round(m.wght ? v("wght") : b.axes[0]); s.fontStretch = (m.wdth ? v("wdth") : b.axes[1]) + "%"; }
  for (const p in m) if (p.startsWith("--")) s.setProperty(p, v(p));
}

/* ---- type ------------------------------------------------------------------------------------------------------------ */
function split(e, letters) {                       // every letter stays where kerning put it before the word was taken apart
  e.setAttribute("data-words", ""); const out = [];
  const walk = D.createTreeWalker(e, NodeFilter.SHOW_TEXT), nodes = []; while (walk.nextNode()) nodes.push(walk.currentNode);
  for (const n of nodes) {
    const bits = n.textContent.split(/(\s+)/), hold = D.createDocumentFragment();
    let from = 0;
    for (const w of bits) {
      const here = from; from += w.length;
      if (!w.trim()) { if (w) hold.append(w.includes("\n") && getComputedStyle(e).whiteSpace.startsWith("pre") ? w : " "); continue; }
      const mask = D.createElement("span"); mask.className = "m-word";
      if (letters) [...w].reduce((i, c) => { const s = D.createElement("span"), r = D.createRange(); s.className = "m-bit"; s.textContent = c; r.setStart(n, here + i); r.setEnd(n, here + i + c.length);
        s._x = r.getBoundingClientRect().left / k; mask.append(s); out.push(s); return i + c.length; }, 0);
      else { const s = D.createElement("span"); s.className = "m-bit"; s.textContent = w; mask.append(s); out.push(s); }
      hold.append(mask);
    }
    n._new = hold;
  }
  nodes.forEach(n => n.replaceWith(n._new));
  if (letters) for (const mask of e.querySelectorAll(".m-word")) { const c = [...mask.children]; let slip = 0; const x0 = c[0]._x, b0 = c[0].getBoundingClientRect().left / k;
    const now = c.map(s => s.getBoundingClientRect().left / k - b0); c.forEach((s, i) => { const want = s._x - x0 - now[i] - slip; if (i && Math.abs(want) > .05 && Math.abs(want) < 40) { s.style.marginLeft = want + "px"; slip += want; } }); }
  return out;
}
const TYPE = {                                     // [properties at the start, seconds, ease, seconds between letters / words / lines, masked]
  rise: [h => ({ y: [h * 1.2, 0], show: [0, 1] }), .85, "settle", [.022, .07, .11], true],
  drop: [h => ({ y: [-h * 1.2, 0], show: [0, 1] }), .85, "settle", [.022, .07, .11], true],
  blur: [h => ({ blur: [h * .09, 0], show: [0, 1] }), .28, "linear", [.03, .075, .14], false],
  ink: [() => ({ show: [.16, 1] }), .22, "linear", [.03, .1, .2], false],
  slam: [() => ({ scale: [1.7, 1], show: [0, 1] }), .3, "snap", [.05, .14, .2], false],
  grow: [() => ({ wdth: [62, null], wght: [100, null], show: [0, 1] }), .8, "snap", [.035, .08, .12], false],
  cut: [() => ({ show: [0, 1] }), 0, "linear", [.05, .16, .3], false],
};
function addWords(q, at, o) {
  const how = TYPE[o.how || "rise"]; if (!how) return wrong(`words: no way called "${o.how}"; there is ${Object.keys(TYPE).join(", ")}`);
  for (const p in o) if (!["how", "by", "every", "for", "ease", "order", "out", "outFor"].includes(p)) wrong(`words("${q}"): no option "${p}"; there is how by every for ease order out`);
  const by = o.by || "word", h0 = o.how || "rise";
  let seen = 0;
  for (const e of find(q, "words")) {
    if (!e._bits) e._bits = split(e, by === "letter");
    if (how[4]) e.classList.add("m-mask");
    let bits = e._bits, group = bits.map((_, i) => i);
    if (by === "line") { let row = -1, y = -1e9; group = bits.map(b => { const v = b.parentNode.offsetTop; if (Math.abs(v - y) > 4) { row++; y = v; } return row; }); }
    const n = Math.max(...group) + 1, gap = o.every ?? how[3][{ letter: 0, word: 1, line: 2 }[by]];
    const place = i => seen + (o.order === "end" ? n - 1 - i : o.order === "centre" ? Math.abs(i - (n - 1) / 2) : i);
    bits.forEach((b, i) => {
      if (!base.has(b)) base.set(b, {});
      const c = getComputedStyle(b), size = parseFloat(c.fontSize), props = how[0](size), start = at + place(group[i]) * gap, dur = o.for ?? how[1];
      for (const p in props) track(b, p, { at: start, for: how[4] && p === "show" ? 0 : dur, from: props[p][0], to: props[p][1] ?? (p === "wdth" ? parseFloat(c.fontStretch) : +c.fontWeight), ease: p === "show" ? EASE.linear : ease(o.ease || how[2]) });
      if (o.out !== undefined) { const off = o.out + place(group[i]) * gap * .5, m = { at: off, for: o.outFor ?? .34, ease: EASE.leave };
        if (how[4]) { track(b, "y", { ...m, to: (h0 === "drop" ? 1 : -1) * size * 1.2 }); track(b, "show", { at: off + m.for, for: 0, to: 0, ease: EASE.linear }); } else { track(b, "show", { ...m, for: .2, to: 0, ease: EASE.linear }); track(b, "blur", { ...m, for: .2, to: size * .06 }); } }
    });
    seen += n;
  }
}
function fit(e) {                                  // data-fit: the longest line becomes as wide as its box
  const r = D.createRange(); r.selectNodeContents(e); const want = (parseFloat(e.dataset.fit) || 1) * e.clientWidth;
  for (let i = 0; i < 3; i++) { const now = Math.max(...[...r.getClientRects()].map(x => x.width / k)); if (now > 1) e.style.fontSize = parseFloat(getComputedStyle(e).fontSize) * want / now + "px"; }
}

/* ---- camera ---------------------------------------------------------------------------------------------------------- */
const view = (w, t) => { let v = [S.size[0] / 2, S.size[1] / 2, S.size[0], 0];                                                        // centre x, centre y, width seen
  for (const s of w._looks) { if (t < s.at) break; const to = s.to(t), p = s.ease(s.for ? cl((t - s.at) / s.for) : 1);
    const width = v[2] * (to[2] / v[2]) ** p, q = Math.abs(to[2] / v[2] - 1) < .02 ? p : (v[2] - width) / (v[2] - to[2]);               // zoom and pan share one path, so the target goes straight there
    v = [mix(v[0], to[0], q), mix(v[1], to[1], q), width, mix(v[3], to[3], p)]; }
  return v; };
const later = [];
function addLook(at, where, o) {
  const [w0, h0] = S.size, el = typeof where === "string" && where !== "all" ? find(where, "look")[0] : null;
  if (typeof where === "string" && where !== "all" && !el) return;
  const world = o.world ? find(o.world, "look")[0] : el ? el.closest(".world") : D.querySelector(".world");
  if (!world) return wrong(`look(${at}): put what the camera moves over in <div class="world">`);
  const worlds = world.parentNode.querySelectorAll(":scope > .world"), fill = o.fill || .7, pad = o.at || [.5, .5];                            // at: where on the frame it ends up
  let to;
  if (typeof where === "function") to = where; else if (Array.isArray(where)) to = () => where;
  else if (!el) to = () => [w0 / 2, h0 / 2, w0];
  else { let v; to = () => v; later.push(() => {                      // where the thing is once the camera gets there, not where it started
    const own = scenes.find(s => s.el.contains(el)); pose(at + (o.for ?? 1.1)); for (const s of scenes) s.el.style.display = s === own ? "block" : "none"; for (const w of worlds) w.style.transform = "none";
    const r = box(el), W1 = Math.max(r.w / fill, r.h / fill * w0 / h0 / 1.05); v = [r.x + (.5 - pad[0]) * W1, r.y + (.5 - pad[1]) * W1 * h0 / w0, W1]; }); }
  const stop = { at, for: o.for ?? 1.1, ease: ease(o.ease || "glide"), to: t => { const v = to(t) || [w0 / 2, h0 / 2, w0]; return [v[0], v[1], v[2], o.tilt || 0]; } };
  for (const w of worlds) (w._looks ||= []).push(stop);
}
function shoot(t) {
  for (const w of D.querySelectorAll(".world")) if (w._looks) { const [x, y, vw, tilt] = view(w, t), d = +(w.dataset.depth || 1), z = (S.size[0] / vw) ** d, [a, b] = [S.size[0] / 2, S.size[1] / 2];
    w.style.transform = `translate(${a}px,${b}px) rotate(${tilt}deg) scale(${z}) translate(${-(a + (x - a) * d)}px,${-(b + (y - b) * d)}px)`; }
}

/* ---- scenes and cuts --------------------------------------------------------------------------------------------------- */
let scenes = [], ground;
const names = { up: [0, -1], down: [0, 1], left: [-1, 0], right: [1, 0] };
function addCut(at, q, o) {
  const s = find(q, "cut")[0]; if (!s) return;
  for (const p in o) if (!["match", "from", "push", "for"].includes(p)) wrong(`cut(${at}): no option "${p}"; there is match from push for`);
  scenes.push({ at, el: s, o, for: o.for ?? (o.match ? 1 : o.from ? .8 : o.push ? .7 : 0) });
}
function measureCuts() {
  scenes.forEach((s, i) => { const prev = scenes[i - 1]; if (!prev || !(s.o.match || s.o.from)) return;
    const [qa, qb] = s.o.match || [s.o.from]; const a = find(qa, "cut")[0], b = qb && find(qb, "cut")[0]; if (!a || s.o.match && !b) { s.o = {}; return; }
    pose(s.at); for (const x of scenes) x.el.style.display = x === s || x === prev ? "block" : "none";
    s.a = box(a); if (b) s.b = box(b); s.round = parseFloat(getComputedStyle(a).borderRadius) || 0; });
}
function direct(t) {
  let now = 0; scenes.forEach((s, i) => { if (t >= s.at - (s.o.match || s.o.push ? s.for / 2 : 0)) now = i; });
  const s = scenes[now], prev = scenes[now - 1], half = s.o.match || s.o.push ? s.for / 2 : 0, p = s.for ? cl((t - s.at + half) / s.for) : 1, live = prev && p < 1;
  scenes.forEach((x, i) => { x.el.toggleAttribute("data-pan", !!live); const on = i === now || live && i === now - 1; x.el.style.display = on ? "block" : "none"; x.el.style.transform = ""; x.el.style.clipPath = ""; x.el.style.zIndex = i; x.el.style.background = live && s.o.match ? "none" : ""; });
  D.body.style.background = s.bg;
  if (!live) return;
  if (s.o.match) {                                 // both scenes ride one move that carries a onto b; the cut hides at its fastest frame
    const e = EASE.pass(p), K = Math.max(s.b.w, s.b.h) / Math.max(s.a.w, s.a.h), z = K ** e, q = Math.abs(K - 1) < .02 ? e : (z - 1) / (K - 1), x = mix(s.a.x, s.b.x, q), y = mix(s.a.y, s.b.y, q);
    prev.el.style.transform = `translate(${x}px,${y}px) scale(${z}) translate(${-s.a.x}px,${-s.a.y}px)`; s.el.style.transform = `translate(${x}px,${y}px) scale(${z / K}) translate(${-s.b.x}px,${-s.b.y}px)`;
    (p < .5 ? s : prev).el.style.display = "none"; D.body.style.background = `color-mix(in oklab, ${prev.bg}, ${s.bg} ${100 * e}%)`;
  } else if (s.o.from) {                           // the thing grows until it is the next scene's ground
    const e = EASE.glide(p), [w, h] = S.size, a = s.a, z = -w / 6; s.el.style.clipPath = `inset(${mix(a.t, z, e)}px ${mix(w - a.l - a.w, z, e)}px ${mix(h - a.t - a.h, z, e)}px ${mix(a.l, z, e)}px round ${mix(s.round, 0, e)}px)`;
  } else if (s.o.push) { const e = EASE.pass(p), [dx, dy] = names[s.o.push] || (wrong(`push: up, down, left or right, not "${s.o.push}"`), names.up), [w, h] = S.size;
    prev.el.style.transform = `translate(${dx * w * e}px,${dy * h * e}px)`; s.el.style.transform = `translate(${dx * w * (e - 1)}px,${dy * h * (e - 1)}px)`; }
}

/* ---- the picture: ground, grain, faces ------------------------------------------------------------------------------- */
const seeded = n => { let a = n * 1e9 | 0; return () => { a = a + 0x6D2B79F5 | 0; let x = Math.imul(a ^ a >>> 15, 1 | a); x = x + Math.imul(x ^ x >>> 7, 61 | x) ^ x; return ((x ^ x >>> 14) >>> 0) / 4294967296; }; };
function noise(size, strength) { const c = D.createElement("canvas"); c.width = c.height = size; const x = c.getContext("2d"), d = x.createImageData(size, size), r = seeded(.37);
  for (let i = 0; i < d.data.length; i += 4) { const v = (r() + r() + r() - 1.5) / 1.5; d.data[i] = d.data[i + 1] = d.data[i + 2] = v > 0 ? 255 : 0; d.data[i + 3] = Math.abs(v) * strength * 255; } x.putImageData(d, 0, 0); return c.toDataURL(); }
const CSS = (w, h) => `@font-face{font-family:Archivo;src:url(${HERE}archivo.woff2);font-weight:100 900;font-stretch:62% 125%}
@font-face{font-family:Newsreader;src:url(${HERE}newsreader.woff2);font-weight:200 800}
html{overflow:hidden;background:#000}body{margin:0;position:absolute;left:0;top:0;width:${w}px;height:${h}px;transform-origin:0 0;overflow:hidden;font:500 44px/1.25 Archivo,sans-serif;font-kerning:normal;text-rendering:geometricPrecision;-webkit-font-smoothing:antialiased}
section{position:absolute;inset:0;overflow:hidden;background:var(--bg);color:var(--fg);transform-origin:0 0}section *{box-sizing:border-box}
.world{position:absolute;inset:0;transform-origin:0 0}section svg{display:block;overflow:visible}svg text{font-family:inherit}
.huge{font:900 200px/.86 Archivo;font-stretch:62%;letter-spacing:-.012em;word-spacing:.07em}.title{font:750 110px/.98 Archivo;font-stretch:88%;letter-spacing:-.022em}
.serif{font:420 120px/1 Newsreader;letter-spacing:-.025em;font-optical-sizing:auto}.text{font:500 46px/1.28 Archivo;letter-spacing:-.005em}.code{font:500 48px/1.3 'Cascadia Mono','SF Mono',Consolas,Menlo,'DejaVu Sans Mono',monospace;letter-spacing:-.02em}.num{font-variant-numeric:tabular-nums lining-nums}
[data-fit]{white-space:nowrap}.m-word{display:inline-block;white-space:nowrap}.m-bit{display:inline-block}.m-mask .m-word{clip-path:inset(-.02em -.4em -.2em)}
.m-grain{background-size:384px;position:absolute;inset:-300px;pointer-events:none;z-index:999}`;

function film(seconds, o = {}) {
  for (const p in o) if (!["size", "accent", "paper", "ink", "grain", "blur", "steps"].includes(p)) wrong(`film: no option "${p}"; there is size accent paper ink grain blur steps`);
  Object.assign(S, { seconds, size: o.size || S.size, grain: o.grain ?? 1 }); W.DURATION = seconds; W.SIZE = S.size; W.SHUTTER = o.steps ? 0 : o.blur ?? .5; S.steps = o.steps;
  const st = D.createElement("style"); st.textContent = CSS(...S.size); D.head.prepend(st);
  set = palette(o.accent || "#e4572e", o.paper, o.ink);
  const rule = c => Object.entries(c).map(([n, v]) => `--${n}:${v}`).join(";");
  const st2 = D.createElement("style"); st2.textContent = `:root{${rule(set.paper)}}` + Object.entries(set).map(([n, c]) => `[data-ground=${n}]{${rule(c)}}`).join(""); st.after(st2);
}
let ready;
function pose(t, frame = t) { for (const e of tracks.keys()) apply(e, t, frame); const wait = S.draw.map(f => f(t, frame)); shoot(t); return Promise.all(wait); }
async function build() {
  if (!S.seconds) film(W.DURATION || 10);
  const size = () => { k = Math.min(innerWidth / S.size[0], innerHeight / S.size[1]); D.body.style.transform = `scale(${k})`; }; size();
  await Promise.all([D.fonts.load("900 40px Archivo"), D.fonts.load("400 40px Newsreader"), ...[...D.images].map(i => i.decode().catch(() => wrong(`picture missing: ${i.getAttribute("src")}`)))]); await D.fonts.ready;
  D.querySelectorAll("[data-fit]").forEach(fit);
  const first = D.querySelector("section");
  for (const c of S.cuts) addCut(...c); scenes.sort((a, b) => a.at - b.at); if (first && !scenes.some(s => s.el === first)) scenes.unshift({ at: 0, el: first, o: {}, for: 0 });
  D.querySelectorAll("section").forEach(e => { if (!scenes.some(s => s.el === e)) { wrong(`section "#${e.id}" is never shown: cut(at, "#${e.id}")`); e.style.display = "none"; } });
  for (const s of scenes) s.bg = getComputedStyle(s.el).backgroundColor;
  for (const l of S.looks) addLook(...l); for (const c of S.type) addWords(...c); for (const m of S.moves) addMove(...m);
  for (const w of D.querySelectorAll(".world")) { w._looks?.sort((a, b) => a.at - b.at); w.setAttribute("data-pan", ""); }
  for (const e of tracks.keys()) prepare(e);
  for (const f of later) f();
  measureCuts();
  if (S.grain) { ground = D.createElement("div"); ground.className = "m-grain"; ground.style.backgroundImage = `url(${noise(256, .045 * S.grain)})`; D.body.append(ground); }
}
const boil = t => { const r = seeded(Math.floor(t * 6 + 1e-6) / 31 + .2);                                       // steps: cut paper that a hand has just put down again
  for (const e of D.querySelectorAll("[data-boil]")) { const b = parseFloat(e.dataset.boil) || 1; e.style.translate = `${(r() - .5) * 4 * b}px ${(r() - .5) * 4 * b}px`; e.style.rotate = `${(r() - .5) * .7 * b}deg`; } };
W.seek = async (t, frame = t) => { await (ready ||= build()); if (S.steps) { t = frame = Math.floor(t * S.steps + 1e-6) / S.steps; boil(t); } await pose(t, frame); if (scenes.length) direct(t);
  if (ground) { const f = Math.floor(frame * 15 + 1e-6), r = seeded(f / 997 + .1); ground.style.transform = `translate(${Math.round(r() * 280)}px,${Math.round(r() * 280)}px)`; } };
const at = (n, t) => typeof t === "number" && !Number.isNaN(t) ? true : (wrong(`${n}: the time comes second, in seconds, not ${JSON.stringify(t)}`), false);
Object.assign(W, { film, cl, mix, P, spring, through, palette, contrast, now: (q, prop, t) => value(find(q, "now")[0], prop, t), ease: (p, e = "settle") => ease(e)(cl(p)), box, S,
  move: (q, t, o = {}) => at("move", t) && S.moves.push([q, t, o]), words: (q, t, o = {}) => at("words", t) && S.type.push([q, t, o]),
  look: (t, q, o = {}) => at("look", t) && S.looks.push([t, q, o]), cut: (t, q, o = {}) => at("cut", t) && S.cuts.push([t, q, o]),
  each: f => S.draw.push(f), sound: (n, t, v = .5) => S.sounds.push([n, t, v]), beat: (bpm, start = 0) => n => start + n * 60 / bpm, rnd: seeded });
W.SOUNDS = S.sounds;
})();
