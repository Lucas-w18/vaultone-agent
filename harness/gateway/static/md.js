// An answer's markdown as real elements: code, lists, headings, tables, links. Built with textContent, never innerHTML.
"use strict";
const INLINE = /(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)|\*\*(?=\S)(.+?)\*\*|(?<![\w*])\*(?=[^\s*])([^*\n]+?)\*(?![\w*])|\[([^\[\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"'`)\]]*[^\s<>"'`)\].,;:!?])|!\[[^\[\]\n]*\]\(((?:[^()\/\\:\n][^()\\:\n]*\/)?(?:board\.json|[^()\/\\:\n]+\.svg))\)/g;
const ITEM = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;

// ![a pine](whiteboard/board.json): an agent shows what it drew, when it wants to or was asked. Only naming the file shows nothing
function showDrawn(path) {
  const agent = who.slice(1) || "_", place = el("button", "drawing");
  place.setAttribute("aria-label", "Open " + path);
  place.onclick = () => openFile(agent, path).catch((e) => toast(e.message));
  api("GET", `/api/agents/${encodeURIComponent(agent)}/file?path=${encodeURIComponent(path)}`).then((f) => {
    const picture = !f.truncated && drawing(path, f.text), stick = nearBottom();
    place.append(picture || path + " has no picture in it");
    if (stick) logEl.scrollTop = logEl.scrollHeight;
  }).catch(() => { place.textContent = path + " is not there"; });
  return place;
}
function drawing(path, text) {                  // as an <img> nothing inside an SVG can run or load
  if (!/\.svg$/i.test(path)) return board(text);
  const img = el("img", "board");
  img.alt = path; img.src = "data:image/svg+xml," + encodeURIComponent(text);
  return img;
}

function board(text) {                          // a whiteboard an agent keeps as strokes, as a picture; null for any other file
  let strokes;
  try { strokes = JSON.parse(text); } catch { return null; }
  if (!Array.isArray(strokes)) return null;
  const good = strokes.filter((s) => Array.isArray(s?.points) && s.points.length && s.points.every((p) => Number.isFinite(p?.x) && Number.isFinite(p?.y)));
  if (!good.length) return null;
  const draw = (tag, set) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in set) e.setAttribute(k, set[k]); return e; };
  const svg = draw("svg", { class: "board", role: "img", "aria-label": "The whiteboard" });
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const s of good) {
    for (const p of s.points) { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); }
    const at = s.points.map((p) => p.x + "," + p.y);
    svg.append(draw("polyline", { points: (at.length > 1 ? at : [at[0], at[0]]).join(" "), fill: "none", stroke: CSS.supports("color", s.color) ? s.color : "#111", "stroke-width": s.size > 0 ? s.size : 4, "stroke-linecap": "round", "stroke-linejoin": "round" }));
  }
  const room = 20 + Math.max(x1 - x0, y1 - y0) * 0.05;
  svg.setAttribute("viewBox", [x0 - room, y0 - room, x1 - x0 + 2 * room, y1 - y0 + 2 * room].join(" "));
  return svg;
}

function inline(node, text) {
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    node.append(text.slice(at, m.index));
    at = m.index + m[0].length;
    const url = m[6] || m[7];
    if (m[8]) { node.append(who === "" || who?.startsWith("@") ? showDrawn(m[8]) : m[0]); continue; }
    const one = m[2] !== undefined ? el("code", null, m[2].trim() ? m[2].replace(/^ (.*) $/, "$1") : m[2]) : m[3] !== undefined ? inline(el("strong"), m[3]) : m[4] !== undefined ? inline(el("em"), m[4]) : el("a", null, m[5] || url);
    if (url) { one.href = url; one.target = "_blank"; one.rel = "noopener noreferrer"; }
    node.append(one);
  }
  node.append(text.slice(at));
  return node;
}

function codeBlock(text) {
  const box = el("div", "code"), copy = el("button", "link small", "Copy");
  copy.onclick = (e) => { e.stopPropagation(); navigator.clipboard?.writeText(text).then(() => { copy.textContent = "Copied"; }).catch(() => toast("Hold the text to copy it.")); };
  box.append(el("pre", null, text), copy);
  return box;
}

function rich(text) {                           // one answer of an assistant
  const out = el("div", "msg assistant"), rows = text.split("\n");
  let para = [];
  const flush = () => { if (para.length) out.append(inline(el("p"), para.join("\n"))); para = []; };
  const cells = (r) => r.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i], fence = r.match(/^\s*(`{3,}|~{3,})/), head = r.match(/^#{1,6}\s+(.*)$/);
    if (fence && (fence[1][0] !== "`" || !r.slice(fence[0].length).includes("`"))) {
      flush();
      const code = [], end = new RegExp("^\\s*" + fence[1][0] + `{${fence[1].length},}\\s*$`);
      while (++i < rows.length && !end.test(rows[i])) code.push(rows[i]);
      out.append(codeBlock(code.join("\n")));
    } else if (head) { flush(); out.append(inline(el("h4"), head[1])); }
    else if (r.includes("|") && /^\|?\s*:?-+:?(\s*\|\s*:?-+:?)+\s*\|?$/.test((rows[i + 1] || "").trim())) {
      flush();
      const table = el("table"), line = (row, tag) => { const tr = el("tr"); for (const c of cells(row)) tr.append(inline(el(tag), c)); table.append(tr); };
      line(r, "th"); i++;
      while (i + 1 < rows.length && rows[i + 1].includes("|")) line(rows[++i], "td");
      const wrap = el("div", "table"); wrap.append(table); out.append(wrap);
    } else if (ITEM.test(r)) {                  // one element a line, moved in by its depth: a list cut short by the stream cannot break
      flush();
      const [, deep, mark, said] = r.match(ITEM), li = el("div", "li"), body = [said];
      while (i + 1 < rows.length && /^\s{2,}\S/.test(rows[i + 1]) && !ITEM.test(rows[i + 1]) && !/^\s*(`{3}|~{3})/.test(rows[i + 1])) body.push(rows[++i].trim());
      li.style.marginLeft = Math.min(4, Math.floor(deep.length / 2)) * 16 + "px";
      li.append(el("span", "mark", /\d/.test(mark) ? mark : "•"), inline(el("span"), body.join("\n")));
      out.append(li);
    } else if (!r.trim()) flush();
    else para.push(r);
  }
  flush();
  return out;
}
