# Integrator contract — driving VaultOne from another program

Version **1.0** (2026-12-21). This document is the contract an external
tool (a launcher, a test harness, a listing's example, another agent) relies
on. It describes only what `harness/cli.py` does today. If the implementation
and this document disagree, the test suite is the tie-breaker:
`tests/test_integrator_contract.py` pins every claim below against the real
CLI and the reference adapter.

## The one command

```bash
vaultone --home <home> --workspace <dir> run [--model <name>] [--step-cap N] [--yes] [--review] [--json] <task words...>
```

- `--review` shows the agent its own diff before it finishes and has it check the work.
- `vaultone` and `harness` are the same entry point (`harness.cli:main`).
- The task is the remaining words joined with a space, or stdin when the
  task is the single word `-`.
- Global options (`--home`, `--workspace`, `--models`) come **before** the
  subcommand. An unknown option is a usage error (exit 2).
- Defaults: `--step-cap 40`, no `--yes`, no `--json`.

There is no other machine-readable surface yet. The interactive REPL and
`serve` (phone gateway) are human interfaces; integrators use `run`.

## Exit codes

| Code | Meaning | When |
|---|---|---|
| `0` | A turn finished | `stop_reason` is `done`, `blocked`, or `step_cap` |
| `1` | The model layer failed | `stop_reason` is `error` |
| `2` | Usage error | Empty task (nothing on the command line or stdin), or an unknown option |

Other subcommands (`models test`, `doctor`, `wake`, …) have their own codes
and are out of scope for this contract; only `run` is versioned here.

**Do not read exit 0 as success.** Exit 0 covers a turn that completed,
a turn the permission gate stopped (`blocked`), and a turn that ran out
of steps (`step_cap`). Integrators must read `stop_reason` (JSON mode) or
the stderr approval note (plain mode) to know which. This asymmetry is a
known wart: `stop_reason == "error"` is the only failure the exit code
reports. It is pinned, not hidden, so a future change to it is a visible
contract break.

## Output modes

### Plain (default)

- stdout: the model's final text, or its stop reason if there is none.
  Nothing else is written to stdout.
- stderr: one line per run in which Ask-rule actions were denied:

  ```
  [N action(s) needed approval and were denied: <tool names>. Rerun with --yes, or allow them with `vaultone permissions`.]
  ```

  This line appears only when at least one Ask was denied. `Never`-rule
  refusals are reported by the model itself inside the text; they do not
  produce this line. (The stderr note is collected from the approve
  callback; `Never` calls never reach it.)

### JSON (`--json`)

- stdout: exactly one JSON object, one line:

  ```json
  {"v": 1, "text": "...", "stop_reason": "done", "reason": "", "model": "<name>", "workspace": "<absolute path>"}
  ```

  - `v` — the contract version.
  - `text` — the model's final text (may be empty).
  - `stop_reason` — `done` | `blocked` | `step_cap` | `error`.
  - `reason` — the stop detail (e.g. the refused call, or the model
    error); empty on a clean `done`.
  - `model` — the registered model name used.
  - `workspace` — the workspace as resolved by the dispatcher.
- stderr is unchanged: the approval-denial note still goes there, so an
  integrator parsing stdout never has to tolerate stray lines on stdout.

There is **no streaming event channel** in v1. `--json` prints only at
the end of the turn. The in-process `on_event` hook used by the gateway
(`thinking` / `assistant` / `tool` / `delta` / `error`) is not exposed by
the CLI. Integrators that need progress must poll the process, or use
the gateway.

## Approvals

VaultOne's permission gate is always on for `run`. Every tool call is
judged before it executes:

- `do` — runs without asking.
- `ask` — needs approval. In headless `run` there is nobody to approve,
  so the call is **denied** unless `--yes` was passed. `--yes` approves
  every Ask; `Never` rules are still refused and are never approved by
  any flag.
- `never` — refused unconditionally, `--yes` or not.

The outcome is visible three ways: the denial note on stderr (Ask
denials without `--yes`), the model's own text (it sees the refusal),
and `stop_reason == "blocked"` when refusals end the turn.

## Cancellation

v1 has no in-band cancellation:

- `--step-cap N` bounds a turn (default 40). Hitting it ends the turn
  with `stop_reason == "step_cap"` and exit 0.
- There is no `--timeout`, no signal handling in `cmd_run`, and no
  "stop" flag. To cancel, the integrator terminates the process
  (SIGTERM / Ctrl-C). A `KeyboardInterrupt` in the REPL is caught; in
  `run` it propagates and the process exits non-zero with a traceback —
  do not rely on a clean exit code after killing it.
- Individual tool calls have their own bounds (e.g. `bash` defaults to
  a 120 s timeout, capped at 600 s), but a long turn can still run for a
  long time. The session transcript and HANDOFF are only written when a
  turn finishes or `close()` runs; a killed run may leave a partial
  transcript.

## Versioning

- The contract version is the integer in the `v` field of the JSON
  result: **`v: 1`**.
- Additive fields are non-breaking; removing or renaming a field, or
  changing a `stop_reason` value, is a major bump.
- Integrators must ignore unknown fields and must not assume a field
  that is not listed here.
- The contract version is independent of the package version
  (`vaultone --version`).

## Reference adapter

`examples/reference_adapter.py` is a small, dependency-free program that
integrators copy as a starting point. It:

- runs `vaultone run --json` as a subprocess,
- validates the result object against the v1 schema,
- maps the result to a process exit code using the table above,
- reports denial notes from stderr,
- exposes `run_task()` for import, and a `main()` for the command line.

It deliberately does not add features the harness does not have: no
streaming, no approval prompting, no timeout flag. If you need those,
say so in an issue — do not assume they exist.

## What is not promised

- No guarantee that `text` is non-empty on exit 0 (`blocked` and
  `step_cap` turns commonly produce empty text).
- No guarantee about the order of stderr lines relative to stdout.
- No resume: each `run` starts a fresh session. Resume is an in-process
  API (`Session.resume`), not a CLI flag.
