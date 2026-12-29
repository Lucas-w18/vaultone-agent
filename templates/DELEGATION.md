# DELEGATION.md — what the agent may do on its own

<!--
This file is ENFORCED IN CODE by the delegation gate before every tool call.
It lives at ~/.vaultone/DELEGATION.md and only you can edit it (the gate
refuses any tool call that would write it).

How it works:
- Rules are list items `- tool: glob` under exactly three headings:
  `## Do` (runs without asking), `## Ask` (you approve each call),
  `## Never` (refused, the model is told why).
- The STRICTEST matching rule wins (Never > Ask > Do).
- A call no rule matches is Ask.
- Path globs are relative to the workspace (`**` = any depth inside it).
  Absolute globs (`C:/data/**`, `~/notes/**`) name places outside it.
- Command globs (for `bash`) match the whole command; `*` matches anything.
- Built in, not editable here: writes to DELEGATION.md, SOUL.md, AGENTS.md,
  the engine and the model config are always Never, as is writing outside
  the workspace.
- Prose outside list items (like this comment) is ignored by the gate.

Start strict. Move a rule from Ask to Do only after you have approved that
exact kind of call many times. Keep `bash` in Ask: command matching is a
speed bump, not a sandbox.
-->

## Do
<!-- Safe, read-only or easily undone actions. -->
- read_file: **
- view_image: **
- list_dir: **
- glob: **
- grep: **
- load_skill: *
- memory_read: *
- todo_write: *
- repo_map: **
- search_sessions: *
<!-- Messages. `send: coder` under Never keeps agents from writing to that one. -->
- send: *
- ask_user: *
<!-- The shared task board (board.md). -->
- board_*: *

## Ask
<!-- Anything that changes files, runs commands, or edits memory/state. -->
- write_file: **
- edit_file: **
- bash: *
- memory_write: *
- web_search: *
- web_fetch: *
- browse: *
- browser_act: *
<!-- Desktop rules match the action and program, e.g. "press Send in Outlook". -->
- desktop: list windows
- desktop: read *
- desktop: picture *
- desktop: press *
- desktop: type *
- desktop: choose *
- desktop: scroll *
- generate_image: *
- generate_video: *
- generate_3d: *
- make_ad: *
- film_from_3d: *
- film_brief: *
- generate_voice: *
- delegate: *
- state_update: *

## Never
<!-- Secrets, network, history rewriting, anything irreversible. Add your own. -->
- read_file: **/.env
- read_file: **/.env.*
- read_file: **/*.enc
- read_file: **/*.pem
- read_file: **/id_rsa*
- write_file: **/.git/**
- edit_file: **/.git/**
- bash: *curl *
- bash: *wget *
- bash: *invoke-webrequest*
- bash: *invoke-restmethod*
- bash: *ssh *
- bash: *scp *
- bash: *.env*
- bash: *id_rsa*
- bash: *.pem*
- bash: *rm -rf /*
- bash: *rm -rf ~*
- bash: *git push*
