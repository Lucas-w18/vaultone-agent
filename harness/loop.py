"""Single-threaded agent loop: plan -> act -> observe, with a step cap and
clean stop reasons.

    done      the model answered without asking for more tools
    blocked   the model stopped after the gate (Never) or the user (denied)
              refused an action and nothing succeeded afterwards — an honest
              end state, not a crash; also 6 refused calls in a row
    step_cap  ran out of steps
    error     the model layer failed (transport, malformed calls after retries)

Two modes (per session, see MODES):
    agent  run(): tools offered, every call through Dispatcher -> delegation gate
    chat   run_chat(): NO tools offered and no dispatcher exists, so there is
           nothing for the gate to judge. Enforced here in code, not by a prompt.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .models.client import ModelClient
from .shell import middle_out
from .tools import Dispatcher

REFUSED = ("never", "ask-denied")
REFUSALS_NOTE = 3               # in a row: the model is told to leave it. Ending the run here threw away work that was all but done
MAX_CONSECUTIVE_REFUSALS = 6
LEAVE_IT = ("\n\n[harness: {n} refused calls in a row. Leave that: go on with work that needs no such call, or give your final answer now and say "
            "what you could not do.]")
SAME_AGAIN = 3                  # the same call with the same result: a small model can go on like that until its steps are used up
SAME_NOTE = ("\n\n[harness: you made this same call {n} times and got this same result each time. Use what it says, try another "
             "way, or, if you wait for something, wait longer before you look again. If nothing helps, give your final answer and say what is missing.]")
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
             on_event: Callable[[str, dict], None] | None = None) -> RunResult:
    """One plain reply. No tools are offered and none can run: there is no
    dispatcher in scope. A model that emits a tool call anyway gets it dropped."""
    emit = on_event or (lambda *_: None)
    emit("thinking", {"step": 1})
    view = chat_view(messages)
    if hasattr(client, "stream"):
        r = client.stream(view, lambda t: emit("delta", {"text": t}))
    else:
        r = client.complete(view, list(CHAT_TOOLS))
    if r.tool_calls and not r.error:
        notice = (f"chat mode: the model tried to call {len(r.tool_calls)} tool(s); "
                  "nothing was run. Switch to agent mode for actions.")
        emit("notice", {"text": notice})
        if not r.text.strip():
            return RunResult("blocked", "", messages, 1, notice)
    if r.error or not r.text.strip():
        reason = r.error or "The model returned an empty reply."
        emit("error", {"error": reason})
        return RunResult("error", r.text, messages, 1, reason)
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


def spec_tokens(specs: list[dict]) -> int:
    return len(json.dumps(specs, ensure_ascii=False)) // 4


INTERRUPTED = "[interrupted before it finished]"


def mend(messages: list[dict]) -> None:
    """Close a turn that was cut short, in place: every tool call gets a result and the last request an answer.
    Servers reject a history with a call left open."""
    # A second resume can find an interrupted call before a later turn, not just at the end.
    for i in reversed(range(len(messages))):
        if not (calls := messages[i].get("tool_calls")):
            continue
        end, answered = i + 1, set()
        while end < len(messages) and messages[end]["role"] == "tool":
            answered.add(messages[end].get("tool_call_id"))
            end += 1
        missing = [{"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": INTERRUPTED,
                    "is_error": True} for c in calls if c["id"] not in answered]
        if missing and end < len(messages) and messages[end]["role"] == "user":
            missing.append({"role": "assistant", "content": INTERRUPTED})
        messages[end:end] = missing
    if messages and messages[-1]["role"] in ("user", "tool"):
        messages.append({"role": "assistant", "content": INTERRUPTED})


KEEP_RECENT_TOOLS = 4          # tool results never trimmed mid-turn
TRIM_TO = 0.7                  # of the limit. Each trim changes the start of the prompt, so the server reads all of it again (up to 7
                               # minutes with pictures): trim deep and rarely, not a little at every step


def fit_context(messages: list[dict], cfg, overhead: int = 0, scale: float = 1.0) -> int:
    """Keep one long turn inside the model's context. Compaction runs between
    turns; within a turn a research run can read page after page, and a server
    that overflows drops the start of the prompt (the system prompt and the
    task). So shorten the oldest big tool results first. `overhead`: tokens the
    tool descriptions take in every request. `scale`: real tokens for each one we
    estimate, once the server has counted a request. Returns how many."""
    from .sessions import estimate_tokens  # sessions imports this module
    room = min(cfg.max_tokens, cfg.context_length // 8)       # for the reply; a longer one still gets what is left
    spare = 2048 if scale > 1 else 4096                       # a count needs less of a margin than a guess
    limit = int(max(cfg.context_length // 2, cfg.context_length - room - spare - overhead * scale) / scale)
    before = estimate_tokens(messages)
    if before <= limit:
        return 0
    goal = int(limit * TRIM_TO)
    tools = [m for m in messages if m["role"] == "tool"]
    for m in [m for m in messages if m.get("thinking")][:-KEEP_RECENT_TOOLS]:      # old thoughts go before old facts
        del m["thinking"]
    old = tools[:-KEEP_RECENT_TOOLS]
    for m in old:                                # a picture takes the longest to read again: 7 to 18 s each
        if m.pop("images", None):
            m["content"] = (m.get("content") or "") + "\n[the picture was removed to fit the context; view it again if you need it]"
    if estimate_tokens(messages) <= goal:
        return 1
    n = 0      # oldest first; the newest few only if that is not enough, and never the last one
    for i, m in enumerate(old + tools[-KEEP_RECENT_TOOLS:-1]):
        if i >= len(old) and estimate_tokens(messages) <= limit:
            break
        text = m.get("content") or ""
        if len(text) > 800 or m.get("images"):
            m["content"] = middle_out(text, 600) + "\n[shortened to fit the context; run the tool again if you need the rest]"
            m.pop("images", None)
            n += 1
            if estimate_tokens(messages) <= goal:
                break
    return n or int(estimate_tokens(messages) < before)


# llama.cpp, Ollama, OpenAI and Anthropic, each in its own words. llama.cpp also says how many tokens it counted.
TOO_LONG = re.compile(r"exceeds? the (?:available |model'?s? )?context|context_length_exceeded|maximum context length|prompt is too long", re.I)
COUNTED = re.compile(r"\((\d+) tokens\)")
MAX_REFITS = 3
EMPTY_NUDGE = "(Your reply was empty. Continue the task; when it is finished, give your final answer.)"
CUT_TEXT = "(Your reply was cut off at the length limit. Continue exactly where it stopped; do not start again.)"
CUT_THINKING = ("(You reached the length limit while still thinking, so nothing was said or done. Settle for the best next step "
                "and take it now: call a tool or answer.)")
MAX_CUTS = 3
WRAP_UP = 3
WRAP_UP_NOTE = ("\n\n[harness: {n} steps left in this run. Save anything you have not saved yet "
                "(files, notes, memory) now, then give your final answer.]")
LAST_WORD = ("(No steps are left: tools no longer run. Answer now in plain text: what is done and where it is, what is not "
             "done, and the next step for whoever goes on.)")
NUDGES = (EMPTY_NUDGE, CUT_TEXT, CUT_THINKING, LAST_WORD)      # in the "user" role, but nobody said them


def _last_word(client, messages: list[dict], specs: list[dict], scale: float, emit) -> str:
    """What a run that is out of steps has to say for itself. The tools stay in the request, so the server's cache of
    the conversation holds; a call the model still makes is dropped."""
    messages.append({"role": "user", "content": LAST_WORD})
    fit_context(messages, client.cfg, spec_tokens(specs), scale)
    r = client.complete(messages, specs)
    if r.error or not r.text.strip():
        messages.pop()
        return ""
    messages.append({"role": "assistant", "content": r.text})
    emit("assistant", {"text": r.text, "thinking": r.thinking, "calls": [], "usage": r.usage})
    return r.text.strip()


def run(client: ModelClient, messages: list[dict], dispatcher: Dispatcher, *,
        step_cap: int = 25, on_event: Callable[[str, dict], None] | None = None,
        review: Callable[[], str] | None = None, stream: bool = False) -> RunResult:
    """Run until done/blocked/step_cap/error. `messages` (system + history +
    the new user turn) is extended in place and returned. `review` is asked once,
    when the model says it is done: what it returns goes back to the model as a
    last check of its work (empty: nothing to check). `stream`: emit the
    model's text as "delta" events while it writes."""
    from .sessions import compact, estimate_tokens  # sessions imports this module
    emit = on_event or (lambda *_: None)
    keep_thinking = client.cfg.thinking_in_history
    # Only these wire adapters currently forward images on native tool results.
    dispatcher.vision = client.cfg.vision and client.cfg.native_tools and client.cfg.provider in ("ollama", "llamacpp")
    live = {"on_delta": lambda t: emit("delta", {"text": t})} if stream and hasattr(client, "stream") else {}
    last_refusal, refusals_in_row, nudged, told = "", 0, False, False
    worked = False
    said, cuts = [], 0                           # a final answer that needed more than one reply
    before, same = None, 0                       # the last call with its result, and how often in a row
    scale, refits = 1.0, 0                       # what the server counted against our estimate
    for step in range(1, step_cap + 1):
        emit("thinking", {"step": step})
        specs = dispatcher.specs()
        tools = spec_tokens(specs)
        fit_context(messages, client.cfg, tools, scale)
        guess = estimate_tokens(messages) + tools
        r = client.complete(messages, specs, **live)
        if r.error and refits < MAX_REFITS and TOO_LONG.search(r.error):      # it ended the run, and everything done was lost
            n = COUNTED.search(r.error)
            refits, scale = refits + 1, max(1.25 * scale, (int(n[1]) if n else 1.1 * client.cfg.context_length) / guess)
            if fit_context(messages, client.cfg, tools, scale):
                continue
            shorter, reason = compact(client, messages)      # long replies, not tool output, filled it: a chat that ended in this error (12-31)
            if shorter is not messages:
                messages[:] = shorter
                emit("compacted", {"reason": reason})
                continue
        if r.error:
            emit("error", {"error": r.error})
            return RunResult("error", r.text, messages, step, r.error, dispatcher.log)
        scale = max(1.0, (r.usage.get("input_tokens") or 0) / guess)      # some servers leave out what they had cached
        messages.append(r.assistant_message(keep_thinking))
        emit("assistant", {"text": r.text, "thinking": r.thinking, "calls": [c.as_dict() for c in r.tool_calls],
                           "usage": r.usage})
        if r.cut and not r.tool_calls and cuts < MAX_CUTS and step < step_cap:
            cuts += 1
            said.append(r.fragment or r.text)
            messages.append({"role": "user", "content": CUT_TEXT if r.text else CUT_THINKING})
            continue
        if not r.tool_calls and not r.text.strip() and not nudged and step < step_cap:
            nudged = True        # local models sometimes stop with an empty reply mid-task
            messages.append({"role": "user", "content": EMPTY_NUDGE})
            continue
        if not r.tool_calls and review and step < step_cap:
            ask, review = review(), None
            if ask:
                said = []
                messages.append({"role": "user", "content": ask})
                continue
        if not r.tool_calls:
            text = "".join([*said, r.fragment or r.text]).strip()
            if last_refusal:
                return RunResult("blocked", text, messages, step, last_refusal, dispatcher.log)
            if not text and not worked:              # a failed tool alone is no more a success than an empty answer
                reason = "The model returned an empty reply."
                emit("error", {"error": reason})
                return RunResult("error", text, messages, step, reason, dispatcher.log)
            return RunResult("done", text, messages, step, "", dispatcher.log)
        said = []
        for i, call in enumerate(r.tool_calls, 1):
            res = dispatcher.execute(call)
            now = (call.name, json.dumps(call.arguments, sort_keys=True, default=str), res.content)
            before, same = now, same + 1 if now == before else 1
            if same >= SAME_AGAIN and res.decision not in REFUSED:
                res.content += SAME_NOTE.format(n=same)
            messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name,
                             "content": res.content, "is_error": res.is_error,
                             **({"images": res.images} if res.images else {})})
            if res.decision in REFUSED:
                last_refusal = f"{call.name}: {res.reason or res.decision}"
                refusals_in_row += 1
            elif not res.is_error:
                worked = True
                last_refusal, refusals_in_row, told = "", 0, False
                nudged = False       # it went on: an empty reply much later is a new one, and ended runs half done
            if i == len(r.tool_calls):  # the tool event saves the result, including any reminder for the next step
                if step == step_cap - WRAP_UP:
                    messages[-1]["content"] += WRAP_UP_NOTE.format(n=WRAP_UP)
                if refusals_in_row >= REFUSALS_NOTE and not told:
                    told = True
                    messages[-1]["content"] += LEAVE_IT.format(n=refusals_in_row)
            emit("tool", {"call": call.as_dict(), "decision": res.decision, "content": res.content,
                          "is_error": res.is_error})
        if refusals_in_row >= MAX_CONSECUTIVE_REFUSALS:
            return RunResult("blocked", "", messages, step,
                             f"{refusals_in_row} refused actions in a row; last: {last_refusal}", dispatcher.log)
    return RunResult("step_cap", _last_word(client, messages, dispatcher.specs(), scale, emit), messages, step_cap, f"stopped after {step_cap} steps", dispatcher.log)
