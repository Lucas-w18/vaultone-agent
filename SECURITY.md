# Security policy

VaultOne runs tools on your machine on behalf of a language model, so the permission gate and the gateway are its
security boundary.

## In scope

- A tool call that is allowed when the rules in `DELEGATION.md` say Ask or Never.
- An agent changing its own rules, the engine, or secrets (`.env`, keys) despite the built-in Never rules.
- Gateway problems: login or CSRF bypass, reaching it from outside loopback/Tailscale, reading files outside an
  agent's workspace, script injection in the PWA.
- Path traversal in any file-serving route.

## Out of scope

- What a command does after **you** allowed it (`Do`) or approved it (`Ask`): it runs with that account's rights.
  Use the Windows sandbox account (`scripts/sandbox-setup.ps1`) or a separate user to limit that.
- Model output quality, or a model refusing or misbehaving inside the rules.

## Reporting

Please report privately through GitHub's **Security → Report a vulnerability** on this repository, not in a public
issue. Include the version (commit), OS, the rules file used and the steps to reproduce. Expect a first reply
within a week. Red-team notes from earlier testing are in `docs/security/`.
