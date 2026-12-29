# DELEGATION.md — spec (draft 0.1)

A portable, human-readable permission file for AI agents. Any harness can
implement it; `delegation/` is the reference implementation (stdlib only).

## File

Markdown. Three level-2 headings are meaningful, case-insensitive:
`## Do`, `## Ask`, `## Never`. Under them, list items of the form

    - tool: glob

are rules. Backticks around the rule or the glob are allowed. `- tool` alone
means every call to `tool`. Every other line (prose, other headings, code
fences) is ignored, so the file can explain itself to humans.

`tool` is a lowercase tool name or a glob over names (`*`, `mcp_*`).

## Subjects

A call is judged on its subjects, extracted from its arguments:

| Arg keys | Kind | Matched as |
|---|---|---|
| `path`, `file_path`, `target`, `dest`, `src`, `cwd`, … | path | resolved (symlinks, `..`), then workspace-relative posix; outside the workspace = absolute |
| `command`, `cmd`, `script` | text | whitespace-collapsed command, `*` matches anything, case-insensitive |
| `url`, `name`, `skill`, `query` | text | as above |
| `to`, for the `send` tool only | text | the recipient's name, lower case without `@`: `send: coder`. For any other tool `to` is a path |
| none of these | text | the empty string |

Relative path globs only match paths inside the workspace; absolute globs
(`/…`, `C:/…`, `~/…`) only match paths outside it. One exception, which can
only make answers stricter: a `## Never` glob that starts with `**/` also
matches absolute paths by their trailing components (`**/.env` blocks
`\\localhost\C$\…\.env` and `D:/other/.env`). `**` = any depth, `*` = one
segment. On Windows paths compare case-insensitively, and trailing dots/spaces,
NTFS stream suffixes (`file::$DATA`) and `\\?\` prefixes are stripped first.

## Decision

1. **Built-in Never** (implementation constant, cannot be edited away): any
   non-read-only tool whose path subject is the rule file, a file named
   `DELEGATION.md`, `SOUL.md`, `AGENTS.md` or an AGENTS.md fallback
   (`CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `copilot-instructions.md`)
   anywhere, the gate's own package, or a host-declared protected path
   (harness source, model config); any
   non-read-only write outside the workspace; any exec command that mentions
   or resolves into one of those, including through a wildcard
   (`../harn*/x`, `../models.y*ml`). "Mentions" means a whole path component
   equals the protected name (`../harness/x`, `harness/x`): `vaultone-harness/`
   does not match `harness`. Every token is also resolved (realpath), so a
   symlink in the workspace that points into a protected path is caught.
   A host can declare paths `everyday` when their names are ordinary words
   (`memory`, `sessions`): as protected as the others, but the bare word counts
   only when the command could get there (it names the folder above, uses `..`,
   `~` or a variable, moves somewhere unknown, or searches from further up), so
   `git commit -m "fix memory leak"` is judged by your rules. Deleting or moving
   a folder that contains a protected path is Never too. That is read as shell
   words, so quotes, braces, stars and `x=..; rm $x` are followed, and `find ..
   -delete`, `-exec rm` and `| xargs rm` count for the folders they start from.
   Not covered: a program that lists the files itself (`ls d | while read f`, a
   Python script), `git clean`, and names put together from pieces. Keep exec
   tools on Ask, or inside the OS sandbox, for those.
   A wildcard counts where the shell expands it. Quoted text and a
   here-document that is only saved to a file are read the way `sh` reads them
   (`delegation/shelltext.py`); a command that cannot be read for certain is
   judged whole.
   **Credential stores** are Never for every tool, read-only ones included: any path with a component
   `.ssh`, `.aws`, `.gnupg`, `.azure`, `.kube`, `.password-store`, `.config/gh` or `.config/gcloud`, or a file
   such as `.git-credentials`, `.netrc`, `.npmrc`, `.pypirc`, an SSH private key or a browser's saved logins and
   cookies; and any exec command that names one or asks for a stored token (`gh auth token`, `git credential
   fill`). A poisoned skill run with every Ask approved finds nothing to steal (`tests/test_poisoned_skill.py`).
2. Per subject, the strictest matching rule (Never > Ask > Do); no match = Ask.
   The call's decision is the strictest across its subjects. Content readers
   (`grep`) are also bound by every `## Never` rule written for `read_file`, and
   a harness must judge each file a content reader walks into as a `read_file`.
   Search tools (`glob`, `grep`) are judged on `path`; a harness must not let
   the search leave it: `glob` patterns that are absolute, start with `~` or a
   drive letter, or contain `..` are refused, and every result is resolved
   (realpath) and dropped unless it lies inside the workspace (or inside an
   approved outside `path`).
3. A skill's `allowed-tools` can pre-approve **only** an Ask that came from an
   explicit `## Ask` rule. It cannot touch Never, built-ins, or default Asks,
   and never covers a compound exec command (`;`, `&`, `|`, backticks, `$(`,
   `<`, `>`, `(`, `)`, newlines): `Bash(git status:*)` does not approve
   `git status; anything`.
4. A host floor (e.g. scripts from untrusted skills) can raise, never lower.
5. Any exception while deciding = Never.

## Guidance

- Keep exec tools (`bash`) in Ask. Command matching is defense in depth;
  commands can be obfuscated.
- Prefer narrow Do rules over broad ones; let unmatched default to Ask.
- No model participates in a decision. If you need judgment, use Ask.

## In other apps

`vaultone-gate` reads this file as a `PreToolUse` hook of Claude Code and Codex. It refuses what Never matches, asks (or, where a hook can't
ask, stops) for what Ask matches, and stays silent for the rest, so the app's own permissions decide. Setup and limits:
[docs/AGENT-FOLDER.md](docs/AGENT-FOLDER.md).
