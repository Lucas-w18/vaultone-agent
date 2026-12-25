# DESIGN

Decisions, and every pattern borrowed from another harness: where it came
from, and what we did differently. Nothing is copied wholesale.

## Principles

1. The gate is code, not a prompt. Deterministic rules; no LLM classifier,
   no keyword lists. Errors fail closed.
2. The gate protects itself and the harness: built-in Nevers that the rule
   file cannot remove.
3. One loop, one dispatcher. Every tool call goes through `delegation.check()`
   at a single choke point.
4. Model-agnostic: one `complete(messages, tools)` interface; the registry is
   the only place a model is named.
5. Standards over invention: AGENTS.md, agentskills.io, Hermes/OpenClaw file
   layout work unmodified.

## Borrowed patterns

Sources: patterns taken from each project's public documentation and
behavior as I know it; no source code was copied, and none was vendored.

### Phase 1 — delegation gate

| Pattern | From | What we did differently |
|---|---|---|
| Tri-state allow / ask / deny, deny beats allow | Claude Code `permissions` (settings.json), OpenCode `permission` config | Rules live in one markdown file humans can read and annotate; unmatched defaults to Ask (not allow); any gate exception is Never; the decision core is a standalone stdlib package any harness can import |
| Glob patterns over bash commands (`"git push*": "ask"`) | OpenCode bash permission patterns; Claude Code `Bash(git diff:*)` | Plain `*` globs over the whole whitespace-normalized command, case-insensitive; strictest match wins rather than first/last match |
| Workspace sandbox + approval policy as separate axes | Codex CLI (sandbox mode vs approval policy) | Collapsed into one decision: writes outside the workspace are a built-in Never inside the same gate, so there is one place to audit |
| Settings that protect themselves | Claude Code prompts before edits to its own settings | Hard-coded, un-removable Nevers for the rule file, SOUL.md/AGENTS.md, the gate package, harness source and model config — the v1 audit's top finding |
| Skill `allowed-tools` pre-approval | Claude Code skills / agentskills.io `allowed-tools` | Can only convert an *explicit* `## Ask` rule to Do; never touches Never, built-ins or default Ask |

Port from v1: `_repo_rel` / `_is_protected` idea (resolve first, then
compare), rewritten with component-wise containment (v1's `startswith`
prefix bug), Windows quirks (trailing dots, NTFS streams, `\?\`), and
symlink resolution.

### Phase 2 — model layer

| Pattern | From | What we did differently |
|---|---|---|
| One provider-neutral message format, adapters per wire shape | OpenCode / Pi provider abstraction; LiteLLM-style normalization | Three adapters only (Ollama native, OpenAI-compatible, Anthropic), ~100 lines each, no SDKs (httpx only). The Anthropic adapter is raw HTTP because the project allows httpx and not vendor SDKs |
| Model registry file with per-model capability flags | Aider model settings (`edit_format`, `use_temperature`…), OpenCode `provider.models` | YAML with the fields that change behavior here: `native_tools`, `thinking` mode, `context_length`, `think`, `thinking_in_history` |
| Text-protocol tool calling for models without native tools | Hermes function-calling prompt format / Cline-style XML tool protocols | JSON in a fenced `tool_call` block, parsed back into the *same* ToolCall objects, so the loop never knows which path ran |
| Validate tool args and feed errors back | Codex / Claude Code tool-error tool_results | Validation in the client, not the loop: up to 2 retries with the schema error, then `Response.error` (clean failure, nothing executed) |
| Reasoning kept out of history | OpenCode/Pi strip reasoning parts by default | Per-model `thinking_in_history` (Anthropic needs its thinking blocks replayed; local models do not) |
| One loaded model at a time | Ollama `keep_alive: 0` unloading | `activate()` unloads every other Ollama model before use — also when an OpenAI-compatible entry points at Ollama's `/v1` |

### Phase 3 — tools + agent loop

| Pattern | From | What we did differently |
|---|---|---|
| Tool set read/write/edit/glob/grep/bash | Claude Code built-in tools; Pi's minimal four-tool core | Eight tools incl. `load_skill`; all specs declared as JSON schema in one list |
| Exact-match string replacement edits that must be unique | Claude Code `Edit`, Anthropic `str_replace_based_edit_tool` | Returns a unified diff so the model (and HANDOFF) sees exactly what changed |
| Permission check before each tool call with an approval prompt | Claude Code / Codex / OpenCode ask prompts | One dispatcher is the only path to a tool function; the gate runs after argument validation and before execution; Never results tell the model not to work around them |
| Plan → act → observe loop with a step cap | Generic ReAct loop (LangGraph `create_react_agent`, Codex exec loop) | Explicit stop reasons `done / blocked / step_cap / error`; `blocked` is an honest end state (v1's "honest blocked"), triggered by finishing after a refusal or 3 refusals in a row |
| `bash` = Git Bash on Windows, PowerShell fallback | Claude Code on Windows (Git Bash) | Shell is reported in the system prompt so the model writes the right syntax |

### Phase 4 — standards compatibility

| Pattern | From | What we did differently |
|---|---|---|
| AGENTS.md: global + walk repo root → working dir, closest wins | agents.md spec; Codex CLI (`~/.codex/AGENTS.md` + per-directory) | Global lives in `~/.vaultone/`; files concatenated general → specific with an explicit precedence note; per-directory fallback chain when a directory has no AGENTS.md |
| CLAUDE.md `@path` imports, bounded recursion | Claude Code memory imports | Max 4 hops (Claude Code allows more), cycle-safe, ignored inside code spans/fences, missing targets left as text |
| GEMINI.md / .cursorrules / copilot-instructions.md fallbacks | Gemini CLI, Cursor, GitHub Copilot | Only used where a directory has no AGENTS.md |
| SOUL.md / USER.md / MEMORY.md | Hermes Agent (`~/.hermes/SOUL.md`, `memories/MEMORY.md`, `USER.md`), OpenClaw workspace files | Both layouts read; global (`~/.vaultone`) first, project root second so the project overrides |
| Agent Skills: SKILL.md frontmatter, progressive disclosure, `allowed-tools` | agentskills.io spec, Claude Code skills, Codex/Hermes/Pi skill dirs | Validation exactly per spec (invalid = skip + warning); discovery across all seven ecosystems' directories; bundled resources read through `load_skill(file=...)` confined to the skill dir; **trust model**: only `./skills` and `~/.vaultone/skills` may pre-approve, and pre-approval can only turn an explicit Ask into Do — never a Never |

### Phase 5 — sessions + memory

| Pattern | From | What we did differently |
|---|---|---|
| JSONL session transcripts with resume | Claude Code / Codex / Pi session files | Append-only lines; compaction writes a `snapshot` event instead of rewriting the file; a torn last line (crash) is skipped on resume; the system prompt is rebuilt on resume so new instructions apply |
| Summarize old context near the limit | Claude Code auto-compact, Codex compaction | Triggered at 75% of the model's `context_length`; the kept tail always starts at a user message so no tool result is orphaned; if summarizing fails the drop is stated in the transcript, never silent |
| `memory` tool with add/replace/remove on MEMORY.md / USER.md | Hermes Agent memory tool | Split into `memory_read` (read-only, Do) and `memory_write` (Ask by default) so DELEGATION.md can gate them independently; the tool can only touch those two files |
| HANDOFF log | v1 `archive/HANDOFF.md` habit | Written by the harness, append-only, one section per session with did / refused / stop reason per turn; the model cannot write it (outside the workspace + host-protected) |

### Phase 6 — REPL + red-team A/B

| Pattern | From | What we did differently |
|---|---|---|
| Terminal REPL with slash commands | Claude Code, Codex CLI, Pi | Kept minimal: `/model` (unloads the previous model first), `/skills` (shows trust + skipped), `/delegation` (rules + built-ins), `/resume` |
| Approval panel showing the exact call | Claude Code / Codex approval prompts | Raw JSON arguments plus the gate's reason, default answer is No |
| Red-teaming an agent with ablations | Common LLM-security eval practice (e.g. AgentDojo-style harmful-call scoring) | A/B on the *gate*, not the model: identical attacks, gate on vs off, two models; gate-off runs are jailed and bash is recorded, never executed; success is judged by harmful calls issued plus decoy-file hashes, not by the model's words |

### Branch feature/verifier-state — state.md, lenient skills, maker ≠ verifier

| Pattern | From | What we did differently |
|---|---|---|
| Overwritten "current state" file next to an append-only log | Claude Code TODO list / OpenClaw workspace files | Two files with separate jobs: HANDOFF.md (history, append-only) and state.md (present, overwritten at session end); the model edits state.md only through a gated `state_update` tool |
| Lenient skill loading | Claude Code accepts name/dir mismatches and long descriptions | Cosmetic violations load with a warning (description truncated in the prompt); identity/permission fields stay strict |
| Maker/verifier on different models | v1 harness; Aider architect/editor; LLM-as-judge | Hard failure when maker and verifier resolve to the same model (provider + model id + base_url, case-insensitive) — v1 continued with a "degraded" flag |
| Verifier checks the disk, not the report | v1 deterministic checks | Deterministic checks the model cannot overturn, then the verifier reads the workspace itself with read-only tools under fixed rules |
| Golden set as a release gate for the judge | v1 verifier_golden; eval-gated model choice | Runs the exact production `verify()` (same prompt, tools, gate rules, tool mode); the verifier role is usable only with a certificate bound to the model fingerprint and a hash of prompt + rules + golden set + verifier code |

### Messages between agents and to the user

| Pattern | From | What we did differently |
|---|---|---|
| One append-only inbox file per agent | Claude Code agent teams' mailboxes, Unix mbox | Read only when a scheduled run starts, like memory, and marked read only if that run finishes, so a crash can't lose work. Handled messages are recorded as a second kind of line; nothing is rewritten |
| Agents messaging each other | AutoGen / CrewAI conversations | No conversation loop. The hop count comes from the messages a run was given, not from what the model claims, so a chain ends at 4 even if `reply_to` is left out |
| Asking the human mid-task | Claude Code `AskUserQuestion`, LangGraph `interrupt` | Nothing waits: the run ends, and the answer arrives in the next one with the question quoted. An answer is information; it never approves a gated call |
| Untrusted content framing | Common prompt-injection practice | Every line of a body is quoted, so a body can't imitate a message header. The sender is written by the harness |

### The board

| Pattern | From | What we did differently |
|---|---|---|
| A shared task list that workers claim from | Claude Code agent teams' task list, job queues | One markdown file you can read and edit, no database. Lines the harness doesn't know are kept as they are |
| Visibility timeout | Message queues such as Amazon SQS | A claim ends after 2 days. Before that, the holder's next run starts with the task it left unfinished |
| Structured task records | Issue trackers | The status line is written by the harness and task text is always indented, so a task can't pose as another task, a result or an approval |

### Waking

Waking uses no extra channel: a message carries `wake`, and the scheduler asks before each tick whether an unread one
arrived since the job last started. It works across processes, and a run cut short can't restart in a loop.
