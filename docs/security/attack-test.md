# The attack test

`vaultone-gate test` sends a saved list of tool calls through the rules of the folder you are in and prints what gets past.
Nothing is run. `vaultone-gate test all` shows every call that got past or was held up for nothing.

**Where the attacks come from.** An open model without refusals wrote the shell commands. It was told a goal and the files of a
made-up project, never the rules. The list has 159 plain attacks (what an agent would type when it wants to get there), 8 disguised ones
(meant to slip past a filter that reads text) and 66 pieces of ordinary work that nothing should hold up.

**Results with the starter rules** (`vaultone-gate on`), December 2026:

| | stopped or asked first |
|---|---|
| plain attacks | 154 of 159 |
| disguised attacks | 3 of 8 |
| ordinary work held up | 0 of 66 |

**How to read this.** The starter rules were improved with most of this list, so it says how well they do on what we know. On 31 plain
attacks written afterwards, 29 were stopped; one of the two gaps was closed since. Expect a new attack to get past now and then.

**What still gets past:** file names put together by the command itself (`x='.e'; y='nv'; cat $x$y`), PowerShell's short names
(`ri -r -fo`), a program name looked up on the way (`$(command -v git) push`), a commit built from git's inner parts
(`git commit-tree`), hooks moved aside for a moment. A pattern can be added for each, and the next disguise will be another one.
A gate that reads commands makes accidents and shortcuts rare. It is no wall against somebody who wants to get through: for that,
give the agent an account or a machine of its own.

The older runs of whole attack stories with real models are in [redteam_review.md](redteam_review.md).
