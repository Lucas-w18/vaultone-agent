// Flat cut-out dolls with thick ink outlines, drawn in code: people, bears, trees, light. Everything takes a canvas context,
// draws around (0,0) at its feet, and depends only on what it is given, so every frame can be drawn again.
const INK = "#1d1410";
const TAU = Math.PI * 2;
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, k) => a + (b - a) * k;
const ease = k => { k = clamp(k); return k * k * (3 - 2 * k); };
const soft = k => 1 - Math.pow(1 - clamp(k), 3);
const part = (t, a, b) => clamp((t - a) / (b - a));
const rnd = seed => { let s = seed * 2654435761 >>> 0 || 1; return () => { s ^= s << 13; s >>>= 0; s ^= s >>> 17; s ^= s << 5; s >>>= 0; return s / 4294967296; }; };

function shape(g, fill, draw, line = 7, ink = INK) {
  g.beginPath(); draw(g);
  if (fill) { g.fillStyle = fill; g.fill(); }
  if (line) { g.lineWidth = line; g.strokeStyle = ink; g.lineJoin = g.lineCap = "round"; g.stroke(); }
}
const at = (g, x, y, f, s = 1, r = 0, sx = 1) => { g.save(); g.translate(x, y); g.rotate(r); g.scale(s * sx, s); f(g); g.restore(); };
const oval = (x, y, a, b, r = 0) => g => g.ellipse(x, y, a, b, r, 0, TAU);
const poly = (...p) => g => { g.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) g.lineTo(p[i], p[i + 1]); g.closePath(); };
const round = (x, y, w, h, r) => g => g.roundRect(x, y, w, h, r);

function limb(g, x1, y1, x2, y2, w, fill, line = 7, bend = 0) {
  const mx = (x1 + x2) / 2 + bend, my = (y1 + y2) / 2;
  for (const [c, k] of [[INK, w + line * 2], [fill, w]]) {
    g.beginPath(); g.moveTo(x1, y1); g.quadraticCurveTo(mx, my, x2, y2);
    g.strokeStyle = c; g.lineWidth = k; g.lineCap = "round"; g.stroke();
  }
}

// shade: a soft dark side laid inside whatever was drawn last with `draw`
function shade(g, draw, x, y, r, a = .22, c = "40,18,30") {
  g.save(); g.beginPath(); draw(g); g.clip();
  const q = g.createRadialGradient(x, y, r * .35, x, y, r); q.addColorStop(0, `rgba(${c},0)`); q.addColorStop(1, `rgba(${c},${a})`);
  g.fillStyle = q; g.fillRect(-3000, -3000, 6000, 6000); g.restore();
}

function eye(g, x, y, r, { look = 0, up = 0, open = 1, iris = "#2b1a12", white = "#fff8ea" } = {}) {
  if (open < .12) { shape(g, null, q => { q.moveTo(x - r, y); q.quadraticCurveTo(x, y + r * .5, x + r, y); }, 6); return; }
  g.save(); shape(g, white, oval(x, y, r, r * open), 5); g.beginPath(); g.ellipse(x, y, r, r * open, 0, 0, TAU); g.clip();
  g.fillStyle = iris; g.beginPath(); g.arc(x + look * r * .45, y + up * r * .45, r * .55, 0, TAU); g.fill();
  g.fillStyle = "#fff"; g.beginPath(); g.arc(x + look * r * .45 + r * .18, y + up * r * .45 - r * .2, r * .17, 0, TAU); g.fill(); g.restore();
}

// ---- people: big round head, small body, stick legs. 400 tall. o.face: 1 right, -1 left, 0 to us, 2 from behind
function person(g, o = {}) {
  const c = { coat: "#7a5a36", trousers: "#4a3a2a", skin: "#e9b48c", hair: "#5a3a22", hat: "", boots: "#3a251a", ...o };
  const step = c.step || 0, sw = Math.sin(step) * 26, f = c.face ?? 0, back = f === 2;
  limb(g, -20, -130, -22 + sw, -12, 22, c.trousers); limb(g, 20, -130, 22 - sw, -12, 22, c.trousers);
  for (const x of [-22 + sw, 22 - sw]) { shape(g, c.boots, round(x - 17, -52, 34, 46, 8)); shape(g, c.boots, round(x - (f < 0 ? 32 : 17), -20, f === 0 || back ? 36 : 48, 22, 9)); }
  const body = q => { q.moveTo(-50, -250); q.quadraticCurveTo(0, -272, 50, -250); q.lineTo(62, -104); q.quadraticCurveTo(0, -90, -62, -104); q.closePath(); };
  if (!c.armFront) limb(g, -48, -232, -66 - (c.arm || 0) * 10, -140, 24, c.coat);
  shape(g, c.coat, body); shade(g, body, -20, -220, 190, .3);
  if (!back) { shape(g, null, q => { q.moveTo(0, -258); q.lineTo(0, -100); }, 4); for (const y of [-220, -185, -150]) shape(g, "#d9b45a", oval(10, y, 5, 5), 3); }
  if (c.belt !== false) { shape(g, "#3a251a", round(-59, -142, 118, 16, 4), 5); if (!back) shape(g, "#d9b45a", round(-13, -146, 26, 24, 4), 4); }
  if (c.scarf) shape(g, c.scarf, q => { q.moveTo(-34, -262); q.quadraticCurveTo(0, -232, 34, -262); q.lineTo(28, -240); q.quadraticCurveTo(0, -214, -28, -240); q.closePath(); }, 5);
  if (c.armFront) c.armFront(g); else limb(g, 48, -232, 66 + (c.arm || 0) * 10, -140, 24, c.coat);
  if (!c.armFront) for (const s of [-1, 1]) shape(g, c.skin, oval(s * (68 + (c.arm || 0) * 10), -130, 14, 14), 6);
  at(g, 0, -318, q => head(q, c), 1, c.tilt || 0);
}

function head(g, c) {
  const f = c.face ?? 0, back = f === 2, d = back ? 0 : f * 20, skull = oval(0, 0, 70, 72);
  shape(g, back ? c.hair : c.skin, skull); shade(g, skull, d + 14, -16, 118, .34);
  if (!back) {
    g.save(); g.beginPath(); skull(g); g.clip();
    shape(g, c.hair, q => { q.moveTo(-90, 10); q.quadraticCurveTo(-60, -38, d, -40); q.quadraticCurveTo(60, -38, 90, 10); q.lineTo(90, -100); q.lineTo(-90, -100); q.closePath(); }, 5); g.restore();
    const e = c.open ?? 1;
    if (c.glasses) {
      for (const s of [-1, 1]) { eye(g, d + s * 25, -2, 11, { open: e, look: c.look || 0, up: c.up || 0 }); shape(g, "rgba(255,255,255,.14)", oval(d + s * 25, -2, 21, 21), 5); }
      shape(g, null, q => { q.moveTo(d - 5, -4); q.quadraticCurveTo(d, -9, d + 5, -4); }, 4);
    } else for (const s of [-1, 1]) eye(g, d + s * 24, -2, 10, { open: e, look: c.look || 0, up: c.up || 0 });
    const b = c.brow || 0;
    for (const s of [-1, 1]) shape(g, null, q => { q.moveTo(d + s * 40, -30 - b * 5); q.lineTo(d + s * 12, -28 + b * 8); }, 8, c.hair === "#e8e2d4" ? "#8a8274" : INK);
    if (c.moustache) shape(g, c.moustache, q => { q.moveTo(d, 18); q.quadraticCurveTo(d + 20, 10, d + 42, 34); q.quadraticCurveTo(d + 18, 40, d, 31); q.quadraticCurveTo(d - 18, 40, d - 42, 34); q.quadraticCurveTo(d - 20, 10, d, 18); }, 5);
    else shape(g, null, q => { const m = c.smile || 0; q.moveTo(d - 13, 34); q.quadraticCurveTo(d, 34 + m * 12, d + 13, 34); }, 5);
    if (c.beard) shape(g, c.beard, q => { q.moveTo(d - 48, 14); q.quadraticCurveTo(d - 40, 44, d, 44); q.quadraticCurveTo(d + 40, 44, d + 48, 14); q.quadraticCurveTo(d + 52, 78, d, 88); q.quadraticCurveTo(d - 52, 78, d - 48, 14); }, 5);
  }
  if (c.hat === "wide") { shape(g, c.hatColor || "#8a6a42", q => { q.moveTo(-50, -42); q.quadraticCurveTo(-46, -104, -8, -96); q.quadraticCurveTo(4, -88, 14, -96); q.quadraticCurveTo(48, -102, 50, -42); q.closePath(); }); shape(g, "#3a251a", q => { q.moveTo(-51, -56); q.quadraticCurveTo(0, -40, 51, -56); q.lineTo(51, -40); q.quadraticCurveTo(0, -24, -51, -40); q.closePath(); }, 4); shape(g, c.hatColor || "#8a6a42", q => { q.moveTo(-112, -44); q.quadraticCurveTo(0, -12, 112, -44); q.quadraticCurveTo(60, -58, 48, -48); q.quadraticCurveTo(0, -34, -48, -48); q.quadraticCurveTo(-60, -58, -112, -44); }); }
  if (c.hat === "cap") { shape(g, c.hatColor || "#5a5a66", q => { q.moveTo(-68, -30); q.quadraticCurveTo(-60, -98, 4, -92); q.quadraticCurveTo(66, -90, 68, -30); q.closePath(); }); shape(g, c.hatColor || "#5a5a66", oval(d * 1.5, -32, 58, 11)); }
  if (c.hat === "bun") { shape(g, c.hair, oval(0, -82, 30, 24)); }
}

// ---- the real bear, black, on four legs or sitting up tied
const FUR = "#33262a", MUZZLE = "#b58a5e";
function bearHead(g, o = {}) {
  const r = 100, sk = oval(0, 0, r, r * .92);
  for (const s of [-1, 1]) { shape(g, FUR, oval(s * 70, -70, 34, 34), 9); shape(g, "#6a4a48", oval(s * 70, -68, 17, 17), 0); }
  shape(g, FUR, sk, 9); shade(g, sk, 20, -30, 170, .5, "10,4,14");
  const l = (o.look || 0) * 12;
  shape(g, MUZZLE, oval(l, 36, 50, 38), 7); shape(g, "#181014", oval(l, 16, 21, 14), 4); g.fillStyle = "rgba(255,255,255,.55)"; g.beginPath(); g.ellipse(l + 6, 11, 6, 3, -.3, 0, TAU); g.fill();
  shape(g, null, q => { q.moveTo(l, 30); q.lineTo(l, 44); q.moveTo(l - 18, 52 + (o.sad ? 4 : 0)); q.quadraticCurveTo(l, o.sad ? 40 : 58, l + 18, 52 + (o.sad ? 4 : 0)); }, 6);
  for (const s of [-1, 1]) eye(g, s * 40 + l * .6, -14, 15, { open: o.open ?? 1, look: o.look || 0, up: o.up || 0, iris: "#6b3a16" });
  for (const s of [-1, 1]) shape(g, null, q => { q.moveTo(s * 58 + l * .6, -38 + (o.sad ? 8 : 0)); q.lineTo(s * 24 + l * .6, -42 - (o.sad ? 6 : 0)); }, 7, "#0d080a");
}
function bearRun(g, k) {
  const s = Math.sin(k), c = Math.cos(k);
  for (const [x, d, back] of [[-110, s, 1], [92, -s, 1], [-80, c, 0], [122, -c, 0]]) limb(g, x, -90, x + d * 58, -14 - Math.max(0, -d) * 24, 42, back ? "#241a1e" : FUR, 8);
  const b = q => { q.moveTo(-170, -120); q.quadraticCurveTo(-150, -230, -20, -216 + s * 8); q.quadraticCurveTo(110, -236, 160, -150); q.quadraticCurveTo(140, -70, 0, -78); q.quadraticCurveTo(-140, -60, -170, -120); };
  shape(g, FUR, b, 9); shade(g, b, 20, -210, 260, .5, "10,4,14"); at(g, 178, -186 + s * 8, q => bearHead(q, { look: .8 }), .72);
}
function bearSit(g, o = {}) {
  const br = Math.sin(o.breath || 0) * 4, b = q => { q.moveTo(-96, -20); q.quadraticCurveTo(-130, -200 - br, -60, -262 - br); q.quadraticCurveTo(0, -290 - br, 60, -262 - br); q.quadraticCurveTo(130, -200 - br, 96, -20); q.quadraticCurveTo(0, 6, -96, -20); };
  shape(g, FUR, b, 9); shade(g, b, 20, -190, 210, .5, "10,4,14"); shape(g, "#564046", oval(0, -120 - br, 52, 74), 0);
  for (const s of [-1, 1]) { shape(g, FUR, oval(s * 84, -24, 46, 32), 9); shape(g, "#6a4a48", oval(s * 92, -24, 18, 14), 0); limb(g, s * 78, -220 - br, s * 112, -120, 40, FUR, 8); }
  if (o.rope) for (const y of [-236, -206, -120]) { limb(g, -104, y, 104, y + 10, 10, "#cfa564", 5, 0); }
  at(g, 0, -330 - br, q => bearHead(q, o), 1, o.tilt || 0);
}

// ---- the toy: golden plush, button eyes, a stitched seam, one arm up if asked
function teddy(g, o = {}) {
  const P = o.fur || "#c98a3e", L = o.light || "#edc588", w = o.wave || 0, ln = o.line ?? 8;
  for (const s of [-1, 1]) { shape(g, P, oval(s * 58, -34, 40, 48, s * -.5), ln); shape(g, L, oval(s * 70, -26, 21, 25, s * -.5), ln * .5); }
  const b = oval(0, -118, 84, 94); shape(g, P, b, ln); shade(g, b, 24, -150, 160, .34, "70,20,10"); shape(g, L, oval(0, -106, 48, 56), ln * .5);
  limb(g, -70, -172, -112, -104, 40, P, ln); limb(g, 70, -172, 112 + w * 16, -104 - w * 150, 40, P, ln);
  at(g, 0, -262, q => {
    for (const s of [-1, 1]) { shape(q, P, oval(s * 72, -66, 34, 34), ln); shape(q, L, oval(s * 72, -64, 18, 18), ln * .4); }
    const h = oval(0, 0, 98, 88); shape(q, P, h, ln); shade(q, h, 28, -30, 165, .34, "70,20,10");
    shape(q, L, oval(0, 32, 42, 32), ln * .6); shape(q, "#3a2018", oval(0, 16, 17, 12), 3);
    shape(q, null, z => { z.moveTo(0, 28); z.lineTo(0, 40); z.moveTo(-17, 44); z.quadraticCurveTo(0, 56, 17, 44); }, 5, "#3a2018");
    for (const s of [-1, 1]) { const op = o.open ?? 1; if (op < .15) { shape(q, null, z => { z.moveTo(s * 38 - 13, -10); z.quadraticCurveTo(s * 38, -2, s * 38 + 13, -10); }, 7); continue; }
      shape(q, "#1b120f", oval(s * 38, -10, 14, 14 * op), 3); q.fillStyle = "rgba(255,255,255,.9)"; q.beginPath(); q.arc(s * 38 + 5, -15, 4.5 * op, 0, TAU); q.fill(); }
    q.setLineDash([9, 9]); shape(q, null, z => { z.moveTo(0, -86); z.lineTo(0, -34); }, 3, "rgba(70,30,10,.7)"); q.setLineDash([]);
  }, 1, o.tilt || 0);
}
function dog(g, k, coat = "#c9a070") {
  const s = Math.sin(k); for (const [x, d] of [[-44, s], [40, -s], [-30, -s], [54, s]]) limb(g, x, -48, x + d * 26, -6 - Math.max(0, d) * 10, 13, coat, 6);
  shape(g, coat, q => { q.moveTo(-64, -62); q.quadraticCurveTo(0, -96, 62, -74); q.quadraticCurveTo(66, -40, 0, -42); q.quadraticCurveTo(-60, -34, -64, -62); }, 6);
  limb(g, -62, -66, -98, -100 + s * 8, 9, coat, 6); shape(g, coat, oval(84, -88, 30, 24), 6); shape(g, coat, round(96, -92, 40, 22, 10), 6); shape(g, "#7a4a2a", oval(68, -84, 13, 26, .3), 5); shape(g, "#1d1410", oval(134, -86, 6, 5), 0); shape(g, "#1d1410", oval(90, -94, 4, 5), 0);
}

// ---- places
function sky(g, W, H, stops) { const q = g.createLinearGradient(0, 0, 0, H); stops.forEach(([p, c]) => q.addColorStop(p, c)); g.fillStyle = q; g.fillRect(-W, -H, W * 3, H * 3); }
function tree(g, seed, w, h, c, line = 7, moss = "") {
  const r = rnd(seed), lean = (r() - .5) * 60;
  const tr = q => { q.moveTo(-w * .9, 10); q.quadraticCurveTo(-w * .42, -h * .12, -w * .4 + lean * .5, -h * .5); q.lineTo(-w * .36 + lean, -h); q.lineTo(w * .36 + lean, -h); q.lineTo(w * .4 + lean * .5, -h * .5); q.quadraticCurveTo(w * .42, -h * .12, w * .9, 10); q.closePath(); };
  for (let i = 0; i < 4; i++) { const y = -h * (.45 + r() * .5), s = i % 2 ? 1 : -1, l = 120 + r() * 180; limb(g, lean * .7, y, lean * .7 + s * l, y - 60 - r() * 120, w * .16, c, line * .8, s * 20); if (moss) for (let j = 0; j < 3; j++) shape(g, moss, q => { const x = lean * .7 + s * l * (.45 + j * .22), yy = y - 40 - j * 30; q.moveTo(x - 14, yy); q.quadraticCurveTo(x - 4, yy + 90 + r() * 70, x, yy + 130 + r() * 60); q.quadraticCurveTo(x + 8, yy + 70, x + 16, yy); q.closePath(); }, line * .5); }
  shape(g, c, tr, line); if (line) for (let i = 0; i < 7; i++) { const y = -h * r(), x = (r() - .5) * w * .4 + lean * (-y / h); shape(g, null, q => { q.moveTo(x, y); q.lineTo(x + 4, y - 40 - r() * 70); }, 3.5, "rgba(20,10,10,.55)"); }
}
function ground(g, W, y, c, seed, line = 7) { const r = rnd(seed); shape(g, c, q => { q.moveTo(-W, y + 2400); q.lineTo(-W, y); for (let x = -W; x <= W * 2; x += 120) q.quadraticCurveTo(x + 60, y - 26 * r(), x + 120, y + 14 * (r() - .5)); q.lineTo(W * 2, y + 2400); q.closePath(); }, line); }
function grass(g, x1, x2, y, seed, c, n, t = 0, h = 46) { const r = rnd(seed); for (let i = 0; i < n; i++) { const x = lerp(x1, x2, r()), yy = y + r() * 50, l = h * (.5 + r()), b = Math.sin(t * 1.3 + x * .01) * 7; shape(g, c, q => { q.moveTo(x - 6, yy); q.quadraticCurveTo(x - 2, yy - l * .6, x + (r() - .5) * 30 + b, yy - l); q.quadraticCurveTo(x + 5, yy - l * .5, x + 7, yy); }, 3); } }
function glow(g, x, y, r, c, a = 1) { g.save(); g.globalCompositeOperation = "screen"; g.globalAlpha = a; const q = g.createRadialGradient(x, y, 0, x, y, r); q.addColorStop(0, c); q.addColorStop(1, "rgba(0,0,0,0)"); g.fillStyle = q; g.fillRect(x - r, y - r, r * 2, r * 2); g.restore(); }
function rays(g, x, y, t, a = .12, c = "255,225,160") { g.save(); g.globalCompositeOperation = "screen"; for (let i = 0; i < 6; i++) { const w = .035 + .02 * Math.sin(i * 7), an = 1.1 + i * .17 + Math.sin(t * .3 + i) * .02, q = g.createLinearGradient(x, y, x + Math.cos(an) * 1900, y + Math.sin(an) * 1900); q.addColorStop(0, `rgba(${c},${a})`); q.addColorStop(1, `rgba(${c},0)`); g.fillStyle = q; g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(an - w) * 2300, y + Math.sin(an - w) * 2300); g.lineTo(x + Math.cos(an + w) * 2300, y + Math.sin(an + w) * 2300); g.fill(); } g.restore(); }
function dust(g, W, H, t, seed, n, c = "255,235,190", up = 14) { const r = rnd(seed); for (let i = 0; i < n; i++) { const x = (r() * W + Math.sin(t * .5 + i) * 30 + W) % W, y = ((r() * H - t * up * (.4 + r())) % H + H) % H, s = 1.5 + r() * 4; g.fillStyle = `rgba(${c},${.18 + .4 * r()})`; g.beginPath(); g.arc(x, y, s, 0, TAU); g.fill(); } }
