---
# Frontmatter follows the agentskills.io spec.
# name: 1-64 chars, lowercase letters/digits/hyphens, must match the folder name.
name: example-skill
# description: what it does AND when to use it. Only this line goes into every
# prompt; the body below loads on demand (load_skill), so make it specific.
description: Writes a dated changelog entry for the current project. Use when the user asks to log, record or summarize what changed.
# allowed-tools (optional): pre-approves calls that DELEGATION.md marks Ask —
# only for skills in ~/.vaultone/skills or ./skills. It can never unlock a
# Never. Remove the line if the skill should always ask.
allowed-tools: Read Glob
---

# Example skill: changelog entry

<!-- The body is plain instructions for the model. Keep it procedural. -->

## When to use
When the user asks to record what changed, or at the end of a working session
if they ask for a summary in the changelog.

## Steps
1. Read `CHANGELOG.md` in the workspace (create it if missing — that write
   needs the user's approval).
2. Collect what changed this session from the conversation; do not invent
   changes you did not see.
3. Add one entry at the top: `## YYYY-MM-DD` then one bullet per change.
4. Tell the user what you added.

## Resources
<!-- Optional files next to SKILL.md (scripts/, references/) are listed when
the skill loads and read with load_skill(name, file=...). Scripts in skills
outside ~/.vaultone/skills and ./skills always need approval. -->
