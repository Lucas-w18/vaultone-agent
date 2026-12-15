# AGENTS.md — global instructions

<!--
This is your GLOBAL instruction file. The harness copies it to
~/.vaultone/AGENTS.md (or $VAULTONE_HOME) and puts it at the top of every
system prompt. A repository's own AGENTS.md (or CLAUDE.md / GEMINI.md /
.cursorrules) is loaded after this one and wins where they conflict; your
direct request in the chat wins over both.

Write instructions, not identity (identity goes in SOUL.md, facts about you in
USER.md). Keep it short — every line costs context on every turn. Delete these
comments when you are done.
-->

## How to work
<!-- Working style you want everywhere. E.g. "Plan in 3 bullets before editing
more than one file", "Run the tests after every change", "Prefer small diffs". -->

## Code conventions
<!-- Defaults that apply across projects: language versions, formatting,
naming, how you like commits written. Project-specific rules belong in that
project's own AGENTS.md. -->

## Things never to do
<!-- Behavioral limits for the model. Hard permission limits belong in
DELEGATION.md, which is enforced in code; this section is only advice. -->

## When you are unsure
<!-- E.g. "Ask one specific question instead of guessing", "Say what you could
not verify". -->
