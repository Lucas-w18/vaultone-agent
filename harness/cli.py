"""Command line entry point: `harness [models|init|serve|wake] | [repl options]`."""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys

from rich.console import Console
from rich.table import Table

from . import DEFAULTS_DIR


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
    from .models import Registry
    from .models import smoke
    con = Console()
    reg = Registry.load(models_path(args.models, args.home))
    if args.action == "list":
        t = Table("name", "provider", "model", "native_tools", "thinking", "ctx", "enabled")
        for m in reg.models.values():
            t.add_row(m.name, m.provider, m.model, str(m.native_tools), m.thinking,
                      str(m.context_length), "yes" if m.enabled else "no")
        con.print(t)
        return 0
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
    return 0 if all(r["plain"] and r["tool"] and r["recovery"] for r in rows) else 1


def cmd_serve(args) -> int:
    from .app import Project
    from .gateway.security import BindRefused, check_bind, load_or_create_token, rotate_token, tailscale_info
    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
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
    gi = os.path.join(project.home, ".gitignore")
    if os.path.isdir(os.path.join(project.home, ".git")):
        txt = open(gi, encoding="utf-8").read() if os.path.isfile(gi) else ""
        if "gateway_token" not in txt:
            con.print(f"[yellow]warning: your home is a git repo; add `gateway_token` to {gi}[/]")
    _check_sandbox(project, con)
    sch = _start_scheduled_agents(project, con)
    from .gateway.server import serve
    return serve(project, args.port, binds, names, out=lambda m: con.print(m, markup=False, highlight=False),
                 scheduler=sch)


def _check_sandbox(project, con) -> None:
    """With the OS sandbox on, name the agents whose folder it can't open: their bash would fail."""
    from . import sandbox
    cfg = sandbox.load(project.home)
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

    from .scheduler import Scheduler, SchedulerBusy, load_prompt_jobs
    try:
        jobs = load_prompt_jobs(project)
    except (OSError, ValueError) as e:
        con.print(f"[yellow]scheduled agents not started: {e}[/]")
        return None
    sch = Scheduler(jobs, os.path.join(project.home, "schedule_state.json"),
                    os.path.join(project.home, "schedule_log.jsonl"), reload=lambda: load_prompt_jobs(project))
    show = lambda r: con.print(f"{r['ts']} {r['job']} {'ok' if r['ok'] else 'FAILED'} "   # noqa: E731
                               f"{r.get('result') or r.get('error', '')}"[:300], markup=False, highlight=False)

    def run():
        try:
            sch.run_forever(on_run=show)
        except SchedulerBusy:
            con.print("scheduled agents: another `harness wake` is running them")
    threading.Thread(target=run, daemon=True, name="scheduler").start()
    con.print("scheduled agents: " + (", ".join(f"{j.name} every {j.every:g}s" for j in jobs) or "none yet")
              + " (new schedules are picked up within a minute)")
    return sch


def cmd_run(args) -> int:
    """Headless: one agent turn on a task, then exit. For scripts, CI and tools that drive harnesses.
    Ask-rules are denied (nobody is there to approve) unless --yes; Never always holds."""
    import json
    from .app import Project
    from .sessions import Session
    project = Project.at(args.home, args.workspace, args.models)
    task = " ".join(args.task) if args.task and args.task != ["-"] else sys.stdin.read()
    if not task.strip():
        print("give a task: harness run \"...\"  (or - to read it from stdin)", file=sys.stderr)
        return 2
    skills = project.skills()
    client = project.client(args.model)
    client.activate()
    denied: list[str] = []

    def approve(call, reason):
        if not args.yes:
            denied.append(call.name)
        return bool(args.yes)
    d = project.dispatcher(skills, approve=approve)
    s = Session.create(project.sessions_dir, client.cfg.name, project.system_prompt(skills, "agent"))
    res = s.run_turn(client, d, task, step_cap=args.step_cap, handoff_path=project.handoff_path)
    s.close(project.state_path, res)
    if args.json:
        print(json.dumps({"text": res.text, "stop_reason": res.stop_reason, "reason": res.reason,
                          "model": client.cfg.name, "workspace": d.workspace}, ensure_ascii=False))
    else:
        print(res.text or res.reason or "")
    if denied:
        print(f"[{len(denied)} action(s) needed approval and were denied: {', '.join(sorted(set(denied)))}. "
              "Rerun with --yes, or allow them with `vaultone permissions`.]", file=sys.stderr)
    return 0 if res.stop_reason != "error" else 1


def cmd_connect(args) -> int:
    """Facebook: App ID, App Secret and a user token from the Graph API Explorer, typed into hidden
    prompts; saves a Page token that does not expire to <home>/.env (agents can't read it)."""
    import getpass

    import httpx

    from . import posting
    from .instructions import vaultone_home
    from .setup import save_key
    home = os.path.realpath(os.path.expanduser(args.home or vaultone_home()))
    print("From developers.facebook.com: your app's App ID and App Secret (App settings > Basic), and a User\n"
          "token from the Graph API Explorer with " + ", ".join(posting.PERMISSIONS) + ".\n"
          "Nothing you paste is shown or logged.")
    app_id = input("App ID: ").strip()
    secret, token = getpass.getpass("App Secret: ").strip(), getpass.getpass("User token: ").strip()
    try:
        with httpx.Client(timeout=30) as http:
            pages = posting.connect_facebook(app_id, secret, token, http)
    except (RuntimeError, httpx.HTTPError) as e:
        print(f"not connected: {e}", file=sys.stderr)
        return 1
    page = pages[0]
    if len(pages) > 1:
        for i, p in enumerate(pages, 1):
            print(f"  {i}. {p['name']}")
        page = pages[int(input("Which Page? ").strip() or 1) - 1]
    save_key(home, "FB_PAGE_ID", page["id"])
    save_key(home, "FB_PAGE_TOKEN", page["token"])
    print(f"Connected to {page['name']}. Restart the gateway; agents with queue_post can now draft posts\n"
          "for it, and each one waits in the app until you tap Post.")
    return 0


def cmd_wake(args) -> int:
    from .app import Project
    from .scheduler import Scheduler, SchedulerBusy, load_prompt_jobs
    con = Console()
    project = Project.at(args.home, args.workspace, args.models)
    path = args.schedule or os.path.join(project.home, "schedule.yaml")
    for w in project.agents()[1]:
        con.print(f"[yellow]skipped {w}[/]")
    _check_sandbox(project, con)
    jobs = load_prompt_jobs(project, path)
    if not jobs:
        con.print(f"[red]nothing to run:[/] no {path} and no agent with every/task in {project.home}/agents")
        return 2
    sch = Scheduler(jobs, os.path.join(project.home, "schedule_state.json"),
                    os.path.join(project.home, "schedule_log.jsonl"))
    for j in jobs:
        con.print(f"  {j.name}: every {j.every:g}s")
    show = lambda r: con.print(f"{r['ts']} {r['job']} {'ok' if r['ok'] else 'FAILED'} {r['seconds']}s "
                               f"{r.get('result') or r.get('error', '')}", markup=False, highlight=False)
    if args.once:
        for r in sch.tick():
            show(r)
        return 0
    try:
        sch.run_forever(on_run=show)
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vaultone", description="VaultOne: local agents under a permission gate. "
                                 "With no command, starts the chat.")
    ap.add_argument("--version", action="version", version=f"vaultone {_version()}")
    ap.add_argument("--models", help="path to models.yaml")
    ap.add_argument("--home", help="private home (default: VAULTONE_HOME or ~/.vaultone)")
    ap.add_argument("--workspace", help="agent sandbox (default: <home>/workspace)")
    sub = ap.add_subparsers(dest="cmd")
    m = sub.add_parser("models", help="list or smoke-test registered models")
    m.add_argument("action", choices=["list", "test"])
    m.add_argument("--only", help="test a single model (even if disabled)")
    sub.add_parser("init", help="create the private home from templates/ (never overwrites)")
    st = sub.add_parser("setup", help="first-run setup: model, API key, permissions, your context (asks; --yes for defaults)")
    for f in ("provider", "model", "base-url", "key-env", "api-key", "permissions", "about", "style", "folder"):
        st.add_argument(f"--{f}")
    st.add_argument("--yes", action="store_true", help="take every default, ask nothing")
    pm = sub.add_parser("permissions", help="show or change what agents may do: show | preset NAME | set TOOL GLOB do|ask|never")
    pm.add_argument("rest", nargs="*")
    g = sub.add_parser("serve", help="phone gateway: web UI on 127.0.0.1 + your Tailscale IP")
    g.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
    g.add_argument("--bind", action="append", help="address to listen on (repeatable; loopback or Tailscale only)")
    g.add_argument("--no-tailscale", action="store_true", help="listen on 127.0.0.1 only")
    g.add_argument("--allow-host", action="append", help="extra Host name to accept (e.g. a MagicDNS name)")
    g.add_argument("--show-token", action="store_true", help="print the login token and exit")
    g.add_argument("--rotate-token", action="store_true", help="replace the token (logs out every device) and exit")
    md = sub.add_parser("media", help="image/video setup: what is installed; `media get <piece>` downloads")
    md.add_argument("rest", nargs="*", help="get <piece> ...")
    r = sub.add_parser("run", help="headless: do one task and exit (`run \"task\"`, `run -` reads stdin)")
    r.add_argument("task", nargs="*")
    r.add_argument("--model", help="model name from models.yaml")
    r.add_argument("--json", action="store_true", help="print {text, stop_reason, reason, model, workspace}")
    r.add_argument("--yes", action="store_true", help="approve every Ask rule (Never still refused)")
    r.add_argument("--step-cap", type=int, default=40)
    if importlib.util.find_spec("harness.posting"):      # private posting layer, not in the public engine
        cn = sub.add_parser("connect", help="connect a social account for posts you approve: connect facebook")
        cn.add_argument("platform", choices=["facebook"])
    w = sub.add_parser("wake", help="persistent agent: run the prompt jobs in <home>/schedule.yaml forever")
    w.add_argument("--schedule", help="schedule file (default: <home>/schedule.yaml)")
    w.add_argument("--once", action="store_true", help="run whatever is due now, then exit")
    args, rest = ap.parse_known_args(argv)
    for stream in (sys.stdout, sys.stderr):      # cp1252 consoles/log files: never crash on a stray arrow
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    if args.cmd == "init":
        from .init import init_home
        from .instructions import vaultone_home
        home = os.path.realpath(os.path.expanduser(args.home or vaultone_home()))
        con = Console()
        for rel, what in init_home(home):
            con.print(f"  {'[green]created[/]' if what == 'created' else '[dim]kept   [/]'} {rel}")
        con.print(f"home: {home}  — edit SOUL.md, USER.md, AGENTS.md and DELEGATION.md there.")
        return 0
    if args.cmd in ("setup", "permissions"):
        from . import setup as su
        from .instructions import vaultone_home
        home = os.path.realpath(os.path.expanduser(args.home or vaultone_home()))
        if args.cmd == "permissions":
            return su.permissions(home, args.rest)
        return su.setup(home, {k: getattr(args, k) for k in ("provider", "model", "base_url", "key_env", "api_key",
                                                              "permissions", "about", "style", "folder", "yes")})
    if args.cmd == "connect":
        return cmd_connect(args)
    if args.cmd == "models":
        return cmd_models(args)
    if args.cmd == "serve":
        return cmd_serve(args)
    if args.cmd == "wake":
        return cmd_wake(args)
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "media":
        from . import media, media_setup
        from .instructions import vaultone_home
        home = os.path.realpath(os.path.expanduser(args.home or vaultone_home()))
        return media_setup.main(media.config(home), args.rest)
    from .repl import main as repl_main   # noqa: PLC0415  (Phase 6)
    return repl_main(argv)


if __name__ == "__main__":
    sys.exit(main())
