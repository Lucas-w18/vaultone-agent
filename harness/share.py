"""Share one agent and its named, installed skills. Never extract an archive into the home."""
from __future__ import annotations

import os
import re
import stat
import zipfile
import zlib
from pathlib import Path

import yaml

from . import agents, skill_get, skills

LIMIT = 8 << 20
MAX_FILES = 256
KEY = re.compile(r"\b(?:sk-|gh[pousr]_|github_pat_|hf_|xox[abprs]-|tskey-|AIza|AKIA|ASIA)[\w-]{12,}"
                 r"|BEGIN [A-Z ]*PRIVATE KEY|(?i:bearer\s+[\w.-]{12,}|(?:api[_-]?key|token|password|secret)"
                 r"""["']?\s*[:=]\s*["']?[\w+/-]{12,}+(?![.(\[]))""")      # `token = os.environ["X"]` is no key
WARN = {"home path": r"(?:[\\/]users[\\/]|/home/|/root/|~[\\/])", "email": r"[\w.+-]@[\w.-]+\.\w+",
        "phone": r"(?<!\d)\+?(?:\d[ ().-]*){9,14}\d(?!\d)"}
RESOURCE = re.compile(r"(?:scripts|references|assets)/(?:[a-z0-9_-][a-z0-9_. -]*/){0,8}[a-z0-9_-][a-z0-9_. -]*", re.I | re.ASCII)
DEVICE = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)


def _scan(file, text):
    for i, line in enumerate(text.splitlines(), 1):
        if KEY.search(line):
            raise ValueError(f"{file} line {i}: possible key, refusing to share")
        for kind, pattern in WARN.items():
            if re.search(pattern, line, re.I):
                print(f"Warning: {file} line {i}: possible {kind}")


def _resource(rel):
    private = skills.SKIP_DIRS | {"id_rsa", "id_ed25519", "schedule_state.json"}
    return len(rel) <= 200 and RESOURCE.fullmatch(rel) and all(
        not DEVICE.fullmatch(p) and not p.endswith((" ", ".", ".env", ".pem", ".key"))
        and p.split(".")[0] not in private and p not in private for p in rel.lower().split("/"))


def _name(name):
    if not agents.NAME_RE.fullmatch(name) or DEVICE.fullmatch(name) or name == "readme":
        raise ValueError("invalid name")
    return name


def _markdown(data):
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    # YAML merges can multiply a tiny archive into an enormous mapping.
    if text.startswith("---"):
        front = text[3:].split("\n---", 1)[0]
        if len(front) > 65536 or any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(front)):
            raise ValueError("oversized front matter or YAML alias")
    return text


def _agent(path, text, importing):
    meta, body = agents._read_front(text)
    keep = {"description", "tools", "mode", "isolated", "every", "at", "on", True, "task"}
    clean = {k: v for k, v in meta.items() if k in keep}
    if True in clean:  # PyYAML reads the unquoted key on as True.
        clean.setdefault("on", clean.pop(True))
    if importing:
        clean["permissions"] = "ask"
        schedule = {k: clean.pop(k) for k in ("every", "at", "on", "task") if k in clean}
        if schedule:
            print("Schedule left out. Review before adding back:\n" + yaml.safe_dump(schedule))
    else:
        print("Left out: model, workspace, permissions, memory, built-ins, chats, notes, .env, workspace files and schedule state.")
        if extra := meta.keys() - keep - {"model", "workspace", "permissions", "memory"}:
            print("Other fields left out:", ", ".join(map(ascii, extra)))
    result = "---\n" + yaml.safe_dump(clean or {"mode": "agent"}) + "---\n" + body
    agent = agents.parse(str(path), text=result)
    words = set(re.findall(r"[\w-]+", "\n".join((agent.description, str(meta.get("task") or ""), agent.role))))
    return result, set() if agent.isolated else words


def _installed(home, wanted=None):
    """The skills this person put in, never a project's, learned or built-in ones. To share, only the `wanted` ones are looked at: a linked skill elsewhere is no obstacle."""
    dirs = skills.search_dirs(home, home)[3:]
    if wanted is None:
        return skills.discover(dirs).skills
    # Discovery resolves SKILL.md links, losing the original path before we can check it.
    dirs = dirs[:-1]
    for root, _ in dirs:
        for md in skills._skill_files(root):
            if Path(md).parent.name in wanted and (Path(md).resolve() != Path(md).absolute() or os.stat(md).st_nlink != 1):
                raise ValueError(f"{Path(md).parent.name} is a link to files somewhere else")
    return skills.discover(dirs).skills


def _file(path):
    if path.resolve() != path.absolute() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("expected a regular file without links")
    if path.stat().st_size > LIMIT:
        raise ValueError("file too large")
    return path.read_bytes()


def write(home, name):
    try:
        path = Path(home, "agents", _name(name) + ".md")
        if not os.path.lexists(path):
            raise ValueError(f"no agent is called {name}")
        raw = _markdown(_file(path))
        _scan(path.name, raw)
        text, words = _agent(path, raw, False)
        files = {"agents/" + path.name: text.encode()}
        size = len(files["agents/" + path.name])
        if size > LIMIT:
            raise ValueError("agent too large")
        installed = _installed(home, words) if words else {}
        for key, skill in installed.items():
            if key not in words:
                continue
            root = Path(skill.path)
            for rel in ["SKILL.md", *skill.resources()]:
                if rel != "SKILL.md" and not _resource(rel):
                    print(f"Left out {key}/{rel}: only scripts, references and assets travel")
                    continue
                data = _file(root / rel)
                size += len(data)
                if size > LIMIT or len(files) >= MAX_FILES:
                    raise ValueError("agent bundle too large")
                dest = f"skills/{_name(key)}/{rel}"
                _scan(dest, data.decode("utf-8", "replace"))
                if rel == "SKILL.md":
                    _markdown(data)
                files[dest] = data
        with zipfile.ZipFile(name + ".zip", "x") as z:
            for file, data in files.items():
                z.writestr(file, data)
        print(f"Wrote {name}.zip:", ", ".join(files))
        return 0
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as e:
        print("Cannot share:", "invalid YAML" if isinstance(e, yaml.YAMLError) else e)
        return 1


def _check(z):
    members = z.infolist()
    if len(members) > MAX_FILES or sum(m.file_size for m in members) > LIMIT:
        raise ValueError("archive too large")
    seen, names, agent = set(), set(), None
    for m in members:
        f = m.orig_filename
        if (f != m.filename or f.lower() in seen or stat.S_IFMT(m.external_attr >> 16) not in (0, stat.S_IFREG)
                or m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or m.flag_bits & 1):
            raise ValueError("invalid archive entry")
        seen.add(f.lower())
        if f.startswith("agents/") and f.endswith(".md") and not agent:
            agent = _name(f[7:-3])
        elif f.startswith("skills/"):
            name, _, rel = f[7:].partition("/")
            names.add(_name(name))
            if rel != "SKILL.md" and not _resource(rel):
                raise ValueError("invalid skill resource")
        else:
            raise ValueError("expected one agent and its skills")
        z.read(m)  # check headers, overlap and CRC before installing anything
    if not agent:
        raise ValueError("no agent")
    for name in names:
        meta, _ = skills.split_frontmatter(_markdown(z.read(f"skills/{name}/SKILL.md")))
        if meta.get("name") != name or skills.validate(meta, name)[0]:
            raise ValueError("invalid skill")
    return agent, names


def receive(home, file):
    try:
        if os.path.getsize(file) > LIMIT + (1 << 20):
            raise ValueError("archive too large")
        with zipfile.ZipFile(file) as z:
            name, names = _check(z)
            path = Path(home, "agents", name + ".md")
            text, words = _agent(path, _markdown(z.read("agents/" + path.name)), True)
            if names - words:
                raise ValueError("unexpected skills for this agent")
            have = _installed(home) if names else {}
            folders = [path.parent] + ([Path(skill_get.folder())] if names else [])
            if any(d.resolve() != d.absolute() for d in folders):
                raise ValueError("linked installation directory")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as out:
                out.write(text)
            may = agents.parse(str(path)).tools
            print(f"Added @{name}. It was written by somebody else: read {path} before you start it.")
            print("It may use: " + (", ".join(may) if may else "every tool") + ". What your own rules allow without asking, it does without asking; the rest it asks for.")
            for key in sorted(names):
                if key in have or os.path.lexists(Path(skill_get.folder(), key)):
                    print(f"Left existing skill {key} alone")
                else:
                    skill_get._put(z, f"skills/{key}/", key)
                    print(f"Added {key} (untrusted)")
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile, zlib.error, yaml.YAMLError) as e:
        print("Cannot bring:", "invalid YAML" if isinstance(e, yaml.YAMLError) else e)
        return 1
