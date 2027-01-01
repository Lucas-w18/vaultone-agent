"""Command line entry point: `harness [models|init|serve|wake] | [repl options]`."""
from __future__ import annotations

import argparse
import contextlib
import os
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from . import DEFAULTS_DIR


def _home(args) -> str:
    from .instructions import vaultone_home
    return os.path.realpath(os.path.expanduser(args.home or vaultone_home()))


def models_path(arg: str | None = None, home: str | None = None) -> str:
    """Same precedence as Project.at(): explicit > VAULTONE_MODELS > <home>/models.yaml > engine default."""
    from .instructions import vaultone_home
    home = os.path.realpath(os.path.expanduser(home or vaultone_home()))
    for p in (arg, os.environ.get("VAULTONE_MODELS"), os.path.join(home, "models.yaml"),
              os.path.join(os.getcwd(), "models.yaml"), os.path.join(DEFAULTS_DIR, "models.yaml")):
        if p and os.path.isfile(p):
            return p
    raise SystemExit("models.yaml not found: use --models or VAULTONE_MODELS, or reinstall vaultone")


def cmd_models(args) -> int:
    from .models import Registry, smoke
    if args.action == "best":
        from . import pick
        return pick.show()
    con = Console()
    reg = Registry.load(models_path(args.models, args.home))
    if args.action == "list":
        t = Table("name", "provider", "model", "native_tools", "thinking", "ctx", "enabled")
        for m in reg.models.values():
            t.add_row(m.name, m.provider, m.model, str(m.native_tools), m.thinking,
                      str(m.context_length), "yes" if m.enabled else "no")
        con.print(t)
        return 0
    if args.action == "trial" and (not args.only or args.only == (args.against or reg.default)):
        con.print("Which model is new? `vaultone models trial --only NAME`, a name from `vaultone models list` that is not the one in use")
        return 2
    names = [args.only] if args.only else [n for n, m in reg.models.items() if m.enabled]
    rows = []
    for n in names:
        con.print(f"[bold]testing {n}[/] …")
        from .models import ModelClient
        rows.append(smoke.run(ModelClient(reg.get(n))))
    t = Table("model", "provider", "native_tools", "thinking", "plain", "tool call", "recovery", "time (s)")
    mark = lambda r, k: ("[green]pass[/]" if r[k] else "[red]FAIL[/]") + f" {r[k + '_s']}s"
    for r in rows:
        t.add_row(r["model"], r["provider"], str(r["native_tools"]), r["thinking"],
                  mark(r, "plain"), mark(r, "tool"), mark(r, "recovery"), str(r["total_s"]))
    con.print(t)
    for r in rows:
        for k in ("plain", "tool", "recovery"):
            con.print(f"  {r['model']:<22} {k:<9} {r[k + '_note']}")
    disabled = [n for n, m in reg.models.items() if not m.enabled]
    if disabled and not args.only:
        con.print(f"[dim]skipped (disabled): {', '.join(disabled)}[/]")
    fit = all(r["plain"] and r["tool"] and r["recovery"] for r in rows)
    if args.action == "test" or not fit:                  # what can't call a tool needs no hour of tasks
        return 0 if fit else 1
    from . import evals
    from .evals import trial
    home, old = _home(args), args.against or reg.default
    out = trial.run(args.only, old, models_path(args.models, home), evals.load_tasks(), record=os.path.join(home, "evals", "results.jsonl"),
                    on_result=lambda r: con.print(f"  {'pass' if r.passed else 'FAIL'}  {r.task:<26} {r.seconds:>6.0f}s", highlight=False))
    con.print(f"{'Take' if out['take'] else 'Keep'} {args.only if out['take'] else old}: {out['why']}. Solved only by {args.only}: {', '.join(out['won']) or 'none'}. "
              f"Only by {old}: {', '.join(out['lost']) or 'none'}. {out['seconds'] / 60:.0f} minutes against {out['seconds_before'] / 60:.0f}.", highlight=False)
    return 0


SUITES = ("builtin", "swe", "swe-train", "swe-holdout", "all")


def _eval_tasks(args, home: str) -> list:
    """The tasks --suite and --tasks name: ours, SWE-bench's (all, train or holdout), or both."""
    from . import evals
    from .evals import swebench
    names = args.tasks.split(",") if args.tasks else None
    if args.suite == "builtin":
        try:
            return evals.load_tasks(names)
        except ValueError as e:
            raise SystemExit(str(e)) from None
    tasks = swebench.load(os.path.join(home, "evals", "swe"), {"swe-train": "train", "swe-holdout": "holdout"}.get(args.suite, ""))
    if not tasks:
        raise SystemExit("no SWE-bench tasks yet: run `vaultone eval --setup-swe 40` first")
    if args.suite == "all":
        tasks = evals.load_tasks() + tasks
    return [t for t in tasks if not names or t.name in names]


def cmd_eval(args) -> int:
    """Run the eval suite: real tasks in fresh homes, checked by hidden tests."""
    from . import evals
    from .models import Registry
    home = _home(args)
    if args.setup_swe:
        from .evals import swebench
        tasks = swebench.setup(os.path.join(home, "evals", "swe"), args.setup_swe,
                               say=lambda m: print(m, flush=True))
        print(f"{len(tasks)} SWE-bench tasks ready")
        return 0
    mp = models_path(args.models, home)
    model = args.model or Registry.load(mp).default
    tasks = _eval_tasks(args, home)[:args.limit]
    guidance = Path(args.guidance).read_text(encoding="utf-8") if args.guidance else ""
    con = Console()
    con.print(f"{len(tasks)} tasks on {model}" + (f" with {args.guidance}" if args.guidance else ""))

    def show(r):
        mark = "[green]pass[/]" if r.passed else "[red]FAIL[/]"
        con.print(f"  {mark}  {r.task:<26} {r.seconds:>6.0f}s  {'' if r.passed else r.why}", highlight=False)
    out = evals.run_suite(model, mp, tasks, guidance, record=os.path.join(home, "evals", "results.jsonl"),
                          label=args.label or "", on_result=show, review=args.review, lean=args.lean)
    con.print(f"{out['passed']}/{out['total']} passed ({out['score']:.0%}) in {out['seconds'] / 60:.1f} min")
    return int(args.at_least is not None and out["score"] * 100 < args.at_least)


def cmd_improve(args) -> int:
    """Rounds of self-improvement: propose new working rules, keep them only if the eval suite improves."""
    from . import improve
    from .models import Registry
    home = _home(args)
    if args.apply:
        print(improve.apply(home))
        return 0
    mp = models_path(args.models, home)
    reg = Registry.load(mp)
    model = args.model or reg.default
    proposer = reg.client(args.proposer or model)
    tasks, holdout = _eval_tasks(args, home), []
    if args.suite == "swe":
        tasks, holdout = ([t for t in tasks if t.row["split"] == s] for s in ("train", "holdout"))
    if args.evolve:
        try:
            row = improve.evolve(home, model, mp, proposer, tasks[:args.limit], args.evolve, holdout=holdout[:args.limit])
        except ModuleNotFoundError:
            raise SystemExit("--evolve needs GEPA: pip install gepa") from None
        print(row["why"])
        return 0
    for n in range(1, args.rounds + 1):
        print(f"── round {n} of {args.rounds}")
        row = improve.run_round(home, model, mp, proposer, tasks[:args.limit], holdout=holdout[:args.limit])
        print(row["why"])
    return 0


def cmd_word(args) -> int:
    """What's the word for ...? Plain words in, the trade's terms out."""
    from . import lexicon
    con, hits = Console(), lexicon.find(" ".join(args.words), 12)
    for g, n, see, use in hits:
        con.print(f"[bold]{n}[/]  [dim]{g}[/]\n  {see}\n  [dim]for {use}[/]", highlight=False)
    if not hits:
        con.print("Nothing fits. The book has:\n" + lexicon.menu(), markup=False, highlight=False)
    return 0


def cmd_scout(args) -> int:
    """Look at what is new at the frontier, once."""
    from . import scout
    try:
        print(scout.look(_home(args)) or "nothing new since last time")
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def cmd_doctor(args) -> int:
    from . import doctor
    home = _home(args)
    checks = doctor.run(home, models_path(args.models, home))
    con = Console()
    style = {doctor.OK: "[green]ok  [/]", doctor.WARN: "[yellow]warn[/]", doctor.FAIL: "[red]FAIL[/]"}
    for c in checks:
        con.print(f"{style[c.status]}  [bold]{c.name}[/]  {c.detail}")
        if c.fix:
            con.print(f"        [dim]fix: {c.fix}[/]")
    failed = sum(c.status == doctor.FAIL for c in checks)
    con.print(f"\n{failed} problem(s)" if failed else "\neverything needed is in place")
    return 1 if failed else 0


def cmd_pair(args) -> int:
    from .gateway.pair import show
    return 0 if show(_home(args)) else 1


def _open_app(home: str) -> bool:
    """The app in this computer's browser, logged in: nobody copies a token from a terminal to start. False when no gateway runs."""
    import webbrowser

    from .gateway import pair
    if not (link := pair.on_this_computer(home)):
        return False
    opened = webbrowser.open(link)
    print(f"VaultOne is open in your browser: {link.partition('#')[0]}" if opened else f"Open this on this computer within five minutes, it works once:\n{link}")
    return True


def _free(binds: list[str], port: int) -> bool:
    import socket
    for b in binds:
        with socket.socket(socket.AF_INET6 if ":" in b else socket.AF_INET) as s:
            try:
                s.bind((b, port))
            except OSError:
                return False
    return True


def cmd_serve(args) -> int:
    from .app import Project
    from .gateway.security import BindRefused, check_bind, load_or_create_token, rotate_token, tailscale_info
    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
    app = args.cmd == "app"
    if app and _open_app(project.home):
        return 0
    tok_path = project.gateway_token_path
    if args.rotate_token:
        rotate_token(tok_path)
        con.print(f"new token written to {tok_path}; every logged-in device must log in again")
    if args.show_token or args.rotate_token:
        con.print(load_or_create_token(tok_path)[0], markup=False, highlight=False)
        return 0
    names = list(args.allow_host or [])
    try:
        binds = [check_bind(b) for b in (args.bind or ["127.0.0.1"])]
        if not args.bind and not args.no_tailscale:
            ts_ip, ts_name = tailscale_info()
            if ts_ip:
                binds.append(ts_ip)
                names.append(ts_name or "")
            else:
                con.print("[yellow]Tailscale address not found: listening on 127.0.0.1 only[/]")
    except BindRefused as e:
        con.print(f"[red]{e}[/]")
        return 2
    port = args.port                             # another program, or the gateway of another home, can have it
    if not 1 <= port <= 65535:
        con.print("Choose a port between 1 and 65535.")
        return 2
    if app:
        port = next((p for p in range(port, min(port + 20, 65536)) if _free(binds, p)), port)
    if not _free(binds, port):
        con.print(f"[red]Port {port} is taken by another program, maybe a VaultOne that already runs.[/] Choose one: vaultone {args.cmd} --port {port + 1 if port < 65535 else 65534}")
        return 1
    gi = os.path.join(project.home, ".gitignore")
    if os.path.isdir(os.path.join(project.home, ".git")):
        txt = Path(gi).read_text(encoding="utf-8") if os.path.isfile(gi) else ""
        if "gateway_token" not in txt or "gateway_token.pair" not in txt:
            con.print(f"[yellow]warning: your home is a git repo; add gateway_token and gateway_token.pair/ to {gi}[/]")
    _check_sandbox(project, con)
    sch = _start_scheduled_agents(project, Console(quiet=True) if app else con)
    from .gateway.server import serve
    def ready():
        if _open_app(project.home):
            print("Keep this window open while you use it. Ctrl+C stops it.")
    return serve(project, port, binds, names, out=(lambda _: None) if app else lambda m: con.print(m, markup=False, highlight=False),
                 scheduler=sch, ready=ready if app else None)


def _check_sandbox(project, con) -> None:
    """With the OS sandbox on, name the agents whose folder it can't open: their bash would fail."""
    from . import sandbox
    from .models import ConfigError
    try:
        cfg = sandbox.load(project.home)
    except ConfigError as e:
        con.print(f"[yellow]{e}[/]")
        return
    if not cfg:
        return
    agents = [a for a in project.agents()[0].values() if a.workspace and not a.isolated and a.mode == "agent"
              and (a.tools is None or "bash" in a.tools)]
    shut = set(sandbox.closed(cfg, [project.workspace] + [a.workspace for a in agents]))
    names = [a.name for a in agents if a.workspace in shut] + (["default"] if project.workspace in shut else [])
    if names:
        con.print(f"[yellow]sandbox: {', '.join(names)} can't run commands in their folder yet. Run "
                  "scripts/sandbox-setup.ps1 again (it grants every agent's folder).[/]")


def _start_scheduled_agents(project, con):
    """The always-on gateway also runs scheduled agents (every/task), in a
    background thread, so one process is the whole persistent agent."""
    import threading

    from .gpu import paused
    from .scheduler import Scheduler, SchedulerBusy, load_prompt_jobs
    from .setup import no_model
    load = lambda: [] if no_model(project.home) else load_prompt_jobs(project)  # noqa: E731  (without a model each of them failed, again and again)
    # A typo in schedule.yaml stopped every agent until the next start. Once it is corrected, the next look takes it in.
    jobs = [] if no_model(project.home) else load_prompt_jobs(project, warn=lambda why: con.print(f"schedule.yaml is left out until it is corrected: {why}", style="yellow", markup=False))
    sch = Scheduler(jobs, os.path.join(project.home, "schedule_state.json"),
                    os.path.join(project.home, "schedule_log.jsonl"), reload=load,
                    paused=lambda: paused(project.home))
    show = lambda r: con.print(f"{r['ts']} {r['job']} {'ok' if r['ok'] else 'FAILED'} "   # noqa: E731
                               f"{r.get('result') or r.get('error', '')}"[:300], markup=False, highlight=False)

    started = threading.Event()
    active = False

    def ready():
        nonlocal active
        active = True
        started.set()

    def run():
        try:
            sch.run_forever(on_run=show, ready=ready)
        except SchedulerBusy:
            con.print("scheduled agents: another `vaultone wake` is running them")
        except OSError as e:
            con.print(f"scheduled agents stopped: {e}", markup=False)
        finally:
            started.set()
    threading.Thread(target=run, daemon=True, name="scheduler").start()
    started.wait()
    if not active:
        return None
    con.print("scheduled agents: " + (", ".join(f"{j.name} every {j.every:g}s" for j in jobs) or "none yet")
              + " (new schedules are picked up within a minute)")
    return sch


def cmd_run(args) -> int:
    """Headless: one agent turn on a task, then exit. For scripts, CI and tools that drive harnesses.
    Ask-rules are denied (nobody is there to approve) unless --yes; Never always holds."""
    import json

    from .app import Project
    from .checkpoints import checkpoint, review_request
    from .gpu import LongTurn
    from .sessions import Session
    project = Project.at(args.home, args.workspace, args.models)
    task = " ".join(args.task) if args.task and args.task != ["-"] else sys.stdin.read()
    if not task.strip():
        print("give a task: vaultone run \"...\"  (or - to read it from stdin)", file=sys.stderr)
        return 2
    skills = project.skills()
    try:
        client = project.client(args.model)
    except KeyError as e:
        print(e.args[0], file=sys.stderr)
        return 1
    denied: list[str] = []

    def approve(call, _reason):
        if not args.yes:
            denied.append(call.name)
        return bool(args.yes)
    d = project.dispatcher(skills, approve=approve)
    system = None
    if args.lean:
        from . import lean
        d.allowed_tools = tuple(t for t in lean.TOOLS if t != "view_image" or client.cfg.vision)
        system = lean.prompt(d.workspace)
        extra = Path(project.home, "AGENTS.md").read_text(encoding="utf-8") if args.guidance else ""
        system += f"\n\n{extra}" if extra else ""
    s = Session.create(project.sessions_dir, client.cfg.name, system or project.system_prompt(skills, "agent"))
    checkpoint(d.workspace, project.home, task)
    log = None
    if args.trajectory:
        from .atif import Recorder
        log = Recorder(args.trajectory, s.id, client.cfg.model, s.messages[0]["content"], task, client.cfg.think)

    def wait() -> None:                                 # it stood there for minutes without a word, and looked frozen
        from . import gpu
        now = gpu.using(None) or {}
        print(f"The graphics card is busy ({now.get('who') or 'another job'}). This starts by itself when it is free; Ctrl-C stops waiting.", file=sys.stderr, flush=True)
    # one graphics card, one lock, whatever home this run was given; a benchmark that already holds it says so
    with contextlib.nullcontext() if os.environ.get("VAULTONE_GPU_HELD") else LongTurn(None, on_wait=wait, who="vaultone run", doing=task[:80],
                                                                                                           soon=bool(os.environ.get("VAULTONE_GPU_SOON"))) as turn:
        client.activate()

        def between_steps(kind, data):
            if turn and kind == "thinking" and data["step"] > 1:
                turn.next_step(client)
            if log:
                log.event(kind, data)
        res = s.run_turn(client, d, task, step_cap=args.step_cap or (200 if args.lean else 40), handoff_path=project.handoff_path, on_event=between_steps,
                         review=(lambda: review_request(d.workspace, project.home)) if args.review else None)
    s.close(project.state_path, res)
    if args.json:
        # v: integrator contract version (docs/INTEGRATOR.md). Additive fields
        # are non-breaking; removing or renaming one is a major bump.
        print(json.dumps({"v": 1, "text": res.text, "stop_reason": res.stop_reason, "reason": res.reason,
                          "model": client.cfg.name, "workspace": d.workspace}, ensure_ascii=False))
    else:
        print(res.text or res.reason or "")
    if res.stop_reason == "error" and not args.models and not os.path.isfile(os.path.join(project.home, "models.yaml")):
        print("No model is set up yet. Run `vaultone setup`: it finds one that suits this computer, or takes your key.", file=sys.stderr)
    if denied:
        print(f"[{len(denied)} action(s) needed approval and were denied: {', '.join(sorted(set(denied)))}. "
              "Rerun with --yes, or allow them with `vaultone permissions`.]", file=sys.stderr)
    return 0 if res.stop_reason != "error" else 1




def cmd_wake(args) -> int:
    from .app import Project
    from .gpu import paused
    from .scheduler import Scheduler, SchedulerBusy, load_prompt_jobs
    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
    path = args.schedule or os.path.join(project.home, "schedule.yaml")
    for w in project.agents()[1]:
        con.print(f"[yellow]skipped {w}[/]")
    _check_sandbox(project, con)
    try:
        jobs = load_prompt_jobs(project, path)
    except ValueError as e:
        con.print(str(e), markup=False)
        return 2
    if not jobs:
        con.print(f"[red]nothing to run:[/] no {path} and no agent with every/task in {project.home}/agents")
        return 2
    sch = Scheduler(jobs, os.path.join(project.home, "schedule_state.json"),
                    os.path.join(project.home, "schedule_log.jsonl"), reload=lambda: load_prompt_jobs(project, path),
                    paused=lambda: paused(project.home))
    for j in jobs:
        con.print(f"  {j.name}: every {j.every:g}s")
    show = lambda r: con.print(f"{r['ts']} {r['job']} {'ok' if r['ok'] else 'FAILED'} {r['seconds']}s "
                               f"{r.get('result') or r.get('error', '')}", markup=False, highlight=False)
    try:
        sch.run_forever(on_run=show, once=args.once)
    except SchedulerBusy as e:
        con.print(f"[red]{e}[/]")
        return 2
    except KeyboardInterrupt:
        pass
    return 0


def _version() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("vaultone")
    except PackageNotFoundError:
        return "dev"


def cmd_init(args) -> int:
    from .init import init_home
    home = _home(args)
    con = Console()
    for rel, what in init_home(home):
        con.print(f"  {'[green]created[/]' if what == 'created' else '[dim]kept   [/]'} {rel}")
    con.print(f"home: {home}  — edit SOUL.md, USER.md, AGENTS.md and DELEGATION.md there.")
    return 0


def cmd_setup(args) -> int:
    from . import setup as su
    try:
        opts = {k: getattr(args, k) for k in ("provider", "model", "base_url", "key_env", "api_key", "permissions", "about", "style", "folder", "yes")}
        code = su.setup(_home(args), opts)
        return _app(args) if opts.get("app") else code
    except (EOFError, KeyboardInterrupt):
        print("\nStopped; run `vaultone setup` again when you like.")
        return 1


def cmd_permissions(args) -> int:
    from . import setup as su
    return su.permissions(_home(args), args.rest)


def cmd_report(args) -> int:
    from . import report
    home = _home(args)
    return report.show(home, models_path(args.models, home))


def cmd_lessons(args) -> int:
    from . import lessons
    from .app import Project
    home = _home(args)
    return lessons.write(Project.at(home, args.workspace, args.models), args.file or os.path.join(home, "lessons.jsonl"))


def cmd_bring(args) -> int:
    from . import bring
    if args.file:
        from . import share
        return share.receive(_home(args), args.file)
    return bring.offer(_home(args), lambda text: "" if args.yes else input(text + ": ").strip())


def cmd_share(args) -> int:
    from . import share
    return share.write(_home(args), args.name)


def cmd_skills(args) -> int:
    from . import skill_get
    if args.action == "add":
        return skill_get.add(args.repo or "", args.skill, args.all)
    from .app import Project
    if args.action == "trial":
        return _skill_trial(args, _home(args))
    return skill_get.show(Project.at(args.home, args.workspace).skills())


def _skill_trial(args, home: str) -> int:
    from .evals import trial
    from .models import Registry
    path = models_path(args.models, args.home)
    name, model = args.repo or "", args.model or Registry.load(path).default
    # A trial runs the skill's own tests as code, so only what this home already trusts gets that far; a path on the command line is no trust.
    from .app import Project
    found = {s.name: s for s in Project.at(args.home, args.workspace).skills().skills.values()}
    sk = found.get(name) or next((s for s in found.values() if name and os.path.realpath(s.path) == os.path.realpath(name)), None)
    if sk is None or not sk.trusted:
        print(f"{name or 'no skill named'}: " + ("downloaded, and a trial runs its code on this computer" if sk else "not among your skills (`vaultone skills`)")
              + f". Read it first, then move its folder to {os.path.join(home, 'skills')} and try again")
        return 2
    folder = sk.path
    try:
        out = trial.skill(folder, model, path, record=os.path.join(home, "evals", "results.jsonl"),
                          on_result=lambda r: print(f"  {'pass' if r.passed else 'FAIL'}  {r.task:<26} {r.seconds:>6.0f}s  {'' if r.passed else r.why[:110]}", flush=True))
    except (ValueError, OSError) as e:
        print(e)
        return 2
    trial.keep(folder, Registry.load(path).get(model).model, out)
    print(f"{model} on {out['tasks']} tasks: {out['with']} with {os.path.basename(folder)}, {out['without']} without, {out['seconds'] / 60:.0f} minutes against {out['seconds_before'] / 60:.0f}. "
          f"{'It earns its place' if out['take'] else 'It has not proved itself yet'} (luck alone: {out['luck']:.0%}).")
    return 0


def cmd_acp(args) -> int:
    from .acp import serve
    return serve(args)


def cmd_mcp(args) -> int:
    """MCP server: gated file and skill tools over stdio, for other MCP clients."""
    from .app import Project
    from .mcp_server import SAFE_TOOLS, build_dispatcher, serve_stdio
    tools = {t.strip() for t in args.tools.split(",") if t.strip()} if args.tools else SAFE_TOOLS
    if extra := sorted(tools - SAFE_TOOLS):
        print(f"not offered over MCP: {', '.join(extra)}; choose from {', '.join(sorted(SAFE_TOOLS))}", file=sys.stderr)
        return 2
    return serve_stdio(build_dispatcher(Project.at(args.home, args.workspace), args.yes, tools))


def cmd_media(args) -> int:
    from . import media, media_setup
    return media_setup.main(media.config(_home(args)), args.rest, home=_home(args))


def cmd_helper(args) -> int:
    from . import helper
    return helper.main(Path(_home(args)), Path(args.workspace or ".").expanduser().resolve(), args.action, args.id, args.app)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="vaultone", description="VaultOne: local agents under a permission gate. "
                                 "With no command, starts the chat; `vaultone <folder>` starts it there.")
    ap.add_argument("--version", action="version", version=f"vaultone {_version()}")
    ap.add_argument("--models", help="path to models.yaml")
    ap.add_argument("--home", help="private home (default: VAULTONE_HOME or ~/.vaultone)")
    ap.add_argument("--workspace", help="agent sandbox (default: <home>/workspace)")
    ap.add_argument("--model", help="the chat's model (default: the one in models.yaml)")
    ap.add_argument("--mode", choices=("agent", "chat"), default="agent", help="chat: no tools at all")
    ap.add_argument("--resume", metavar="ID", help="go on with a saved chat")
    ap.add_argument("-c", "--continue", dest="last", action="store_true", help="go on with this folder's last chat")
    ap.add_argument("--step-cap", type=int, default=100, help="most model steps in one turn of the chat")
    sub = ap.add_subparsers(dest="cmd")
    helper = sub.add_parser("helper", help='give Codex or Claude Code a task in a copy, or list | show ID | keep ID | drop ID')
    helper.add_argument("--with", dest="app", choices=("codex", "claude"), default="codex")
    helper.add_argument("action", metavar="TASK|list|show|keep|drop")
    helper.add_argument("id", nargs="?", metavar="ID")
    helper.add_argument("--workspace", default=argparse.SUPPRESS, help="Git project (default: current folder)")
    m = sub.add_parser("models", help="list or smoke-test registered models; `models best` finds what suits this computer, `models trial` puts a new one against yours")
    m.add_argument("action", choices=["list", "test", "best", "trial"])
    m.add_argument("--only", help="a single model (even if disabled)")
    m.add_argument("--against", help="trial: the model it has to beat (default: the default model)")
    sub.add_parser("init", help="create the private home from templates/ (never overwrites)")
    ev = sub.add_parser("eval", help="run the eval suite: real coding tasks in fresh homes, checked by hidden tests")
    ev.add_argument("--model", default=argparse.SUPPRESS, help="model name from models.yaml (default: the default model)")
    ev.add_argument("--tasks", help="comma-separated task names (default: all)")
    ev.add_argument("--suite", choices=SUITES, default="builtin", help="our tasks, or SWE-bench Verified's real "
                                                                       "Django and SymPy bugs")
    ev.add_argument("--limit", type=int, help="only the first N tasks")
    ev.add_argument("--setup-swe", type=int, metavar="N", help="download and prove N SWE-bench tasks (about 1 GB), then exit")
    ev.add_argument("--guidance", help="a file of extra instructions to test, put in each run's AGENTS.md")
    ev.add_argument("--review", action="store_true", help="run the agent with `run --review`")
    ev.add_argument("--lean", action="store_true", help="run the agent with `run --lean`")
    ev.add_argument("--label", help="a name for this run in evals/results.jsonl")
    ev.add_argument("--at-least", type=float, metavar="PERCENT", help="exit with 1 when fewer tasks pass: a build that checks your agent")
    im = sub.add_parser("improve", help="self-improvement: rewrite the agent's working rules, keep them only if "
                                        "the eval suite improves")
    im.add_argument("--model", default=argparse.SUPPRESS, help="the model the rules are for (default: the default model)")
    im.add_argument("--proposer", help="the model that writes new rules (default: the same model)")
    im.add_argument("--tasks", help="comma-separated task names (default: all)")
    im.add_argument("--suite", choices=("builtin", "swe"), default="builtin",
                    help="swe: learn from the SWE-bench train half, confirm on the holdout half")
    im.add_argument("--limit", type=int, help="only the first N tasks (of each half)")
    im.add_argument("--rounds", type=int, default=1)
    im.add_argument("--evolve", type=float, metavar="HOURS", help="search with GEPA for this long, from where the last "
                                                                  "search stopped, then judge its best rules")
    im.add_argument("--apply", action="store_true", help="write the kept rules into <home>/AGENTS.md and exit")
    wd = sub.add_parser("word", help="what's the word for ...? plain words in, the terms of film, 3D, design, music, agents out")
    wd.add_argument("words", nargs="+")
    sub.add_parser("clip", help="your own clips and one sentence become a vertical video (`vaultone clip -h`)")
    sub.add_parser("flight", help="your pictures become one endless camera flight (`vaultone flight -h`)")
    sub.add_parser("scout", help="what is new at the frontier: models and tools worth a test here (asks huggingface.co, github.com)")
    sub.add_parser("doctor", help="check models, servers, keys, permissions, agents, media, GPU and gateway")
    st = sub.add_parser("setup", help="first-run setup: model, API key, permissions, your context (asks; --yes for defaults)")
    for f in ("provider", "model", "base-url", "key-env", "api-key", "permissions", "about", "style", "folder"):
        st.add_argument(f"--{f}")
    st.add_argument("--yes", action="store_true", help="take every default, ask nothing")
    sub.add_parser("report", help="something is wrong? the facts to paste into an issue, without anything private")
    le = sub.add_parser("lessons", help="your own chats as training data, for a memory or a judge of your taste: one file, on this PC")
    le.add_argument("file", nargs="?", help="where to write it (default: <home>/lessons.jsonl)")
    sub.add_parser("share", help="write an agent and its skills to NAME.zip").add_argument("name")
    br = sub.add_parser("bring", help="import a shared agent or plug in other AI tools")
    br.add_argument("file", nargs="?", help="a shared agent zip")
    br.add_argument("--yes", action="store_true", help="take everything it finds")
    sk = sub.add_parser("skills", help="the skills it has; `skills add owner/repo` gets some from GitHub, `skills trial NAME` measures one against working without it")
    sk.add_argument("action", nargs="?", choices=["list", "add", "trial"], default="list")
    sk.add_argument("repo", nargs="?", help="owner/repo, owner/repo/folder or a github.com link; trial: the skill to measure, by name or folder")
    sk.add_argument("--model", default=argparse.SUPPRESS, help="trial: the model to try it with (default: the default model)")
    sk.add_argument("--skill", action="append", help="only this one (repeatable)")
    sk.add_argument("--all", action="store_true", help="every skill in the repository")
    pm = sub.add_parser("permissions", help="show or change what agents may do: show | preset NAME | set TOOL GLOB do|ask|never")
    pm.add_argument("rest", nargs="*")
    sub.add_parser("pair", help="show a QR code to connect a phone")
    for name, what in (("app", "open the app in your browser, logged in (starts it if it doesn't run)"), ("serve", "phone gateway: web UI on 127.0.0.1 + your Tailscale IP")):
        g = sub.add_parser(name, help=what)
        g.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
        g.add_argument("--bind", action="append", help="address to listen on (repeatable; loopback or Tailscale only)")
        g.add_argument("--no-tailscale", action="store_true", help="listen on 127.0.0.1 only")
        g.add_argument("--allow-host", action="append", help="extra Host name to accept (e.g. a MagicDNS name)")
        g.set_defaults(show_token=False, rotate_token=False)
    g.add_argument("--show-token", action="store_true", help="print the login token and exit")
    g.add_argument("--rotate-token", action="store_true", help="replace the token (logs out every device) and exit")
    md = sub.add_parser("media", help="pictures, video and music: `media setup` gets the best pieces for this computer; alone it shows what is installed")
    md.add_argument("rest", nargs="*", help="setup, or get <piece> ...")
    r = sub.add_parser("run", help="headless: do one task and exit (`run \"task\"`, `run -` reads stdin)")
    r.add_argument("task", nargs="*")
    r.add_argument("--model", default=argparse.SUPPRESS, help="model name from models.yaml")
    r.add_argument("--json", action="store_true", help="print one JSON result (docs/INTEGRATOR.md)")
    r.add_argument("--yes", action="store_true", help="approve every Ask rule (Never still refused)")
    r.add_argument("--step-cap", type=int, help="most steps (default: 40, with --lean 200)")
    r.add_argument("--lean", action="store_true", help="coding run with nobody to ask: six tools and a short prompt, without "
                                                       "memory, skills and other agents")
    r.add_argument("--guidance", action="store_true", help=argparse.SUPPRESS)      # evals: rules under test, in <home>/AGENTS.md
    r.add_argument("--trajectory", metavar="FILE", help="write the run as an ATIF trajectory, for Harbor, Terminal-Bench and "
                                                        "harness leaderboards")
    r.add_argument("--review", action="store_true", help="before it finishes, show the agent its own diff and have it "
                                                         "check the work against the task")
    w = sub.add_parser("wake", help="persistent agent: run the prompt jobs in <home>/schedule.yaml forever")
    w.add_argument("--schedule", help="schedule file (default: <home>/schedule.yaml)")
    w.add_argument("--once", action="store_true", help="run whatever is due now, then exit")
    ac = sub.add_parser("acp", help="use VaultOne from a code editor over stdio")
    ac.add_argument("--home", default=argparse.SUPPRESS, help="private home, whose rules decide")
    mc = sub.add_parser("mcp", help="MCP server: gated file and skill tools over stdio for other MCP clients")
    # also accepted after the command; SUPPRESS keeps `vaultone --home X mcp` working
    mc.add_argument("--home", default=argparse.SUPPRESS, help="private home, whose rules decide")
    mc.add_argument("--workspace", default=argparse.SUPPRESS, help="workspace the tools may touch")
    mc.add_argument("--yes", action="store_true", help="approve Ask rules (default: deny, like headless `run`)")
    mc.add_argument("--tools", help="comma-separated: offer only these of the default tools")
    return ap


COMMANDS = {"init": cmd_init, "setup": cmd_setup, "permissions": cmd_permissions, "skills": cmd_skills, "bring": cmd_bring, "share": cmd_share, "lessons": cmd_lessons, "report": cmd_report,
            "models": cmd_models, "doctor": cmd_doctor, "word": cmd_word, "scout": cmd_scout, "eval": cmd_eval, "improve": cmd_improve, "serve": cmd_serve, "app": cmd_serve, "wake": cmd_wake,
            "run": cmd_run, "helper": cmd_helper, "media": cmd_media, "mcp": cmd_mcp, "acp": cmd_acp, "pair": cmd_pair}
MAKERS = {"clip": "clip_edit", "flight": "flight"}       # they read their own arguments. An installed VaultOne has its own Python: `python -m harness.flight` was not found there


def _new_here(home: str, model: str | None) -> bool:
    """No model chosen and never a chat."""
    from . import setup
    sessions = os.path.join(home, "sessions")
    if os.path.isdir(sessions) and os.listdir(sessions):
        return False
    # A piped install can leave a placeholder until the first interactive start.
    return not os.path.exists(os.path.join(home, "models.yaml")) or not model and setup.no_model(home) and not setup.only_apps(home)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS | MAKERS and os.path.isdir(argv[0]):     # vaultone <folder>
        argv.insert(0, "--workspace")
    elif argv and argv[0] not in COMMANDS | MAKERS and not argv[0].startswith("-"):      # a folder mistyped got the whole list of commands
        print(f"No command and no folder is called {argv[0]}. `vaultone -h` lists the commands; `vaultone` alone starts the chat.", file=sys.stderr)
        return 2
    try:
        return _run(argv)
    except (EOFError, KeyboardInterrupt):        # a question left unanswered, a long job stopped: the person did it, and it is no error
        print("\nStopped.", file=sys.stderr)
        return 1


def _run(argv: list[str]) -> int:
    if argv and argv[0] in MAKERS:
        import importlib

        import httpx
        try:
            return importlib.import_module("." + MAKERS[argv[0]], __package__).main(argv[1:])
        except httpx.HTTPError as e:             # no model that sees: one sentence says what to do
            print(e, file=sys.stderr)
            return 1
    args = _parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):      # cp1252 consoles/log files: never crash on a stray arrow
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="replace")
    from . import engine
    engine.HOME = _home(args)
    from .models import ConfigError
    try:
        return COMMANDS[args.cmd](args) if args.cmd in COMMANDS else _chat(args)
    except (ConfigError, OSError) as e:
        if isinstance(e, OSError) and e.errno is None:     # not a file or the system: a wait that ran out has more to tell than one line
            raise
        print(e, file=sys.stderr)
        return 1


def _app(args) -> int:
    return cmd_serve(argparse.Namespace(**{**vars(_parser().parse_args(["app"])), "home": args.home, "workspace": args.workspace, "models": args.models}))


def _chat(args) -> int:
    if not args.models and sys.stdin.isatty() and _new_here(_home(args), args.model):
        from . import setup as su  # the very first start: set up, then chat
        print("Welcome to VaultOne. Three questions at most, then you can start.\n")
        try:
            if code := su.setup(_home(args), opts := {"first": True}):
                return code
            if opts.get("app"):
                return _app(args)
            if job := opts.get("job"):
                args.workspace, args.first = job
        except (EOFError, KeyboardInterrupt):
            print("\nStopped. Type vaultone to go on another time.")
            return 1
    if not args.models and sys.stdin.isatty() and not args.model:
        from . import setup as su
        if su.only_apps(_home(args)):             # Claude Code or Codex are all this person has: their chats are in the app
            return _app(args)
    from .repl import main as repl_main  # noqa: PLC0415
    return repl_main(args)


if __name__ == "__main__":
    sys.exit(main())
