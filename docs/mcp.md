# MCP, skills and AGENTS.md compatibility

VaultOne speaks the Model Context Protocol both ways, and reads the
instruction and skill formats other harnesses use, unmodified. No
configuration is needed beyond the files below.

## VaultOne in Zed

With `vaultone` on your PATH, add this entry to Zed's `settings.json` and choose **VaultOne** in the agent panel.

```json
{
  "agent_servers": {
    "VaultOne": { "type": "custom", "command": "vaultone", "args": ["acp"] }
  }
}
```

VaultOne uses the folder you opened and your usual model and permission rules. Agent mode can use tools.
Chat mode has no tools. Unanswered requests expire after five minutes. Stop takes effect at the next step.
[ACP v1](https://agentclientprotocol.com/protocol/v1/overview) (schema 1.39.1) supports text and resource links here.
Editor MCP servers use stdio or HTTP and stay in the session. Only connect servers you trust.

## MCP client — use other servers' tools

Put `mcp.json` in your private home (`~/.vaultone/mcp.json`). It is the
same format as Claude Desktop, Cursor and Claude Code:

```json
{"mcpServers": {
  "shop":  {"command": "npx", "args": ["-y", "some-mcp-server"], "env": {"SHOP_TOKEN": "${SHOP_TOKEN}"}},
  "fiverr": {"type": "http", "url": "https://mcp.example.com/mcp",
             "headers": {"Authorization": "Bearer ${FIVERR_TOKEN}"}}
}}
```

- `command` runs a local server over stdio; `url` is a remote Streamable
  HTTP server. The old SSE transport is not supported.
- `${VAR}` and `${VAR:-default}` in command, args, env, url and headers are
  expanded from the environment, so `mcp.json` holds no secrets.
- `disabled: true` skips an entry. A server that fails to start is
  skipped with a warning (`vaultone doctor` shows it); the rest still work.
- Servers start on first use and stop when the harness exits.

Each server's tools appear as `mcp__<server>__<tool>` and go through the
same permission gate as built-in tools: no rule means Ask, built-in Nevers
still hold. Allow a server's tools in `DELEGATION.md`:

```markdown
## Do
- mcp__shop__*: *
```

## MCP server — let other clients drive VaultOne

`vaultone mcp` runs a newline-delimited JSON-RPC 2.0 server over stdio
(`initialize`, `ping`, `tools/list`, `tools/call`):

```bash
vaultone mcp --home ~/.vaultone --workspace ./ws
vaultone mcp --home ~/.vaultone --workspace ./ws --yes          # approve Ask rules
vaultone mcp --home ~/.vaultone --workspace ./ws --tools read_file,list_dir   # narrow the set
```

Register it with another client the same way you register any stdio
server, e.g. in Claude Desktop's config:

```json
{"mcpServers": {"vaultone": {"command": "vaultone", "args": ["mcp", "--home", "/path/to/.vaultone",
                                                               "--workspace", "/path/to/ws"]}}}
```

The bridge offers only file and skill tools: `read_file`, `list_dir`,
`glob`, `grep`, `view_image`, `write_file`, `edit_file`, `load_skill`,
`todo_write`, `repo_map`. `--tools` picks some of them; any other name is an
error — `bash`, web, media, delegation, posting and MCP-client tools are
never exposed. Every call goes through the same Dispatcher and Gate as a
chat run, with the home's `DELEGATION.md` as the authority; by default Ask
rules are denied (like headless `vaultone run`), and `--yes` approves them.
Files outside the workspace and the built-in Nevers stay out of reach either way.

## Agent Skills

Skills follow the [agentskills.io](https://agentskills.io) format: a
directory with a `SKILL.md` (YAML frontmatter + markdown body). Only the
name and description go in the system prompt; the body loads on demand with
`load_skill(name)`, and bundled resources read with `load_skill(name,
file=...)`. Discovery order (first wins on a name clash):

1. `./skills/` — trusted
2. `./.agents/skills/` — untrusted
3. `./.claude/skills/` — untrusted
4. `~/.claude/skills/`, `~/.hermes/skills/`, `~/.pi/agent/skills/` — untrusted
5. `~/.vaultone/skills/` — trusted
6. skills shipped with the harness

Validation follows the spec: names are 1–64 chars of lowercase
letters/digits/hyphens, descriptions non-empty. Name≠directory and
over-1024-char descriptions load with a warning; bad names and bad
`allowed-tools` shapes are skipped. `allowed-tools` (Claude Code aliases
`Read`/`Write`/`Bash(git status:*)` etc. are mapped) pre-approves only
Ask rules, and only for trusted skills. Scripts shipped by untrusted
skills always need approval.

## AGENTS.md

Instruction files load the way other harnesses load them: the global
`~/.vaultone/AGENTS.md`, then every directory from the repo root down to
the working directory, most general first (closer files take precedence;
your prompt overrides all of them). Per directory, `AGENTS.override.md`
(Codex) wins over `AGENTS.md`; with neither, the first fallback found is
used: `CLAUDE.md` (with `@imports`, max 4 hops, cycle-safe), `GEMINI.md`,
`.cursorrules`, `.github/copilot-instructions.md`.

Identity files — `SOUL.md`, `USER.md`, `MEMORY.md` (Hermes layout
`~/.vaultone/memories/` accepted too) — are read only from the private
home, never from a repository. Personal files in a repo are never loaded
as instructions.
