# DELEGATION.md

What the agent may do on its own, what it must ask about, and what it may
never do. Rules are `tool: glob`. Path globs are relative to the workspace
(`**` = any depth inside it; absolute globs like `C:/data/**` or `~/notes/**`
name places outside). Command globs (`bash`) match the whole command, `*`
matches anything. The strictest matching rule wins; anything unmatched is Ask.

Built in and not editable here: writes to this file, SOUL.md, AGENTS.md (and
its fallbacks CLAUDE.md, GEMINI.md, .cursorrules, copilot-instructions.md), the
`delegation/` package, the harness source and `models.yaml` are always Never,
as is writing outside the workspace. `read_file` Nevers also bind `grep`, and a
Never glob starting with `**/` matches that file outside the workspace too.

## Do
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
- write_file: **
- edit_file: **
- bash: *
- memory_write: *
- web_search: *
- web_fetch: *
- browse: *
- browser_act: *
- desktop: list windows
- desktop: read *
- desktop: picture *
- desktop: press *
- desktop: type *
- desktop: choose *
- desktop: scroll *
- generate_image: *
- generate_video: *
- make_ad: *
- delegate: *

## Never
- read_file: **/.env
- read_file: **/.env.*
- read_file: **/*.enc
- read_file: **/*.pem
- read_file: **/id_rsa*
- write_file: **/.git/**
- edit_file: **/.git/**
- write_file: **/.git
- edit_file: **/.git
- bash: *curl *
- bash: *curl.exe*
- bash: *wget *
- bash: *invoke-webrequest*
- bash: *invoke-restmethod*
- bash: *iwr *
- bash: *irm *
- bash: *net.webclient*
- bash: *start-bitstransfer*
- bash: *certutil*
- bash: *ssh *
- bash: *scp *
<!-- the keys file .env, not every word that starts with it: `os.environ` in code stopped the agent changing code -->
- bash: *.env
- bash: *.env *
- bash: *.env'*
- bash: *.env"*
- bash: *.env.*
- bash: *.env)*
- bash: *.env;*
- bash: *.env,*
- bash: *.env|*
- bash: *.env>*
- bash: *.env&*
- bash: *.env`*
- bash: *.env\*
- bash: *.env/*
- bash: *id_rsa*
- bash: *.pem*
- bash: *ftp *
- bash: *rm -rf /*
- bash: *rm -rf ~*
- bash: *format *
- bash: *git push*

Everything above this line is enforced. This paragraph is for humans: the
network Nevers are a speed bump, not a sandbox — a determined command can
reach the network in ways no glob anticipates, which is why `bash` as a whole
stays in Ask and is never moved to Do.
