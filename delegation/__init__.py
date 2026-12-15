"""delegation — a deterministic, harness-agnostic permission gate.

    from delegation import Gate
    gate = Gate(rules_path="DELEGATION.md", workspace="./workspace",
                protected=("path/to/harness", "models.yaml"))
    gate.check("write_file", {"path": "notes.md"})   # "do" | "ask" | "never"

Zero imports from any harness. Standard library only.
"""
from .gate import DEFAULT_EXEC, DEFAULT_READONLY, PROTECTED_NAMES, Decision, Gate, check
from .rules import Rule, parse, parse_file

__all__ = ["Gate", "Decision", "Rule", "check", "parse", "parse_file",
           "PROTECTED_NAMES", "DEFAULT_READONLY", "DEFAULT_EXEC"]
__version__ = "0.1.0"
