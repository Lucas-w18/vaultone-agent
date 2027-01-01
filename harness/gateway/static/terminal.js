// The terminal page: xterm.js on the phone, a real shell on the PC (harness/gateway/terminal.py).
"use strict";
const csrf = document.querySelector("meta[name=csrf]").content;
const keys = document.getElementById("keys");
const ctrlKey = keys.querySelector("[data-key=ctrl]");
const term = new Terminal({ fontSize: 13, cursorBlink: true, scrollback: 5000, theme: { background: "#0b0d10" } });
const fit = new FitAddon.FitAddon();
let next = 0, running = false, replaying = false, typed = "", sending = false;

async function call(method, path, body) {
  const r = await fetch(path, { method, headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
                                body: body && JSON.stringify(body) });
  if (r.status === 401) location.href = "/";
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  return data;
}

const say = (text) => term.write(`\r\n\x1b[33m${text}\x1b[0m\r\n`);
const size = () => ({ cols: term.cols, rows: term.rows });

async function open() {
  try {
    const s = await call("POST", "/api/terminal", size());
    next = s.start;
    replaying = !s.fresh;
  } catch (e) { say(e.message); return; }
  term.reset();
  if (!running) { running = true; follow(); }
}

// One request waits on the PC until there is output, so text shows at once without polling.
async function follow() {
  while (running) {
    try {
      const s = await call("GET", "/api/terminal?after=" + next);
      term.write(s.text, () => { replaying = false; });
      next = s.next;
      running = s.running;
    } catch (e) {
      await new Promise((ok) => setTimeout(ok, 1500));      // asleep or out of range: try again
    }
  }
  say("The shell has ended. Tap Restart for a new one.");
}

// Keys go out in order: what is typed while one request is on its way goes with the next.
async function send(text) {
  typed += text;
  if (sending) return;
  sending = true;
  while (typed) {
    const text = typed.slice(0, 16000);
    typed = typed.slice(text.length);
    try { await call("POST", "/api/terminal/input", { text }); } catch (e) { typed = ""; say(e.message); }
  }
  sending = false;
}

function type(text) {
  if (replaying) return;          // the terminal answering a question from the shell's past output
  if (ctrlKey.classList.contains("on") && /^[a-z@[\]\\^_]$/i.test(text)) {
    text = String.fromCharCode(text.toUpperCase().charCodeAt(0) & 31);
    ctrlKey.classList.remove("on");
  }
  send(text);
}

const actions = {
  ctrl: () => ctrlKey.classList.toggle("on"),
  paste: async () => {
    try { term.paste(await navigator.clipboard.readText()); }
    catch (e) { term.paste(prompt("Paste here") || ""); }       // the clipboard needs https
  },
  restart: async () => {
    if (running && !confirm("End this shell and everything running in it?")) return;
    try { await call("POST", "/api/terminal/stop", {}); } catch (e) { return say(e.message); }
    while (running) await new Promise((ok) => setTimeout(ok, 100));
    open();
  },
};

keys.addEventListener("pointerdown", (e) => { if (e.target.matches("button")) e.preventDefault(); });  // keep the keyboard up
keys.addEventListener("click", (e) => {
  const { key, send: raw, arrow } = e.target.dataset;
  if (key) actions[key]();
  if (raw) send(raw);
  if (arrow) send((term.modes.applicationCursorKeysMode ? "\x1bO" : "\x1b[") + arrow);
  if (e.target.matches("button")) term.focus();
});

let resizing;
function refit() {
  document.body.style.height = window.visualViewport ? visualViewport.height + "px" : "";
  fit.fit();
  clearTimeout(resizing);
  resizing = setTimeout(() => { if (running) call("POST", "/api/terminal", size()).catch(() => {}); }, 200);
}

term.loadAddon(fit);
term.open(document.getElementById("screen"));
term.onData(type);
(window.visualViewport || window).addEventListener("resize", refit);
refit();
open();
term.focus();
