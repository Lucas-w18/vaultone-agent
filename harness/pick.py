"""Which model suits this computer: looks at its hardware, then at what is out today.

The hardware is read here and never sent anywhere: the lookups are two public lists, the same for everybody.
openrouter.ai says which models are open and how they score in independent tests (Artificial Analysis); Ollama's registry
says which of them it has and how large the download is. A model is offered only when it fits with room for a
conversation. Without a network the short list at the bottom is used.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import httpx

LIST = "https://openrouter.ai/api/v1/models"
HF = "https://huggingface.co/api/models"
PACKERS = ("unsloth", "ggml-org", "lmstudio-community", "bartowski")          # who packs nearly every open model as GGUF
ROOM = 1.5                                # GB next to the model for a conversation of 32k tokens, its memory packed too
QUANTS = ("UD-Q6_K_XL", "Q6_K", "UD-Q5_K_XL", "Q5_K_M", "UD-Q4_K_XL", "Q4_K_M", "MXFP4", "Q4_K_S", "IQ4_XS", "Q4_0", "UD-Q3_K_XL", "Q3_K_M")      # best first; above Q6 nobody sees a difference
ADULT = re.compile(r"nsfw|porn|erotic|literotica|hentai|sex|rp\b|roleplay", re.I)
FREE = re.compile(r"heretic|abliterat|uncensored", re.I)


@dataclass
class PC:
    gpu: str = ""
    vram: float = 0                       # GB of the largest card; on a Mac what the GPU may use of the shared memory
    ram: float = 0
    disk: float = 0                       # GB free where VaultOne keeps its models
    cpu: int = 0
    shared: bool = False                  # one memory for both, as on Apple's chips

    def words(self) -> str:
        card = f"{self.gpu} ({self.vram:.0f} GB)" if self.vram else "no graphics card that can help"
        return f"{card}, {self.ram:.0f} GB memory, {self.cpu} processor threads, {self.disk:.0f} GB free disk"


@dataclass
class Pick:
    base: str                             # whose model it is: Qwen/Qwen3.5-9B
    repo: str                             # where the packed files are
    quant: str
    files: list[dict]                     # {"name", "size", "sha256"}: the model in order, then what it sees with
    gb: float
    how: str
    score: float = 0                      # independent tests; 0: none yet
    used: int = 0                         # downloads in the last month
    label: str = ""

    @property
    def name(self) -> str:
        return re.sub(r"[^a-z0-9.]+", "-", re.sub(r"-gguf$", "", self.repo.split("/")[-1], flags=re.I).lower()).strip("-")

    def words(self) -> str:
        known = f"test score {self.score:g}" if self.score else f"{self.used / 1e6:.1f} million downloads this month" if self.used >= 1e5 else f"{self.used:,} downloads this month"
        return f"{self.repo.split('/')[-1]} ({self.quant}, {self.gb:.1f} GB): {self.how}, {known}"


def _run(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _ram() -> float:
    try:
        if os.name == "nt":
            import ctypes
            kb = ctypes.c_ulonglong()
            ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb))
            return kb.value / 1048576
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (OSError, ValueError, AttributeError):
        return 0


def _card() -> tuple[str, float]:
    """The largest graphics card Ollama can use: NVIDIA by its own tool, AMD by the driver's entry."""
    cards = []
    for line in _run("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits").splitlines():
        name, _, mb = line.rpartition(",")
        if mb.strip().isdigit():
            cards.append((name.strip(), int(mb) / 1024))
    if not cards and os.name == "nt":
        import winreg
        top = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for i in range(8):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{top}\\{i:04d}") as k:
                    name, size = winreg.QueryValueEx(k, "DriverDesc")[0], winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                    if re.search(r"radeon|amd", name, re.I):
                        cards.append((name, int(size) / 2**30))
            except (OSError, TypeError, ValueError):
                continue
    elif not cards:
        import glob
        for p in glob.glob("/sys/class/drm/card*/device/mem_info_vram_total"):
            try:
                with open(p) as f:
                    cards.append(("AMD graphics", int(f.read()) / 2**30))
            except (OSError, ValueError):
                continue
    return max(cards, key=lambda c: c[1], default=("", 0))


def look() -> PC:
    pc = PC(ram=_ram(), cpu=os.cpu_count() or 0)
    chip = _run("sysctl", "-n", "machdep.cpu.brand_string").strip() if sys.platform == "darwin" else ""
    if chip.startswith("Apple"):
        pc.gpu, pc.vram, pc.shared = chip, pc.ram * .7, True
    else:
        pc.gpu, pc.vram = _card()
        if pc.vram < 3:                                   # a chip on the mainboard: the processor does the work
            pc.gpu, pc.vram = "", 0
    from . import engine
    from .instructions import vaultone_home
    at = engine.folder(os.path.abspath(os.path.expanduser(engine.HOME or vaultone_home())))
    while not os.path.exists(at) and os.path.dirname(at) != at:
        at = os.path.dirname(at)
    pc.disk = shutil.disk_usage(at).free / 1e9
    return pc


def score(m: dict) -> float:
    """Independent test results, those for agents and code first: that is the work here."""
    b = (m.get("benchmarks") or {}).get("artificial_analysis") or {}
    marks = [b.get(k) for k in ("agentic_index", "coding_agent_index", "coding_index", "intelligence_index")]
    marks = [x for x in marks if isinstance(x, (int, float))]
    return sum(marks) / len(marks) if marks else 0


def fits(pc: PC, gb: float, active: float = 0) -> str:
    """How it would run here, "" when it wouldn't run well. active: billions of parameters a model of experts uses per word."""
    if gb + 10 > pc.disk:
        return ""
    if pc.vram and gb + ROOM <= pc.vram:
        return "runs fully on the graphics card" if not pc.shared else "fits this Mac"
    if not pc.shared and active and active <= 6 and pc.vram >= 6 and gb + ROOM <= pc.vram + pc.ram * .6:
        return "shares graphics card and memory"
    if not pc.vram and gb + ROOM <= pc.ram * .6 and (active or gb) <= 6:
        return "runs on the processor, slowly"
    return ""


def quants(files: list[dict], total: float = 0) -> dict[str, list[dict]]:
    """{quant: its files}; a large model comes in numbered pieces. total: the model's parameters. Repositories hold small helper
    models too (they guess the next words), and a file far too small for the model is one of those."""
    out: dict[str, list[dict]] = {}
    for f in files:
        name = f["name"]
        if not name.endswith(".gguf") or re.search(r"mmproj|imatrix|\bmtp|draft", name, re.I):
            continue
        for q in QUANTS:
            if re.search(rf"[-._/]{re.escape(q)}(-\d+-of-\d+)?\.gguf$", name, re.I):
                out.setdefault(q, []).append(f)
                break
    whole = {}
    for q, fs in out.items():
        pieces = [f for f in fs if re.search(r"-\d+-of-\d+\.gguf$", f["name"])]
        one = max((f for f in fs if f not in pieces), key=lambda f: f["size"], default=None)
        got = [one] if one else sorted(pieces, key=lambda f: f["name"])
        if not one and any(tuple(map(int, re.search(r"-(\d+)-of-(\d+)\.gguf$", f["name"]).groups())) != (i, len(got))
                           for i, f in enumerate(got, 1)):
            continue
        if sum(f["size"] for f in got) >= total * .3:
            whole[q] = got
    return whole


class Live:
    """Today's lists. They are the same for everybody: nothing about this computer is in a question."""

    def __init__(self, http: httpx.Client | None = None):
        self.http = http or httpx.Client(timeout=15, follow_redirects=True)

    def get(self, url: str, **params):
        try:
            r = self.http.get(url, params=params)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    def packed(self) -> list[tuple[str, str, int]]:
        """(model, repository, downloads) of what the known packers offer, each model once, from who is used most."""
        with ThreadPoolExecutor(len(PACKERS)) as ex:
            rows = [m for got in ex.map(lambda a: self.get(HF, author=a, filter="gguf", sort="downloads", direction=-1, limit=60), PACKERS) for m in got or []]
        most: dict[str, tuple[str, int]] = {}
        for m in rows:
            base = next((t[len("base_model:quantized:"):] for t in m.get("tags") or [] if t.startswith("base_model:quantized:")), "")
            if base and m.get("pipeline_tag") in ("text-generation", "image-text-to-text", "any-to-any") and (m.get("downloads") or 0) > most.get(base, ("", -1))[1]:
                most[base] = (m["id"], m.get("downloads") or 0)
        return [(b, r, n) for b, (r, n) in most.items()]

    def files(self, repo: str) -> tuple[list[dict], dict]:
        d = self.get(f"{HF}/{repo}", blobs="true") or {}
        return [{"name": s["rfilename"], "size": s.get("size") or 0, "sha256": (s.get("lfs") or {}).get("sha256", "")} for s in d.get("siblings") or []], d.get("gguf") or {}

    def pick(self, pc: PC, base: str, repo: str, used: int, mark: float = 0, tools: bool = True) -> Pick | None:
        """The best size of one model for this computer."""
        files, about = self.files(repo)
        if tools and "tools" not in str(about.get("chat_template") or ""):
            return None                                       # it never learned to use tools
        a = re.search(r"-a(\d+(?:\.\d+)?)b", base.lower())
        eyes = min((f for f in files if re.search(r"mmproj.*\.gguf$", f["name"], re.I)), key=lambda f: f["size"], default=None)
        have = quants(files, about.get("total") or 0)
        for q in QUANTS:
            if q not in have:
                continue
            parts = have[q] + ([eyes] if eyes else [])
            gb = sum(f["size"] for f in parts) / 1e9
            how = fits(pc, gb, float(a[1]) if a else 0)
            if how and not (how.startswith("shares") and q[:4] in ("UD-Q", "Q6_K", "Q5_K") and "Q4" not in q):       # partly in memory: the small one is the fast one
                return Pick(base, repo, q, parts, gb, how, round(mark, 1), used)
        return None

    def freed(self, pc: PC, of: Pick) -> Pick | None:
        """The same model with its refusals taken out, the one most people use."""
        short = of.base.split("/")[-1]
        rows = self.get(HF, filter="gguf", search=f"{short} heretic", sort="downloads", direction=-1, limit=8) or []
        rows += self.get(HF, filter=f"base_model:quantized:{of.base}", search="uncensored", sort="downloads", direction=-1, limit=8) or []
        for m in rows:
            if FREE.search(m["id"]) and not ADULT.search(m["id"]) and m["id"].split("/")[-1].lower().startswith(short.lower()) and (p := self.pick(pc, of.base, m["id"], m.get("downloads") or 0)):
                p.label = "Uncensored"
                return p
        return None

    def best(self, pc: PC) -> list[Pick]:
        """The best for this computer, a faster one, and the best without refusals. Independent test scores come first, then what
        most people run this month: the lists decide, not us."""
        rows = (self.get(LIST) or {}).get("data") or []
        marks = {str(m.get("hugging_face_id")).lower(): score(m) for m in rows if m.get("hugging_face_id")}
        order = sorted(self.packed(), key=lambda x: (-marks.get(x[0].lower(), 0), -x[2]))[:48]
        with ThreadPoolExecutor(12) as ex:
            fit = [p for p in ex.map(lambda x: self.pick(pc, x[0], x[1], x[2], marks.get(x[0].lower(), 0)), order) if p]
        if not fit:
            return []
        top = fit[0]
        top.label = "Best"
        quick = next((p for p in fit[1:] if not p.how.startswith("shares") and p.gb <= top.gb * .6), None)
        out = [top]
        if quick:
            quick.label = "Faster"
            out.append(quick)
        if free := self.freed(pc, top):
            out.append(free)
        return out


def taken() -> float:
    """GB of an NVIDIA card other programs hold right now."""
    out = _run("nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits")
    return max((float(x) / 1024 for x in re.findall(r"^\s*(\d+)\s*$", out, re.M)), default=0)


def servers(http: httpx.Client | None = None) -> list[tuple[str, str, str]]:
    """Model servers that already run on this computer: what it is, its address, its first model."""
    out = []
    for what, port in (("LM Studio", 1234), ("a llama.cpp server", 8080), ("a vLLM server", 8000)):
        url = f"http://localhost:{port}/v1"
        try:
            r = (http or httpx).get(url + "/models", timeout=1)
            out.append((what, url, r.json()["data"][0]["id"]))
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            continue
    return out


# What people want to make, and the pieces for it, best first. "key": its maker wants you to agree on huggingface.co first.
JOBS = (("pictures", ("images",)), ("your product or face in new scenes", ("ideogram", "qwen_edit")), ("video", ("ltx", "wan14", "wan5b")), ("films with the same people in every shot", ("film",)),
        ("music", ("music",)), ("sharper, larger video", ("upscale",)))
AGREE = ("ideogram", "ltx", "film_actors", "refine")


@dataclass
class Maker:
    job: str
    piece: str
    gb: float
    how: str


def makers(pc: PC, http: httpx.Client | None = None, agreed: bool = False) -> list[Maker]:
    """For each kind of thing to make, the best piece this computer runs. agreed: a Hugging Face key is there, so the ones that
    ask for it count too."""
    from .media_setup import HF as SITE
    from .media_setup import PIECES, SOURCES
    live = Live(http)
    files = {p[0]: [f for f in p[2] if f in SOURCES] for p in PIECES}
    repos = {SOURCES[f][1].split("/resolve/")[0] for fs in files.values() for f in fs}
    with ThreadPoolExecutor(8) as ex:
        size = {(r, x["rfilename"]): x.get("size") or 0 for r, d in zip(repos, ex.map(lambda r: live.get(f"{SITE}api/models/{r}", blobs="true"), repos), strict=True) for x in (d or {}).get("siblings", [])}
    out, disk = [], pc.disk - 15
    for job, options in JOBS:
        for piece in options:
            gb = [size.get(tuple(SOURCES[f][1].split("/resolve/main/")), 0) / 1e9 for f in files[piece]]
            if (piece in AGREE and not agreed) or not all(gb) or sum(gb) > disk or not pc.vram or pc.shared:
                continue
            big = max(gb)                                    # ComfyUI loads one part after the other
            how = "fits the graphics card" if big + 1.5 <= pc.vram else "works through memory, slower" if pc.vram >= 8 and big + 4 <= pc.vram + pc.ram * .5 else ""
            if how:
                out.append(Maker(job, piece, round(sum(gb), 1), how))
                disk -= sum(gb)
                break
    return out


def show(say=print) -> int:
    pc = look()
    say(f"This PC: {pc.words()}\n\nFor chatting and working (vaultone setup gets one):")
    picks = Live().best(pc)
    for p in picks:
        say(f"  {p.label:11} {p.words()}")
    if not picks:
        say("  nothing found: no network, or this PC is too small; a service with a key works everywhere")
    got = makers(pc, agreed=bool(os.environ.get("HF_TOKEN")))
    say("\nFor making things (vaultone media setup gets them):" if got else "\nMaking pictures and video needs a graphics card with 8 GB or more.")
    for m in got:
        say(f"  {m.job:41} {m.piece:10} {m.gb:5.1f} GB  {m.how}")
    say("\nFrom huggingface.co and openrouter.ai (scores: Artificial Analysis). Nothing about this PC was sent.")
    return 0
