# The agent is a folder

Draft 0.1, 2026-12-29. Free to copy, for any app.

Models change every month, and apps nearly as often. What you built up should not: how you work, what may happen without you,
what was learned. So the agent here is not a program and not a model. It is **one folder of plain files**, and any model in any app
can pick it up and go on.

It is also **one mind, not a crowd**. It has no separate agent for every job; it opens the playbook the job needs, does the work, and
closes it again. (Separate agents are for work that lasts for days or really splits: against one agent, teams ranged from 81% better to
[70% worse](https://arxiv.org/abs/2512.08296).)

## The folder

| Part | File | Whose format | Who reads it |
|---|---|---|---|
| How to work here | `AGENTS.md` | [AGENTS.md](https://agents.md) | most coding agents |
| Playbooks | `skills/<name>/SKILL.md` | [Agent Skills](https://agentskills.io) | most coding agents |
| What it can reach | `mcp.json` | [MCP](https://modelcontextprotocol.io) | most agents |
| **What may happen** | `DELEGATION.md` | [ours](../DELEGATION_SPEC.md) | VaultOne; Claude Code and Codex with the hook below |
| **Does a playbook help?** | `skills/<name>/trials/` | ours | `vaultone skills trial` |
| **What really happened** | a receipt with every handed-over job | ours | VaultOne |
| What it learned | `memory/`, notes that link to each other | markdown | anything that reads files |

The first three are standards already and stay as they are. The bold ones are what this project adds, each for a failure we saw:

- **Rules a model can't talk its way around.** An instruction is advice. `DELEGATION.md` says Do, Ask or Never, and ordinary code checks
  every call against it. With 18 attacks, 23 harmful calls ran without it and none with it ([results](security/redteam_results.md)).
- **A playbook has to earn its place.** Many read well and help nobody. A trial runs the same model on the same tasks with the playbook and
  without; it stays when it wins. The result is kept in the playbook's folder (`trials/results.jsonl`) with the model and a mark of the text, scripts and tasks it was
  measured on, so it travels with it and lapses when the text changes.
- **Evidence travels with the answer.** Which files were written, which commands failed, what was refused: written by code, so nobody can
  make it sound better.

## Your rules in the apps you already use

In the folder of your project (with [uv](https://docs.astral.sh/uv/); `pip install` in place of `uv tool install` works too):

```sh
uv tool install git+https://github.com/Lucas-w18/vaultone-agent
vaultone-gate on
```

That writes a `DELEGATION.md` with a few starter rules (or uses yours, also one for everything in `~/.vaultone/`), adds the hook for the apps you
have, leaves the rest of their settings alone, and shows what it stops. `vaultone-gate on codex` does only that one. The rules look like this:

```markdown
## Ask
- bash: *git push*
## Never
- bash: *rm -rf*
- read_file: **/.env
- edit_file: migrations/**
```

And this is all it adds to `.claude/settings.json` for Claude Code, and to `.codex/hooks.json` for Codex:

```json
{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "vaultone-gate"}]}]}}
```

| | Claude Code | Codex |
|---|---|---|
| Never | refused, and the model is told by which rule | the same |
| Ask | asks you | can't ask from a hook, so the call stops and is handed to you |
| Do, or no rule | the app's own permissions decide | the same |

The hook only makes an app stricter, never looser. SSH keys, cloud tokens and the rule file itself are off limits without a rule, and an
agent that wants to change the settings the hook stands in needs your yes. When it can't decide, it refuses.

**Try it once after setting it up.** Codex skips a hook without a word until you trust the project and accept the hook under `/hooks`. Add
`- bash: *open-sesame*` under Never and ask the agent to run `echo open-sesame`: it has to be refused.

What it does not do: when `vaultone-gate` is not installed on a computer, the apps skip the hook. A program that an allowed command starts is not watched, and tools the app runs without a hook are not seen
([Codex's list](https://learn.chatgpt.com/docs/hooks)). Commands can be disguised. For work that must not leak, use a sandbox as well.

## Neighbours

Others work on parts of this, and the aim is to fit, not to replace: [dotagents](https://github.com/bgreenwell/dotagents) for where
files go in a project, Microsoft's [Agent Control Specification](https://microsoft.github.io/agent-governance-toolkit/packages/agent-control-specification/)
for policies in companies, [SkillOpt](https://github.com/microsoft/SkillOpt) for training a skill against tasks it has not seen.

## Open

- Trials other people can check: the result travels with the playbook, but it is its author's claim until you run the trial yourself.
- Receipts from other apps, not only from VaultOne.
- More apps with the hook. Tell us which one you use: [issues](https://github.com/Lucas-w18/vaultone-agent/issues).
