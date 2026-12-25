"""Reference adapter for the VaultOne integrator contract (docs/INTEGRATOR.md).

Copy this as a starting point for driving `vaultone run` from another
program. It adds no features the harness does not have: one subprocess
per task, one JSON object out, no streaming, no approval prompting, no
timeout flag. Python 3.12, standard library only.

    python examples/reference_adapter.py --home H --workspace W "write a.txt"

Exit codes mirror the harness table: 0 for done/blocked/step_cap, 1 for
a model error or an invalid result, 2 for usage errors.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

CONTRACT_VERSION = 1
STOP_REASONS = ("done", "blocked", "step_cap", "error")
_RESULT_FIELDS = ("v", "text", "stop_reason", "reason", "model", "workspace")


class ContractError(ValueError):
    """The harness output does not satisfy the v1 result contract."""


def validate_result(obj: object) -> dict:
    """Check a parsed JSON result against the v1 contract.

    Raises ContractError on any violation; returns the object unchanged
    on success. Unknown extra fields are allowed (additive changes are
    non-breaking); missing or mistyped known fields are not.
    """
    if not isinstance(obj, dict):
        raise ContractError(f"expected a JSON object, got {type(obj).__name__}")
    for field in _RESULT_FIELDS:
        if field not in obj:
            raise ContractError(f"missing field {field!r}")
    if obj["v"] != CONTRACT_VERSION:
        raise ContractError(f"unsupported contract version {obj['v']!r}, expected {CONTRACT_VERSION}")
    if obj["stop_reason"] not in STOP_REASONS:
        raise ContractError(f"unknown stop_reason {obj['stop_reason']!r}")
    for field in ("text", "reason", "model", "workspace"):
        if not isinstance(obj[field], str):
            raise ContractError(f"field {field!r} must be a string")
    return obj


def exit_code_for(result: dict) -> int:
    """Harness exit-code table: only a model error exits 1; blocked and
    step_cap are honest turn ends, not failures."""
    return 1 if result["stop_reason"] == "error" else 0


def run_task(task: str, *, home: str, workspace: str, model: str | None = None,
             step_cap: int = 40, yes: bool = False, executable: str = "vaultone") -> dict:
    """Run one task and return the validated v1 result.

    Raises ContractError if the harness prints something that is not a
    valid v1 result (including non-JSON stdout), and OSError if the
    executable cannot be started. The harness's stderr is returned
    untouched by the caller only through main(); run_task keeps stdout
    parsing strict on purpose.
    """
    argv = [executable, "--home", home, "--workspace", workspace, "run", "--json",
             "--step-cap", str(step_cap)]
    if model:
        argv += ["--model", model]
    if yes:
        argv.append("--yes")
    argv.append(task)
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)
    if not proc.stdout.strip():
        raise ContractError(f"no stdout from {executable} (exit {proc.returncode}): {proc.stderr.strip()[:200]}")
    try:
        result = json.loads(proc.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError as e:
        raise ContractError(f"stdout is not a JSON result: {e}") from e
    return validate_result(result)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="reference_adapter",
                                 description="Run one VaultOne task and validate its JSON result.")
    ap.add_argument("--home", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--model")
    ap.add_argument("--step-cap", type=int, default=40)
    ap.add_argument("--yes", action="store_true", help="approve every Ask rule (Never still refused)")
    ap.add_argument("--executable", default="vaultone")
    ap.add_argument("task", nargs="+")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        result = run_task(" ".join(args.task), home=args.home, workspace=args.workspace,
                          model=args.model, step_cap=args.step_cap, yes=args.yes,
                          executable=args.executable)
    except ContractError as e:
        print(f"reference_adapter: contract error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"reference_adapter: cannot start {args.executable!r}: {e}", file=sys.stderr)
        return 2
    if result["text"]:
        print(result["text"])
    print(f"[{result['stop_reason']}] model={result['model']} workspace={result['workspace']}",
          file=sys.stderr)
    return exit_code_for(result)


if __name__ == "__main__":
    sys.exit(main())
