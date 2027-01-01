"""PreToolUse in a helper process. Resolve paths in the copy and rules in the owner's project."""
import json
import sys
import uuid
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from delegation import hook
from harness import wall
from harness.helper_apps import APPS, paths
from harness.helper_questions import edit_of, request

FILES = {"edit_file", "write_file", "read_file"}
TOOLS = FILES | {"bash", "powershell", "grep", "glob", "web_search", "web_fetch", "todowrite", "todoread",
                 "taskcreate", "taskget", "tasklist", "taskupdate", "enterplanmode", "exitplanmode",
                 "toolsearch"}                            # it lists tools; Claude looks PowerShell up with it, and had no shell without (12-31)


def _judge(copy, rules, tool, given, calls):
    rules.read_text(encoding="utf-8")
    hook.rules_file = lambda _project: str(rules)
    gate = hook.Gate(str(rules), str(copy))
    questions, explicit = [], True
    for name, args in calls:
        if name not in TOOLS:
            raise ValueError(f"unsupported tool {tool}")
        # Ask in the hook's interactive dialect even for Codex. Judge each patch file before
        # asking anything, so a later Never still vetoes the entire patch.
        action, inputs = ("Edit", {"file_path": args["path"]}) if tool == "apply_patch" else (tool, given)
        call = dict(cwd=str(copy), tool_name=action, tool_input=inputs)
        decision, reason = hook.judge(call, env={"CLAUDE_PROJECT_DIR": str(copy)})
        if decision == "deny":
            return reason, [], False
        # judge deliberately leaves both Do and unmatched calls to the app. Only grant an
        # explicit Do (or an owner-approved Ask) in Claude's noninteractive mode.
        if "path" in args:
            args = dict(args, path=str(copy / args["path"]))
        match = gate.decide(name, args)
        if name == "powershell":
            # Windows apps use both names. A Never in either dialect still wins.
            bash = gate.decide("bash", args)
            if bash.decision == "never":
                return bash.reason, [], False
            if match.decision != "never" and not match.rule and bash.rule:
                match = bash
                decision, reason = match.decision, match.reason
        if match.decision == "never":
            return match.reason, [], False
        if decision == "ask":
            target = args.get("command") or args.get("path") or args.get("url") or args.get("query") or given
            rule = match.rule
            key = (rule.line, rule.tool, rule.glob) if rule and match.decision == "ask" else None
            questions.append((target, reason, key))
        elif match.decision != "do" or not match.rule:
            explicit = False
    return "", questions, explicit


def automatic(policy, calls):
    copy, mode = Path(policy["cwd"]), policy["permission"]
    edits = True
    for name, args in calls:
        if name in FILES | {"grep", "glob"}:
            path = wall.check(policy, name, args)
            if name in ("edit_file", "write_file") and path.is_relative_to(copy):
                continue
        edits = False
    return mode == "full" or (mode == "edits" and edits)


def _cloud(folder, policy, app, calls, given, questions):
    if automatic(policy, calls):
        questions = []
    name = calls[0][0]
    updated = None
    if app.approval and name in ("bash", "powershell"):
        command = given["command"]
        if policy["sandbox"]:
            updated = dict(given, command=wall.wrap(folder, name, command))
        elif not questions:
            questions = [(command, "No working command sandbox. Run outside the shared folder limits?", None)]
    return questions, updated


def _hook(folder, rules, app, port, cloud=False):
    copy, key, updated = folder / "copy", None, None
    tool, given, asked = "", {}, False
    try:
        if cloud:
            policy = json.loads((folder / "room.json").read_bytes())
            copy = Path(policy["cwd"])
        call = json.load(sys.stdin.buffer)
        key = app.key(call)
        if Path(call["cwd"]).resolve() != copy:
            raise ValueError("unexpected working directory")
        tool, given = call["tool_name"], call["tool_input"]
        calls = hook.calls(tool, given)
        if calls[0][0] in FILES:
            files = paths(copy, [args["path"] for _, args in calls], cloud=cloud)
            key = app.key(call, files)
        reason, questions, explicit = _judge(copy, rules, tool, given, calls)
        if cloud and not reason:
            if policy["talk"]:
                raise ValueError("this chat is set to Chat: talk only, no tools. The owner can set it to Agent behind your name")
            questions, updated = _cloud(folder, policy, app, calls, given, questions)
            explicit = True
        edit = edit_of(given, str(given.get("command") or given.get("input") or "") if tool == "apply_patch" else "") if calls[0][0] in FILES else {}
        for target, why, rule in questions:
            asked = True
            if reason := request(folder, port, tool, target, why, rule, edit):
                break
    except Exception as exc:
        reason = f"refused ({exc})"
    record = folder / "checks" / uuid.uuid4().hex
    if cloud:
        decision = ("ask-denied" if reason else "ask-approved") if asked else ("never" if reason else "do")
        key = dict(key=key, decision=decision, tool=tool, input=given, reason=reason)
    record.write_text(json.dumps(key), encoding="utf-8")
    record.rename(record.with_suffix(".denied" if reason else ".allowed"))
    if reason or (app.approval and explicit):
        output = dict(hookEventName="PreToolUse", permissionDecision="deny" if reason else app.approval)
        if reason:
            output["permissionDecisionReason"] = "DELEGATION.md: " + reason
        elif updated:
            output["updatedInput"] = updated
        print(json.dumps({"hookSpecificOutput": output}))


if __name__ == "__main__":
    _hook(Path(sys.argv[1]), Path(sys.argv[2]), APPS[sys.argv[3]], int(sys.argv[4]), sys.argv[5:] == ["cloud"])
