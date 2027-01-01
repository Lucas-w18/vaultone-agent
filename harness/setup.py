"""`harness setup` and `harness permissions`: first-run setup and the permission rules, for anyone.

setup: makes the home (like init), picks the model (a local Ollama model, any OpenAI-compatible server or API,
or Anthropic), stores an API key in <home>/.env (the gate never lets an agent read it), sets how much the agent
may do on its own (a permission preset), and asks who the user is. Three questions, each with a default; then it tries
the model. It runs by itself at the very first start. Every answer has a flag, so `setup --yes` runs unattended.

permissions: shows DELEGATION.md, applies a preset, or moves one rule (`permissions set bash "git *" do`). The
user owns these rules: agents can never write them, the user can change them at any time.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import httpx
import yaml

from . import bring, engine, pick
from .doctor import _is_local
from .init import init_home
from .instructions import read_text

SECTIONS = ("Do", "Ask", "Never")
# A new install starts with one rule, the keys file, and everything else asks: each person sets the rest. A preset adds to Do.
LOOK = ["read_file: **", "view_image: **", "list_dir: **", "glob: **", "grep: **", "load_skill: *", "memory_read: *",
        "todo_write: *", "repo_map: **", "search_sessions: *", "send: *", "ask_user: *", "board_*: *"]
PRESETS = {
    "cautious": LOOK,                     # reads and looks on its own, asks before it changes anything
    "balanced": LOOK + ["write_file: **", "edit_file: **", "web_search: *", "web_fetch: *", "browse: *",
                        "memory_write: *", "state_update: *"],
    "autonomous": ["*: *", "*: **"],      # all but Never; the built-in protections still hold
}
PROVIDERS = {
    "ollama": {"base_url": "http://localhost:11434", "key": None},
    "llamacpp": {"base_url": "http://localhost:8080/v1", "key": None},
    "openai": {"base_url": "https://api.openai.com/v1", "key": "OPENAI_API_KEY"},
    "anthropic": {"base_url": "https://api.anthropic.com", "key": "ANTHROPIC_API_KEY"},
}


# ---- permission rules -------------------------------------------------------------------------------------

def parse(text: str) -> tuple[list[str], dict[str, list[str]]]:
    """Split DELEGATION.md into its lines and each section's rule lines (`- tool: glob`)."""
    lines, rules, cur = text.splitlines(), {s: [] for s in SECTIONS}, None
    for ln in lines:
        m = re.match(r"##\s+(\w+)\s*$", ln)
        if m:
            cur = m.group(1) if m.group(1) in SECTIONS else None
        elif cur and re.match(r"-\s+\S+:\s*\S", ln):
            rules[cur].append(ln.strip())
    return lines, rules


def render(lines: list[str], rules: dict[str, list[str]]) -> str:
    """Rewrite each section's rules in place, keeping comments and prose."""
    out, cur = [], None
    for ln in lines:
        m = re.match(r"##\s+(\w+)\s*$", ln)
        if m:
            if cur:
                out += rules[cur]
            cur = m.group(1) if m.group(1) in SECTIONS else None
            out.append(ln)
        elif cur and re.match(r"-\s+\S+:\s*\S", ln):
            continue
        else:
            out.append(ln)
    if cur:
        out += rules[cur]
    for s in SECTIONS:                                    # a section the file lacked
        if rules[s] and not any(re.match(rf"##\s+{s}\s*$", ln) for ln in lines):
            out += ["", f"## {s}", *rules[s]]
    return "\n".join(out).rstrip() + "\n"


def _rule(text: str) -> tuple[str, str]:
    """`tool: glob` in two parts. A space inside the glob counts: `work notes.txt` is not `worknotes.txt`, whose change took the other's Never away (12-31)."""
    tool, _, glob = text.partition(":")
    return tool.strip(), glob.strip()


def set_rule(text: str, tool: str, glob: str, where: str) -> str:
    """Move one rule to a section, leaving every other line, comments included, where it is."""
    where = where.capitalize()
    if where not in SECTIONS:
        raise SystemExit(f"where must be do, ask or never, not {where!r}")
    same = {_rule(f"{tool}:{glob}")} | ({(tool, "*"), (tool, "**")} if glob in ("*", "**") else set())
    lines = [ln for ln in text.splitlines()
             if not (ln.strip().startswith("-") and _rule(ln.strip()[1:]) in same)]
    heads = [i for i, ln in enumerate(lines) if re.match(r"##\s+\w+\s*$", ln)]
    start = next((i for i in heads if re.match(rf"##\s+{where}\s*$", lines[i])), None)
    if start is None:
        return "\n".join([*lines, "", f"## {where}", f"- {tool}: {glob}"]).strip() + "\n"
    end = next((i for i in heads if i > start), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return "\n".join([*lines[:end], f"- {tool}: {glob}", *lines[end:]]).rstrip() + "\n"


def preset(text: str, name: str) -> str:
    if name not in PRESETS:
        raise SystemExit(f"preset must be one of {', '.join(PRESETS)}")
    lines, rules = parse(text)
    order = list(PRESETS)
    wider = {_rule(r) for level in order[order.index(name) + 1:] for r in PRESETS[level]} - {_rule(r) for r in PRESETS[name]}
    rules["Do"] = [r for r in rules["Do"] if _rule(r[2:]) not in wider]      # back to `cautious` from `autonomous` everything still ran unasked (12-31)
    have = {_rule(r[2:]) for r in rules["Do"]}
    rules["Do"] += [f"- {r}" for r in PRESETS[name] if _rule(r) not in have]
    return render(lines, rules)


def _write(path: str, text: str) -> None:
    from .state import _atomic_write
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
    _atomic_write(path, text)


def permissions(home: str, argv: list[str], say=print) -> int:
    path = os.path.join(home, "DELEGATION.md")
    if not os.path.exists(path):
        init_home(home)
    text = read_text(path)
    if not argv or argv[0] == "show":
        _, rules = parse(text)
        say(f"{path}  (yours to edit by hand too; agents can never change it)")
        for s in SECTIONS:
            say(f"\n{s}:")
            for r in rules[s]:
                say(f"  {r[2:]}")
        say("\nThe strictest matching rule wins (Never > Ask > Do); a call no rule matches is Ask."
            "\nChange: harness permissions preset cautious|balanced|autonomous"
            "\n        harness permissions set TOOL GLOB do|ask|never"
            "\n  e.g.  set bash \"*\" do      then  set bash \"rm *\" ask   (commands run freely, deletes still ask)")
        return 0
    if argv[0] == "preset" and len(argv) == 2:
        _write(path, preset(text, argv[1]))
    elif argv[0] == "set" and len(argv) == 4:
        _write(path, set_rule(text, argv[1], argv[2], argv[3]))
    else:
        say("usage: harness permissions [show | preset NAME | set TOOL GLOB do|ask|never]")
        return 2
    say(f"saved {path} (old copy: DELEGATION.md.bak)")
    return 0


# ---- models and keys --------------------------------------------------------------------------------------

def ollama_models() -> list[str]:
    try:
        out = subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip()]


def model_entry(provider: str, model: str, base_url: str | None = None, key_env: str | None = "") -> dict:
    p = PROVIDERS[provider]
    e = {"provider": provider, "model": model, "base_url": base_url or p["base_url"],
         "api_key_env": p["key"] if key_env == "" else key_env, "context_length": 32768 if provider in ("ollama", "llamacpp")
         else 128000, "native_tools": True, "thinking": "none", "vision": provider != "ollama",
         "max_tokens": 8192, "enabled": True}
    if provider == "anthropic":
        e.update(thinking="separate_field", thinking_in_history=True, temperature=None, max_tokens=16000)
    return e


def write_models(home: str, entry: dict) -> str:
    """The home's models.yaml: the chosen model as default. An existing file is kept as models.yaml.bak."""
    path = os.path.join(home, "models.yaml")
    try:
        doc = yaml.safe_load(read_text(path))
    except (FileNotFoundError, yaml.YAMLError):
        doc = {}
    if not isinstance(doc, dict) or not isinstance(doc.get("models"), dict):
        doc = {"models": {}}
    doc["default"] = "main"
    doc["models"]["main"] = entry
    _write(path, "# Written by `harness setup`. Add more models under models: (see the engine's models.yaml).\n"
           + yaml.safe_dump(doc, sort_keys=False))
    return path


def _private_write(path: str, text: str) -> None:
    import tempfile
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save_key(home: str, name: str, value: str) -> None:
    path = os.path.join(home, ".env")
    lines = [ln for ln in (read_text(path).splitlines() if os.path.exists(path) else [])
             if not ln.startswith(name + "=")]
    _private_write(path, "\n".join([*lines, f"{name}={value}"]) + "\n")


def load_keys(home: str) -> None:
    """Put <home>/.env into the environment (values already set win). Called at start-up."""
    path = os.path.join(home, ".env")
    if not os.path.exists(path):
        return
    for ln in read_text(path).splitlines():
        k, sep, v = ln.strip().partition("=")
        if sep and k and not k.startswith("#"):
            os.environ.setdefault(k.strip(), v.strip().strip('"'))


# ---- context ----------------------------------------------------------------------------------------------

def add_context(home: str, about: str = "", style: str = "", folder: str = "") -> list[str]:
    done = []
    if about:
        with open(os.path.join(home, "USER.md"), "a", encoding="utf-8") as f:
            f.write(f"\n## From setup\n{about}\n")
        done.append("USER.md")
    if style:
        with open(os.path.join(home, "SOUL.md"), "a", encoding="utf-8") as f:
            f.write(f"\n## From setup\n{style}\n")
        done.append("SOUL.md")
    if folder:
        with open(os.path.join(home, "workspace.txt"), "w", encoding="utf-8") as f:
            f.write(os.path.abspath(os.path.expanduser(folder)) + "\n")
        done.append("workspace.txt")
    return done


def workspace_for(home: str) -> str | None:
    p = os.path.join(home, "workspace.txt")
    return open(p, encoding="utf-8").read().strip() or None if os.path.exists(p) else None


# ---- the wizard -------------------------------------------------------------------------------------------

PLACES = (                                       # what the first question offers: words, provider, server, key, model
    ("On this PC: free and private, downloads a model once", "ollama", None, None, None),
    ("OpenRouter: hundreds of models with one key (openrouter.ai/keys)", "openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "openrouter/auto"),
    ("OpenAI (platform.openai.com/api-keys)", "openai", None, None, "gpt-5"),
    ("Anthropic (console.anthropic.com)", "anthropic", None, None, "claude-opus-5-6"),
    ("My own server: LM Studio, llama.cpp, vLLM ...", "openai", "http://localhost:1234/v1", None, "local"),
)


NO_MODEL = "none-yet"                            # a home without a model of its own


def _apps() -> list[str]:
    """Claude Code and Codex on this computer, by name: with one of them there is nothing to download and no key to fetch."""
    from .helper_apps import program
    return [name for app, name in (("claude", "Claude Code"), ("codex", "Codex")) if program(app)]


def no_model(home: str) -> bool:
    """Whether this home has no model of its own (yet)."""
    try:
        doc = yaml.safe_load(read_text(os.path.join(home, "models.yaml")))
        return doc["models"][doc["default"]]["model"] == NO_MODEL
    except (OSError, LookupError, TypeError, yaml.YAMLError):
        return False


def only_apps(home: str) -> bool:
    """Whether the apps are all there is to talk to."""
    return no_model(home) and bool(_apps())


def _ollama() -> str | None:
    """The program, also right after its installer ran, when this window's PATH doesn't have it yet."""
    new = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
    return shutil.which("ollama") or (new if os.name == "nt" and os.path.isfile(new) else None)


def _up(start: bool = True) -> bool:
    """Whether Ollama answers; started when it is installed and doesn't."""
    for i in range(20):
        try:
            return httpx.get(PROVIDERS["ollama"]["base_url"], timeout=2).status_code == 200
        except httpx.HTTPError:
            exe = _ollama()
            if not start or not exe:
                return False
            if i == 0:
                subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 **({"creationflags": 0x08000008} if os.name == "nt" else {"start_new_session": True}))      # no window, lives on
            time.sleep(1)
    return False


def _local_model(home: str, q, yes, say) -> tuple[str, str, str, object]:
    """(provider, model, address, get) of the model on this PC: one that is there, or the best that fits. `get()` fetches it and
    sets it up; the other questions come before that, so nobody sits through gigabytes to be asked the next one."""
    old = [("ollama", m, PROVIDERS["ollama"]["base_url"]) for m in (ollama_models() if yes or not _ollama() or _up() else [])]
    here = [("llamacpp", n, engine.address(home)) for n in engine.names(home)] + old
    if yes:
        return *(here[0] if here else ("llamacpp", NO_MODEL, engine.address(home))), None
    pc = pick.look()
    say(f"\nThis PC: {pc.words()}\nLooking up the best models for it ... (public lists; nothing about your PC is sent)")
    fit = [p for p in pick.Live().best(pc) if p.name not in engine.names(home)]
    if not here and not fit:
        say("No model could be found for this PC (or there is no network). A service with a key works everywhere: `vaultone setup`, then 2.")
        return "llamacpp", NO_MODEL, engine.address(home), None
    n = _choose(q, say, "Which model?", [f"{p.label}: {p.words()}" for p in fit] + [f"{m}: already here" for _, m, _ in here])
    model = here[n - len(fit)][1] if n >= len(fit) else fit[n].name
    if n >= len(fit) and here[n - len(fit)][0] == "ollama":
        return *here[n - len(fit)], None

    def get() -> bool:
        try:
            engine.install(home, "nvidia" if "nvidia" in pc.gpu.lower() else "other" if pc.vram else "", say)
            if n < len(fit):
                engine.add(home, fit[n], say)
            return True
        except (OSError, httpx.HTTPError, zipfile.BadZipFile, tarfile.TarError) as e:
            say(f"The download stopped ({str(e)[:160]}). Run `vaultone setup` again: it goes on where it was.")
            return False
    return "llamacpp", model, engine.address(home), get


def _ask_key(home: str, provider: str, base_url: str, opts: dict, yes, ask) -> str | None:
    """The environment variable holding the API key, saving a key typed in now; None for a local server."""
    key_env = opts.get("key_env") or PROVIDERS[provider]["key"]
    if key_env and not opts.get("key_env"):
        server = httpx.URL(base_url)
        if server.netloc != httpx.URL(PROVIDERS[provider]["base_url"]).netloc or server.scheme != "https":
            if not opts.get("api_key") and (yes or _is_local(base_url)):
                return None
            key_env = "API_KEY_" + re.sub(r"[^A-Z0-9]", "_", server.host.upper())
    if key_env and (opts.get("api_key") or not os.environ.get(key_env)):
        key = opts.get("api_key") or ("" if yes else (getpass.getpass if ask is input else ask)(f"Paste your API key (hidden; only saved on this PC, in {home}/.env): ").strip())
        os.environ.update({key_env: key} if key else {})
        if key:
            save_key(home, key_env, key)
    return key_env


def answers(home: str) -> str:
    """Asks the chosen model one thing. "" when it answers, else what is wrong, for a person."""
    from .models.client import Registry
    try:
        reg = Registry.load(os.path.join(home, "models.yaml"))
        for m in reg.models.values():
            m.max_tokens = 300                              # enough to see that it lives; a small one can think in circles
        said = reg.client().complete([{"role": "user", "content": "Reply with one word: ready"}])
        if said.text or said.thinking or said.cut:
            return ""
        raise RuntimeError(said.error or "it sent an empty answer")
    except Exception as e:                                  # whatever a server can do wrong
        text = str(e)
        for sign, plain in (("401", "the API key was not accepted"), ("402", "the account has no credit"), ("404", "the server doesn't know this model"), ("429", "the account is over its limit or has no credit"),
                            ("onnect", "nothing answers at that address; is the server running?")):
            if sign in text:
                return f"{plain} ({text[:140]})"
        return text[:200]


def phone(home: str, q, say, ask=input) -> None:
    """Question 4: how to reach it from the phone."""
    n = _choose(q, say, "\n4. Reach it from your phone?", [
        "Not now", "The app: everything, private between your own devices (Tailscale, 5 minutes)",
        "Telegram: chat and approvals in an app you have (2 minutes; your messages pass through Telegram)", "Both"])
    if n in (1, 3):
        app_on_phone(q, say, home)
    if n in (2, 3):
        telegram(home, q, say, ask)


def app_on_phone(q, say, home=None, find=None) -> str | None:
    """The app over Tailscale: nothing is opened to the internet. The address to open, or None."""
    if find is None:
        from .gateway.security import tailscale_info as find
    while not (here := find())[0]:
        say("It goes over Tailscale, a free private network between your own devices:\n"
            "  1. Install Tailscale on this PC and on your phone: https://tailscale.com/download\n"
            "  2. Sign in on both with the same account.")
        if q("Press Enter when both are signed in, or s to skip").lower().startswith("s"):
            say("Later: `vaultone serve` shows the way again.")
            return None
    from .gateway.pair import show
    from .instructions import vaultone_home
    return show(home or vaultone_home(), say, lambda: here)


def telegram(home: str, q, say, ask=input, http: httpx.Client | None = None) -> str | None:
    """A bot of the user's own that only answers them. Whose chat it is comes from a message they send it, so nobody looks up an id."""
    say("\n  1. In Telegram, open @BotFather and send /newbot. Give it a name and a username.\n  2. It answers with a token like 123456:ABC...")
    token = (getpass.getpass if ask is input else ask)("Paste the token (it stays hidden; Enter to skip): ").strip()
    if not token:
        return None
    own, http = http is None, http or httpx.Client(timeout=40)

    def call(what: str, **params):
        r = http.get(f"https://api.telegram.org/bot{token}/{what}", params=params).json()
        if not r.get("ok"):
            raise ValueError(r.get("description") or "no answer")
        return r["result"]
    try:
        bot, offset = call("getMe")["username"], 0
        say(f"  3. Now open https://t.me/{bot} on your phone and send it any message.")
        while True:
            for u in call("getUpdates", timeout=30, offset=offset):
                offset = u["update_id"] + 1
                chat = (u.get("message") or {}).get("chat") or {}
                name = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or "no name"
                if chat.get("type") == "private" and q(f"A message from {name}. Is that you? (y/N)").lower().startswith("y"):
                    call("getUpdates", timeout=0, offset=offset)           # that message is done: the agent must not answer it later
                    path = os.path.join(home, "notify.json")
                    cfg = json.loads(read_text(path)) if os.path.isfile(path) else {}
                    if not isinstance(cfg, dict):
                        raise ValueError("notify.json must contain an object")
                    _private_write(path, json.dumps({**cfg, "telegram": {"bot_token": token, "chat_id": str(chat["id"])}}, indent=1))
                    say(f"Connected. While `vaultone serve` runs, write to @{bot}. It answers nobody but you.")
                    return bot
            if q("Nothing from you yet. Enter to look again, or s to skip").lower().startswith("s"):
                return None
    except (httpx.HTTPError, ValueError, KeyError) as e:       # an address in an httpx error would show the token
        say(f"Telegram didn't connect: {e if isinstance(e, ValueError) else type(e).__name__}. Run `vaultone setup` to try again.")
        return None
    finally:
        if own:
            http.close()


def _choose(q, say, title: str, options: list[str], default: int = 1) -> int:
    say(title + "\n" + "\n".join(f"  {i}  {o}" for i, o in enumerate(options, 1)))
    a = q("Number", str(default))
    return int(a) - 1 if a.isdigit() and 0 < int(a) <= len(options) else default - 1


FIRST = ("Use the folder-map skill to look through this folder, and write no map yet. Then tell me in a few plain lines what is in it, what is out of order "
         "(copies, old versions beside new ones, names that say nothing), and the one thing here you could do for me next. Change nothing.")


def glance(folder: str) -> str:
    """What stands out in a folder, in seconds and without any model: something to read while one is on its way."""
    look = Path(__file__).parent / "builtin_skills" / "folder-map" / "scripts" / "look.py"
    try:
        out = subprocess.run([sys.executable, str(look), folder], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    top, *parts = out.split("\n\n")
    count = next((line for line in top.splitlines() if re.search(r": \d+ files", line)), "")
    short = lambda line: line if len(line) < 110 else line[:106] + " ..."       # noqa: E731
    found = [p.strip().splitlines() for p in parts if p.startswith(("The same file", "Versions side", "Names that"))]
    return "\n".join([count] + [short(line) for title, *rows in found for line in [title, *rows[:3], *["  ..."] * (len(rows) > 3)]]) if count else ""


def first_job(q, say, cloud: str = "") -> tuple[str, str] | None:
    """(folder, what to say) for a first result right after setup: an empty prompt is where new people stop."""
    if _choose(q, say, "\nWhat should it do first?", ["Look through a folder of yours: what is in it, what is out of order. It changes nothing", "Nothing yet, I'll type"]):
        return None
    if cloud:
        say(f"The names of your files and some of their text go to {cloud} for this.")
    here = next((str(p) for p in (Path.home() / "Documents", Path.home() / "OneDrive" / "Documents") if p.is_dir()), "")
    for _ in range(3):
        said = q("Which folder?", here).strip()
        if len(said) >= 2 and said[0] == said[-1] and said[0] in "\"'":
            said = said[1:-1]
        try:
            path = Path(said).expanduser()
        except RuntimeError:
            say(f"There is no folder {said}.")
            continue
        if said and path.is_dir():
            folder = str(path.resolve())
            if seen := glance(folder):
                say(f"\nAt first glance, before any AI has looked:\n{seen}")
            return folder, FIRST
        say(f"There is no folder {said}." if said else "Type or paste its path.")
    return None


def setup(home: str, opts: dict, ask=input, say=print) -> int:
    """With opts["first"] (the very first start) only the three questions; opts["job"] is then what to begin with."""
    yes = opts.get("yes")

    def q(prompt: str, default: str = "") -> str:
        if yes:
            return default
        a = ask(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
        return a or default

    provider, url, key, model, get, job = opts.get("provider"), None, None, None, None, None
    if provider and provider not in PROVIDERS:
        say(f"unknown provider {provider!r}; one of {', '.join(PROVIDERS)}")
        return 2
    init_home(home)
    apps = [] if yes or provider else _apps()
    if apps:
        names = " and ".join(apps)
        where = _choose(q, say, "1. What should answer you?", [f"{names}, which you already have: on your own subscription, no key, no download",
                                                              "A model on this PC, or a service with a key"])
        if where == 0:
            path = os.path.join(home, "DELEGATION.md")
            if not os.path.exists(os.path.join(home, "models.yaml")):             # a model that is there stays
                _write(path, preset(Path(path).read_text(encoding="utf-8"), "cautious"))
                write_models(home, model_entry("llamacpp", NO_MODEL, engine.address(home), None))
            opts["app"] = True
            say(f"\nReady. In the app: open {apps[0].split()[0]}, pick a project, and write what you want.\n"
                "Next time: `vaultone app`. A model of your own beside it: `vaultone setup`.\n")
            return 0
    if not provider:
        ready = next((i for i, p in enumerate(PLACES, 1) if (k := p[3] or (PROVIDERS[p[1]]["key"] if i < 5 else None)) and os.environ.get(k)), 1)
        _, provider, url, key, model = PLACES[0 if yes else _choose(q, say, "1. Where should the AI run?", [p[0] for p in PLACES], ready)]
        if not yes and url and "localhost" in url and (found := pick.servers()):
            what, url, model = found[0]
            say(f"Found {what} running here.")
    base_url = opts.get("base_url") or (q("Server address", url) if url and "localhost" in url else url) or PROVIDERS[provider]["base_url"]
    try:
        server = httpx.URL(base_url)
        if server.scheme not in ("http", "https") or not server.host or (server.port or 0) > 65535:
            raise httpx.InvalidURL("invalid address")
    except httpx.InvalidURL:
        say("Enter a server address like http://localhost:1234/v1.")
        return 2
    keep_model = yes and not any(opts.get(k) for k in ("provider", "model", "base_url", "key_env", "api_key")) and os.path.isfile(os.path.join(home, "models.yaml"))
    if provider == "ollama" and not opts.get("model") and not keep_model:
        provider, model, base_url, get = _local_model(home, q, yes, say)
        if model == NO_MODEL and not yes:
            return 1
    elif provider == "ollama":
        model = opts.get("model")
    else:
        model = opts.get("model") or q("Model (Enter is fine)", model or next((p[4] for p in PLACES if p[1] == provider and not p[2]), "local"))
    key_env = _ask_key(home, provider, base_url, {**opts, "key_env": opts.get("key_env") or key}, yes, ask)
    levels = list(PRESETS)
    level = opts.get("permissions") or ("cautious" if yes else levels[_choose(q, say, "\n2. How much may it do without asking you?", [
        "Careful: it asks before it changes anything", "Balanced: it may edit files in its folder and read the web",
        "Free: it asks for nothing, except what is always forbidden"])])
    about = opts.get("about") or q("\n3. What do you do, and what do you want help with? (Enter to skip)")
    if opts.get("first"):
        job = first_job(q, say, "" if _is_local(base_url) else httpx.URL(base_url).host)
    if get:
        say("\nThat was all. Now the model comes; you can leave this window alone" + (", and it starts on your folder when it is here.\n" if job else ".\n"))
        if get() is False:
            return 1
    path = os.path.join(home, "DELEGATION.md")
    if not yes or opts.get("permissions") or not os.path.isfile(os.path.join(home, "models.yaml")):
        _write(path, preset(Path(path).read_text(encoding="utf-8"), level))
    add_context(home, about, opts.get("style") or "", opts.get("folder") or "")
    if not keep_model:
        entry = model_entry(provider, model, base_url, key_env)
        if provider == "llamacpp":
            entry.update(vision=engine.sees(home, model), thinking="separate_field")
        write_models(home, entry)
    if not yes:
        if not opts.get("first"):
            phone(home, q, say, ask)
            bring.offer(home, q, say, quiet=True)
        if provider == "llamacpp" and not engine.running(home) and (gb := pick.taken()) > 4:
            say(f"\nOther programs hold {gb:.0f} GB of your graphics card now (another model, a game?). Close them, or this one will be many times slower.")
        say(f"\nTrying {model} ... (the first answer of a local model can take a minute)")
        wrong = answers(home)
        say("It answers. All set." if not wrong else f"Saved, but the model doesn't answer yet: {wrong}\nRun `vaultone setup` again to change it, or `vaultone doctor` for a check.")
        if opts.get("first"):
            opts["job"] = None if wrong else job
            say("\nLater: `vaultone serve` puts it on your phone, `vaultone bring` takes over what you have in other AI tools, `vaultone setup` changes any of this.\n")
            return 0
    say(f"\nChat:             vaultone\nIn a project:     vaultone <folder>\nOn your phone:    vaultone serve\nMake things:      vaultone media setup\nMore skills:      vaultone skills add owner/repo\nPlug in more:     vaultone bring\nYour rules:       the app (System, Your rules) or vaultone permissions\nChange anything:  vaultone setup, or the files in {home}")
    return 0
