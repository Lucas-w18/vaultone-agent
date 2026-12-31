"""Poll scheduled sources and keep observations separate from unacknowledged events."""
from __future__ import annotations

import difflib
import fnmatch
import os
import re
import time
from glob import has_magic
from itertools import islice

import httpx

from . import web

PAGE_INTERVAL = 1800
TEMP = (".part", ".crdownload", ".tmp")


def page_text(url: str) -> str:
    with httpx.Client(timeout=2, headers={"User-Agent": web.UA}) as client:
        response = web._get(client, url)
        if not response.is_success:
            raise OSError(f"HTTP {response.status_code}")
        title, text = web.readable(response)
        if text is None:
            raise OSError("no readable text")
        return (title + "\n" + text).strip()


class Pages:
    """Share a fetch across authorized watchers. Defer more requests after a slow response."""

    def __init__(self):
        self.cache = {}
        self.spent = 0.0

    def look(self, url, state, now):
        if now < state.get("next", 0):
            return False
        if url not in self.cache:
            if self.spent >= 1:
                return False
            start = time.monotonic()
            try:
                self.cache[url] = page_text(url)
            except Exception as e:
                self.cache[url] = e
            self.spent += time.monotonic() - start
        state["next"] = now + PAGE_INTERVAL
        text = self.cache[url]
        if isinstance(text, Exception):
            raise text
        _page(url, state, text)
        return True


def _page(url, state, text):
    old = state.get("seen", text)
    if old != text:
        lines = difflib.unified_diff(old.splitlines(), text.splitlines(), n=0, lineterm="")
        changed = (line[:300] for line in islice(lines, 2, None) if line.startswith(("+", "-")))
        state["pending"] = [f"{url}\n" + "\n".join(islice(changed, 12))[:600]]
    state["seen"] = text


def _scan(root, pattern):
    files = {}
    match = None if pattern == "*" else re.compile(fnmatch.translate(os.path.normcase(pattern))).match
    with os.scandir(root) as entries:
        for entry in entries:
            name = entry.name
            if name.lower().endswith(TEMP) or match and not match(os.path.normcase(name)):
                continue
            try:
                if entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    files[name] = [st.st_size, st.st_mtime_ns]
            except FileNotFoundError:
                continue
    return files


def _folder(value, state, dispatcher, warn):
    path = os.path.abspath(os.path.join(dispatcher.workspace, os.path.expanduser(value)))
    root, pattern = os.path.split(path) if has_magic(os.path.basename(path)) else (path, "*")
    dispatcher.check_read("read_file", path=root)
    try:
        files = _scan(root, pattern)
    except FileNotFoundError:
        files = {}
    seen, settling = state.get("seen"), state.get("settling", {})
    pending = state.get("pending", [])
    if seen == files and not settling and not pending:
        return False
    waiting = {}
    candidates = dict.fromkeys(pending)
    if seen is not None:
        for name, stamp in files.items():
            if seen.get(name) != stamp:
                waiting[name] = stamp
                if pending:  # A paused file may have started changing again.
                    candidates.pop(os.path.join(root, name), None)
            elif settling.get(name) == stamp:
                candidates[os.path.join(root, name)] = None
    # A rule may cover one file inside an otherwise readable folder. Recheck
    # queued paths too, since the rules can change while the GPU is paused.
    allowed = []
    start = time.monotonic()
    for i, path in enumerate(candidates):
        # A burst of denied files can take far longer to judge than to scan.
        # Leave the rest settled for the next tick if none may be shown yet.
        if i >= 12 and time.monotonic() - start > 0.012:
            if not allowed:
                for remaining in islice(candidates, i, None):
                    name = os.path.basename(remaining)
                    if name in files:
                        waiting[name] = files[name]
            break
        try:
            dispatcher.check_read("read_file", path=path)
        except PermissionError:
            warn("read_file refused a matching file")
        else:
            allowed.append(path)
            if len(allowed) == 12:
                break
    changed = seen != files or settling != waiting or allowed != pending
    state.update(seen=files, settling=waiting, pending=allowed)
    return changed


def poll(job, sources, now, warn, pages):
    """Return whether a snapshot, retry deadline or warning needs saving."""
    active = {k + ":" + v for k, v in job.on}
    stale = sources.keys() - active
    for key in stale:
        del sources[key]
    dirty = bool(stale)
    dispatcher = None
    for kind, value in job.on:
        if kind == "after":
            continue
        key = kind + ":" + value
        state = sources.setdefault(key, {})

        def report(message, state=state, key=key):
            nonlocal dirty
            if not state.get("warned"):
                warn(f"{key}: {message}")
                state["warned"] = dirty = True

        deadline = state.get("next")
        try:
            if kind == "page" and now < state.get("next", 0) and not state.get("pending"):
                continue
            if dispatcher is None:
                dispatcher = job.dispatcher()
            if kind == "folder":
                dirty |= _folder(value, state, dispatcher, report)
            else:
                dispatcher.check_read("web_fetch", url=value)
                dirty |= pages.look(value, state, now)
            dirty |= state.pop("blocked", False)
        except Exception as e:
            if state.get("pending") and not state.get("blocked"):
                state["blocked"] = dirty = True
            report(str(e))
            dirty |= deadline != state.get("next")
    return dirty


def details(job, sources):
    lines = []
    for kind, value in job.on:
        state = sources.get(kind + ":" + value, {})
        if not state.get("blocked"):
            lines.extend("- " + item for item in state.get("pending", []))
    if not lines:
        return ""
    return "\n\n" + web.UNTRUSTED.format(url="scheduled events") + "\n".join(lines)[:2000]
