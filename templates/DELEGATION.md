# DELEGATION.md: what the agent may do on its own

<!--
Yours: the gate checks it in code before every action, and no agent can change it.
Change it in the app (System, Your rules), with `vaultone permissions`, or here by hand.

- Rules are `- tool: glob` under ## Do (runs on its own), ## Ask (you approve
  each one) and ## Never (refused). The strictest rule that matches wins.
- Anything no rule names asks you first.
- Path globs are inside the workspace (`**` = any depth); `C:/data/**` or
  `~/notes/**` name places outside. A bash glob matches the whole command.
- Always blocked, whatever this says: changing this file, SOUL.md, AGENTS.md,
  VaultOne's own code and model settings, and writing outside the workspace.
-->

## Do

## Ask

## Never
<!-- the file that holds your API keys -->
- read_file: **/.env
- read_file: **/.env.*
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
