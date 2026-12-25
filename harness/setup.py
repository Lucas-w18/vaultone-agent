"""`harness setup` and `harness permissions`: first-run setup and the permission rules, for anyone.

setup: makes the home (like init), picks the model (a local Ollama model, any OpenAI-compatible server or API,
or Anthropic), stores an API key in <home>/.env (the gate never lets an agent read it), sets how much the agent
may do on its own (a permission preset), and takes the user's own context: who they are, how the agent should
behave, and the folder it works in. Every question has a default and a flag, so `setup --yes` runs unattended.

permissions: shows DELEGATION.md, applies a preset, or moves one rule (`permissions set bash "git *" do`). The
user owns these rules: agents can never write them, the user can change them at any time.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import yaml

from .init import init_home

SECTIONS = ("Do", "Ask", "Never")
PRESETS = {
    # cautious: the template as shipped. balanced: edits inside the workspace and web reading run on their own.
    # autonomous: everything not in Never runs without asking (built-in protections still hold).
    "cautious": {},
    "balanced": {"write_file": "Do", "edit_file": "Do", "web_search": "Do", "web_fetch": "Do", "browse": "Do",
                 "todo_write": "Do", "memory_write": "Do", "state_update": "Do"},
    "autonomous": "*",
}
PROVIDERS = {
    "ollama": {"base_url": "http://localhost:11434", "key": None},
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


def set_rule(text: str, tool: str, glob: str, where: str) -> str:
    """Move one rule to a section, leaving every other line, comments included, where it is."""
    where = where.capitalize()
    if where not in SECTIONS:
        raise SystemExit(f"where must be do, ask or never, not {where!r}")
    same = {f"{tool}:{glob}"} | ({f"{tool}:*", f"{tool}:**"} if glob in ("*", "**") else set())
    lines = [ln for ln in text.splitlines()
             if not (ln.strip().startswith("-") and ln.strip()[1:].replace(" ", "") in same)]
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
    moves = PRESETS[name]
    for r in list(rules["Ask"]):
        tool = r[2:].split(":", 1)[0].strip()
        to = "Do" if moves == "*" else moves.get(tool) if isinstance(moves, dict) else None
        if to:
            rules["Ask"].remove(r)
            rules[to].append(r)
    return render(lines, rules)


def _write(path: str, text: str) -> None:
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def permissions(home: str, argv: list[str], say=print) -> int:
    path = os.path.join(home, "DELEGATION.md")
    if not os.path.exists(path):
        init_home(home)
    text = Path(path).read_text(encoding="utf-8")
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
         "api_key_env": p["key"] if key_env == "" else key_env, "context_length": 32768 if provider == "ollama"
         else 128000, "native_tools": True, "thinking": "none", "vision": provider != "ollama",
         "max_tokens": 8192, "enabled": True}
    if provider == "anthropic":
        e.update(thinking="separate_field", thinking_in_history=True, temperature=None, max_tokens=16000)
    return e


def write_models(home: str, entry: dict) -> str:
    """The home's models.yaml: the chosen model as default. An existing file is kept as models.yaml.bak."""
    path = os.path.join(home, "models.yaml")
    doc = {"default": "main", "models": {"main": entry}}
    _write(path, "# Written by `harness setup`. Add more models under models: (see the engine's models.yaml).\n"
           + yaml.safe_dump(doc, sort_keys=False))
    return path


def save_key(home: str, name: str, value: str) -> None:
    path = os.path.join(home, ".env")
    lines = [ln for ln in (Path(path).read_text(encoding="utf-8").splitlines() if os.path.exists(path) else [])
             if not ln.startswith(name + "=")]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join([*lines, f"{name}={value}"]) + "\n")


def load_keys(home: str) -> None:
    """Put <home>/.env into the environment (values already set win). Called at start-up."""
    path = os.path.join(home, ".env")
    if not os.path.exists(path):
        return
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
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

def _offer_pull(model: str, yes, q, say) -> None:
    if not shutil.which("ollama"):
        say("Ollama isn't installed: get it from https://ollama.com/download (Windows: winget install Ollama.Ollama),"
            f" then run: ollama pull {model}")
    elif not yes and not q(f"Download {model} now? (big models take a while) [Y/n]", "y").lower().startswith("n"):
        subprocess.run(["ollama", "pull", model])


def _ask_key(home: str, provider: str, base_url: str, opts: dict, yes, ask) -> str | None:
    """The environment variable holding the API key, saving a key typed in now; None for a local server."""
    key_env = opts.get("key_env") or PROVIDERS[provider]["key"]
    if provider == "openai" and base_url.startswith(("http://localhost", "http://127.")):
        key_env = opts.get("key_env")                    # a local OpenAI-compatible server needs no key
    if key_env and not os.environ.get(key_env):
        key = opts.get("api_key") or ("" if yes else ask(f"{key_env} (saved in {home}/.env, Enter to skip): ").strip())
        if key:
            save_key(home, key_env, key)
    return key_env


def setup(home: str, opts: dict, ask=input, say=print) -> int:
    yes = opts.get("yes")

    def q(prompt: str, default: str = "") -> str:
        if yes:
            return default
        a = ask(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
        return a or default

    init_home(home)
    say(f"Home: {home}")
    provider = opts.get("provider") or q("Model provider: ollama (local), openai (or any OpenAI-compatible API: "
                                         "OpenRouter, LM Studio, vLLM, llama.cpp), anthropic", "ollama")
    if provider not in PROVIDERS:
        say(f"unknown provider {provider!r}")
        return 2
    local = ollama_models() if provider == "ollama" else []
    if provider == "ollama" and not local and not opts.get("model"):
        say("Ollama has no models yet (or isn't running). Install it from https://ollama.com, then for example:\n"
            "  ollama pull qwen4:35b-a3b-q4_K_M      (36 GB, best)   or   ollama pull qwen4:8b   (smaller GPUs)")
    default_model = {"ollama": local[0] if local else "qwen4:35b-a3b-q4_K_M", "openai": "gpt-5",
                     "anthropic": "claude-opus-5-5"}[provider]
    if local:
        say("Installed: " + ", ".join(local))
    model = opts.get("model") or q("Model", default_model)
    if provider == "ollama" and model not in local and not any(m.split(":")[0] == model for m in local):
        _offer_pull(model, yes, q, say)
    base_url = opts.get("base_url") or q("Server URL", PROVIDERS[provider]["base_url"])
    key_env = _ask_key(home, provider, base_url, opts, yes, ask)
    say(f"Model: {write_models(home, model_entry(provider, model, base_url, key_env))}")
    level = opts.get("permissions") or q("How much may it do without asking? cautious (asks before any change), "
                                         "balanced (edits and web reading on its own), autonomous (asks for nothing "
                                         "outside its Never list)", "cautious")
    path = os.path.join(home, "DELEGATION.md")
    _write(path, preset(Path(path).read_text(encoding="utf-8"), level))
    say(f"Permissions: {level} -> {path}  (change any time: harness permissions)")
    done = add_context(home, opts.get("about") or q("About you, in a line or two (what you do, what you want help "
                                                     "with); Enter to skip", ""),
                       opts.get("style") or q("How should it work and talk? Enter to skip", ""),
                       opts.get("folder") or q("Folder it works in (your project); Enter for its own sandbox", ""))
    if done:
        say("Context saved: " + ", ".join(done))
    say("Done. Start chatting with: vaultone   (from a clone: run.cmd on Windows, ./run.sh elsewhere)")
    return 0
