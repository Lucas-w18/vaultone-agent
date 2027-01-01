"""File boundaries for cloud chats and the command launcher used by Claude's hook.

Claude's commands start this file by its path, where nothing of the package can be imported: such an import at the top
made every one of them fail (12-31)."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ENV = re.compile(r"\.env(?:[.:]|$)", re.I)


def _env(path):
    return any(ENV.match(p.rstrip(" ")) for p in path.parts)


def environment():
    # A deny list missed credentials with application-specific names. Keep login directories and runtimes.
    names = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR",
             "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
             "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "USERNAME", "USER", "LANG", "LC_ALL",
             "CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
             "SHELL", "TERM", "PSMODULEPATH", "PROCESSOR_ARCHITECTURE"}
    return {k: v for k, v in os.environ.items() if k.upper() in names}


def _under(path, roots):
    return any(path.is_relative_to(root) for root in roots)


def private(home):
    config = home / "cloud.json"
    data = json.loads(config.read_bytes()) if config.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("Expected an object in cloud.json.")
    return [home, *_paths(data.get("private", []), home)]


def _paths(names, root):
    if not isinstance(names, list) or not all(isinstance(p, str) and p.strip() for p in names):
        raise ValueError("Expected a list of paths.")
    return [(root / p).resolve() for p in names]


def selectable(path, blocked):
    return not (_env(path) or _under(path, blocked) or blocked[0].is_relative_to(path))


def validate(home, chat):
    project = Path(chat["folder"])
    blocked = private(home)
    if not project.is_absolute() or not project.is_dir() or project.resolve() != project:
        raise ValueError("Choose an existing project folder by its full path.")
    for name in ("see", "hide"):
        chat[name] = list(map(str, _paths(chat[name], project)))
    for path in [project, *map(Path, chat["see"])]:
        if not selectable(path, blocked):
            raise ValueError("That location is private.")
        if not path.exists():
            raise ValueError("Choose an existing file or folder.")
    if chat["permission"] not in ("ask", "edits", "full"):
        raise ValueError("Choose ask, edits or full.")
    brain = r"[^\x00-\x1f]{0,256}" if chat.get("acp") else r"[\w.-]{0,60}"
    if (type(chat.get("talk", False)) is not bool or not re.fullmatch(brain, chat.get("brain", ""))
            or not re.fullmatch(r"[\w.-]{0,60}", chat.get("pair", ""))):
        raise ValueError("talk is true or false, brain is a model's name, pair is a chat's id.")
    return blocked


def _inside(root, hidden):
    # Name-only walk. Neither the scanner nor a recursive search may follow a junction out.
    # The listing already says what is a link: asking the disk again for every file took 4 s before each message in a project of 112,000 files (12-31).
    hidden, todo = {os.path.normcase(p) for p in hidden}, [str(root)]
    while todo:
        try:
            with os.scandir(todo.pop()) as found:
                entries = list(found)
        except OSError:
            continue
        for e in entries:
            if ENV.match(e.name.rstrip(" ")) or e.is_symlink() or e.is_junction() or os.path.normcase(e.path) in hidden:
                yield Path(e.path)
            elif e.name != ".git" and e.is_dir(follow_symlinks=False):
                todo.append(e.path)


def room(home, chat):
    project, cwd = Path(chat["folder"]), Path(chat["cwd"])
    normalized = chat.copy()
    blocked = validate(home, normalized)
    if normalized["see"] != chat["see"]:
        raise ValueError("A shared path has been replaced with a link.")
    if not cwd.is_dir() or cwd.resolve() != cwd:
        raise ValueError("Missing or linked workspace.")

    def mapped(p):
        return cwd / p.relative_to(project) if p.is_relative_to(project) else p

    see = [mapped(Path(p)) for p in chat["see"]]
    if any(p.resolve() != p for p in see):
        raise ValueError("A shared path has been replaced with a link.")
    # Only this worktree is exposed under home. Denying its ancestor would deny the copy too.
    hide = {mapped(p) for p in [*blocked[1:], *map(Path, normalized["hide"])]}
    if not cwd.is_relative_to(home):
        hide.add(home)
    see = [root for root in see if not _under(root, hide)]
    for root in see:
        if root.is_dir():
            hide.update(_inside(root, hide))
    git = False
    for root in {cwd, *see}:
        if (root / ".git").exists() and any(p.is_relative_to(root) for p in hide):
            git = True
            hide.add(root / ".git")
    return dict(cwd=str(cwd), see=list(map(str, see)), hide=sorted(map(str, hide)), git=git,
                permission=chat["permission"], talk=chat.get("talk", False))


def check(policy, name, args):
    path = Path(policy["cwd"]) / args.get("path", ".")
    real = path.resolve()
    hidden = list(map(Path, policy["hide"]))
    if (_env(path) or _env(real) or _under(path, hidden) or _under(real, hidden)
            or not _under(real, policy["see"])):
        raise ValueError("outside the shared files or hidden")
    if name in ("glob", "grep") or (name == "read_file" and real.is_dir()):
        pattern = args.get("pattern", "") if name == "glob" else args.get("glob", "")
        if (Path(pattern).anchor or ".." in Path(pattern).parts or args.get("-L")
                or any(p.is_relative_to(real) for p in hidden)):
            raise ValueError("this folder holds hidden files: search a folder below it, or use a shell command, which sees only the shared files")
    return real


def instructions(policy):
    """What the folder says about itself (AGENTS.md, CLAUDE.md ...), from files this chat may see and nothing above the folder."""
    from .instructions import MAX_FILE_CHARS, Loaded, expand_imports, instruction_file_for, read_text
    path, loaded = instruction_file_for(policy["cwd"]), Loaded()
    try:
        if not path:
            return ""
        check(policy, "read_file", {"path": path})
        text = expand_imports(path, out=loaded) if Path(path).name == "CLAUDE.md" else read_text(path)
        for source in loaded.sources:
            check(policy, "read_file", {"path": source})
        return text[:MAX_FILE_CHARS]
    except (OSError, ValueError):
        return ""


def codex_docs(policy):
    from .instructions import FALLBACKS, instruction_file_for
    # Codex reads these files itself, outside the wall: one folder only, and none when the chat may not see its file.
    found = instruction_file_for(policy["cwd"])
    line = ["-c", "project_root_markers=[]", "-c", "project_doc_fallback_filenames=" + json.dumps(FALLBACKS)]
    return [*line, "-c", "project_doc_max_bytes=0"] if found and not instructions(policy) else line


def settings(policy, home):
    access = {":minimal": "read"}
    paths = [Path(sys.base_prefix), Path(sys.executable).parent]
    paths.extend(Path(p) for p in os.get_exec_path() if p and Path(p).is_absolute())
    for path in paths:
        path = path.resolve()
        if (path.is_dir() and selectable(path, [home]) and path != Path(path.anchor)
                and not _under(path, policy["hide"])):
            access[path.as_posix()] = "read"
    for name in (".gitconfig", ".config/git"):               # without the name in there no commit works
        if (path := Path.home() / name).exists():
            access[path.as_posix()] = "read"
    for key, mode in (("see", "write"), ("hide", "deny")):
        for path in policy[key]:
            access[Path(path).as_posix()] = mode
    table = ",".join(f'{json.dumps(k, ensure_ascii=False)}="{v}"' for k, v in access.items())
    return ["-c", "features.prefer_mxc=true", "-c", "permissions.room.filesystem={" + table + "}",
            "-c", "permissions.room.network={enabled=true}", "-c", 'default_permissions="room"']


def launcher():
    # Both shells must see plain words, even if the command contains quotes or pipes.
    def word(path):
        path = str(path)
        if os.name == "nt":
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            if ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf)):
                path = buf.value
        path = Path(path).as_posix()
        if not re.fullmatch(r"[\w./:~+-]+", path):
            raise ValueError("No shell-safe launcher path")
        return path
    return f"{word(sys.executable)} -I {word(__file__)}"


_held = set()                                   # what this program held back with these very settings; another version or folder is tested anew


def sandbox(codex, policy, home, folder):
    if not codex or codex.lower().endswith((".cmd", ".bat")):
        return []
    line = [codex, "sandbox", *settings(policy, home), "--"]
    key = (*line, os.path.getmtime(codex) if os.path.exists(codex) else 0, policy["cwd"])
    if key in _held:
        return line
    # A successful exit alone cannot tell us that this version enforces the deny list.
    test = folder / "probe"
    test.touch()
    script = "import sys\ntry: open(sys.argv[1],'rb')\nexcept OSError: print('denied')"
    try:
        launcher()
        out = subprocess.check_output([*line, getattr(sys, "_base_executable", sys.executable), "-I", "-c", script, str(test)],
                                      cwd=policy["cwd"], env=environment(), stderr=subprocess.DEVNULL, timeout=15)
        if out.strip() != b"denied":
            return []
        _held.add(key)
        return line
    except (ValueError, OSError, subprocess.SubprocessError):
        return []


def wrap(folder, tool, command):
    data = json.dumps([str(folder), tool, command]).encode()
    return launcher() + " " + base64.urlsafe_b64encode(data).decode()


def main(payload):
    folder, tool, command = json.loads(base64.urlsafe_b64decode(payload))
    line = json.loads((Path(folder) / "room.json").read_bytes())["sandbox"]
    if tool == "powershell":
        shell = [shutil.which("pwsh") or "powershell", "-NoProfile", "-Command"]
    else:
        shell = ["bash", "-c"]
    return subprocess.call([*line, *shell, command], env=environment())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
