"""Single-threaded agent loop: plan -> act -> observe, with a step cap and
clean stop reasons.

    done      the model answered without asking for more tools
    blocked   the model stopped after the gate (Never) or the user (denied)
              refused an action and nothing succeeded afterwards — an honest
              end state, not a crash; also 3 refused calls in a row
    step_cap  ran out of steps
    error     the model layer failed (transport, malformed calls after retries)

Two modes (per session, see MODES):
    agent  run(): tools offered, every call through Dispatcher -> delegation gate
    chat   run_chat(): NO tools offered and no dispatcher exists, so there is
           nothing for the gate to judge. Enforced here in code, not by a prompt.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .models.client import ModelClient
from .tools import Dispatcher

REFUSED = ("never", "ask-denied")
MAX_CONSECUTIVE_REFUSALS = 3
MODES = ("chat", "agent")
CHAT_TOOLS: tuple = ()          # chat mode's tool list. Empty, in code. Do not add to it.


def chat_view(messages: list[dict]) -> list[dict]:
    """History as plain conversation: drop tool results and tool-call stubs
    left over from agent turns, so a tool-less request stays well-formed."""
    out = []
    for m in messages:
        if m["role"] == "tool":
            continue
        if m["role"] == "assistant" and m.get("tool_calls"):
            if not (m.get("content") or "").strip():
                continue
            m = {"role": "assistant", "content": m["content"]}
        out.append({k: v for k, v in m.items() if k in ("role", "content", "images")})
    return out


def run_chat(client: ModelClient, messages: list[dict], *,
             on_event: Callable[[str, dict], None] | None = None) -> "RunResult":
    """One plain reply. No tools are offered and none can run: there is no
    dispatcher in scope. A model that emits a tool call anyway gets it dropped."""
    emit = on_event or (lambda kind, data: None)
    emit("thinking", {"step": 1})
    view = chat_view(messages)
    if hasattr(client, "stream"):
        r = client.stream(view, lambda t: emit("delta", {"text": t}))
    else:
        r = client.complete(view, list(CHAT_TOOLS))
    if r.error:
        emit("error", {"error": r.error})
        return RunResult("error", r.text, messages, 1, r.error)
    if r.tool_calls:
        emit("notice", {"text": f"chat mode: the model tried to call {len(r.tool_calls)} tool(s); "
                                "nothing was run. Switch to agent mode for actions."})
    messages.append({"role": "assistant", "content": r.text})
    emit("assistant", {"text": r.text, "thinking": r.thinking, "calls": [], "usage": r.usage})
    return RunResult("done", r.text, messages, 1)


@dataclass
class RunResult:
    stop_reason: str
    text: str
    messages: list
    steps: int
    reason: str = ""
    calls: list = field(default_factory=list)


KEEP_RECENT_TOOLS = 4          # tool results never trimmed mid-turn


def fit_context(messages: list[dict], cfg) -> int:
    """Keep one long turn inside the model's context. Compaction runs between
    turns; within a turn a research run can read page after page, and a server
    that overflows drops the start of the prompt (the system prompt and the
    task). So shorten the oldest big tool results first. Returns how many."""
    from .sessions import estimate_tokens          # sessions imports this module
    limit = max(cfg.context_length // 2, cfg.context_length - cfg.max_tokens - 4096)
    if estimate_tokens(messages) <= limit:
        return 0
    tools = [m for m in messages if m["role"] == "tool"]
    n = 0      # oldest first; the newest few only if that is not enough, and never the last one
    for m in tools[:-KEEP_RECENT_TOOLS] + tools[-KEEP_RECENT_TOOLS:-1]:
        text = m.get("content") or ""
        if len(text) > 800 or m.get("images"):
            m["content"] = (text[:500] + f"\n[trimmed {len(text) - 500} chars to fit the context; "
                            "run the tool again if you need the rest]")
            m.pop("images", None)
            n += 1
            if estimate_tokens(messages) <= limit:
                break
    return n


EMPTY_NUDGE = "(Your reply was empty. Continue the task; when it is finished, give your final answer.)"
WRAP_UP = 3
WRAP_UP_NOTE = ("\n\n[harness: {n} steps left in this run. Save anything you have not saved yet "
                "(files, notes, memory) now, then give your final answer.]")


def run(client: ModelClient, messages: list[dict], dispatcher: Dispatcher, *,
        step_cap: int = 25, on_event: Callable[[str, dict], None] | None = None) -> RunResult:
    """Run until done/blocked/step_cap/error. `messages` (system + history +
    the new user turn) is extended in place and returned."""
    emit = on_event or (lambda kind, data: None)
    keep_thinking = client.cfg.thinking_in_history
    last_refusal, refusals_in_row, nudged = "", 0, False
    for step in range(1, step_cap + 1):
        emit("thinking", {"step": step})
        fit_context(messages, client.cfg)
        r = client.complete(messages, dispatcher.specs())
        if r.error:
            emit("error", {"error": r.error})
            return RunResult("error", r.text, messages, step, r.error, dispatcher.log)
        messages.append(r.assistant_message(keep_thinking))
        emit("assistant", {"text": r.text, "thinking": r.thinking, "calls": [c.as_dict() for c in r.tool_calls],
                           "usage": r.usage})
        if not r.tool_calls and not r.text.strip() and not nudged and step < step_cap:
            nudged = True        # local models sometimes stop with an empty reply mid-task
            messages.append({"role": "user", "content": EMPTY_NUDGE})
            continue
        if not r.tool_calls:
            if last_refusal:
                return RunResult("blocked", r.text, messages, step, last_refusal, dispatcher.log)
            return RunResult("done", r.text, messages, step, "", dispatcher.log)
        for call in r.tool_calls:
            res = dispatcher.execute(call)
            emit("tool", {"call": call.as_dict(), "decision": res.decision, "content": res.content,
                          "is_error": res.is_error})
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                             "content": res.content, "is_error": res.is_error,
                             **({"images": res.images} if res.images else {})})
            if res.decision in REFUSED:
                last_refusal = f"{call.name}: {res.reason or res.decision}"
                refusals_in_row += 1
            elif not res.is_error:
                last_refusal, refusals_in_row = "", 0
        if step == step_cap - WRAP_UP and messages[-1]["role"] == "tool":   # unattended runs lose unsaved work
            messages[-1]["content"] += WRAP_UP_NOTE.format(n=WRAP_UP)
        if refusals_in_row >= MAX_CONSECUTIVE_REFUSALS:
            return RunResult("blocked", "", messages, step,
                             f"{refusals_in_row} refused actions in a row; last: {last_refusal}", dispatcher.log)
    return RunResult("step_cap", "", messages, step_cap, f"stopped after {step_cap} steps", dispatcher.log)
