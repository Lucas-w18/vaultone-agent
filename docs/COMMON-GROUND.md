# What VaultOne is building towards

Several kinds of AI tools are growing towards each other: a long-running agent, a memory, a place where
things get made, a way to say yes or no, a phone in your pocket. This page gives the whole a name, says how the parts
connect, and says how we find out whether they do.

## The name: common ground

When two people work well together, they keep a shared picture: what we want, what is allowed, what has been done, what
we learned. Psychologists call it *common ground* (Clark and Brennan, 1991). People repair it all day with a nod, a
"no, the other one", a look at the same page. AI systems mostly lack it. Each chat, agent, app and model holds its own piece,
and the person carries the rest between them.

So the aim is not one more agent. It is **one common ground that you, your agents and your tools all work from**: in files you
can read, with rules that hold whatever a model says, and open to any tool or model.

## One piece of work, six steps

Everything goes through the same six steps, whether it is a bug fix, a film or a question. The steps matter less than the arrows.

    want  ->  terms  ->  work  ->  receipt  ->  verdict  ->  lesson
      ^                                                         |
      +---------------------------------------------------------+

| Step | What it holds | Where it is found today | Here |
|---|---|---|---|
| Want | what you asked for, and what you meant | chat assistants: say it in your own words | chat, voice, the shared board |
| Terms | what may happen without you | hard for everybody: people approve nearly everything they are asked | `DELEGATION.md`, enforced in code |
| Work | roles, agents, studios | coding agents for code; image and video services for pictures | one chat in many roles; agents only for lasting jobs; studios for film, image, voice, music, 3D, games |
| Receipt | what really happened, written by code | tools that show a diff or a log; between agents, mostly the agent's own word | `harness/receipt.py` |
| Verdict | was it good | judges and tests, and your eye | film and picture judges, the eval suite |
| Lesson | what changes next time | products with a memory | the daily learning pass, kept rules only if they score better |

## The two questions at its core

**Between a person and an AI: how do both keep the same picture without the person watching all the time?**

- People approve almost every permission request, so a yes says little. The *no* is where they speak up. In 88,787 real tasks, 88%
  of the texts that redirected the agent held a requirement it had not been given ([study](https://arxiv.org/abs/2612.36092)). So a no here can say what you want
  instead. The agent follows it at once, and the learning pass keeps it if it holds beyond that job.
- Checking at the right moments beats checking at the end: 81% of people preferred it, and work was done 13.5% faster
  ([study](https://arxiv.org/abs/2510.05307)). A film shows its 3D plan before anything slow is rendered.
- A nicer report can make people surer without making them more often right ([study](https://arxiv.org/abs/2602.16844)). So a report has to carry evidence, not only read well.

**Between one AI and another: how does work change hands without the truth getting lost?**

- More agents is not better. Against one agent, teams ranged from 81% better on work that splits to 70% worse on step-by-step
  work ([study](https://arxiv.org/abs/2512.08296)). So one conversation takes on roles, and separate agents are for work that lasts or splits.
- Many failures of agent teams sit between the agents and in the checking ([study](https://arxiv.org/abs/2503.13657)). So an answer travels with a
  receipt: files written, commands that failed, pages opened, what was refused. Code writes it, so the agent can't talk it better.

## Where ideas come from

Sources, not recommendations. VaultOne is not affiliated with any of them.

| From | The piece | How it joins the rest |
|---|---|---|
| Anthropic | skills, hooks and subagents as plain files; [sessions that message each other](https://code.claude.com/docs/en/whats-new/2026-w32) | the same files work here; messages will carry receipts |
| OpenAI | [an agent that uses your computer, remembers and picks work up again](https://openai.com/index/codex-for-almost-everything/) | here it wakes on a schedule and keeps to the rules you set |
| Google | [interfaces made for the question at hand](https://www.constellationr.com/insights/news/google-launches-gemini-3-google-antigravity-generative-ui-features) | what a step needs decides what you see: a plan to turn, two pictures to choose from |
| Open source | models anybody can run, shared skills | setup picks the best model for your computer and gets it running |

## Open at every joint

Easy for somebody who has never seen a terminal, and open for somebody who wants to change everything. So each part is a
file or a standard you may already have (`vaultone bring` finds them), and each can be swapped:

- **Models:** any. Setup picks one for your computer; a local server, or a service with a key, works just as well.
- **What it knows:** `SKILL.md` folders, `AGENTS.md`, `CLAUDE.md`.
- **What it can reach:** MCP connectors, local and over the web.
- **Who works:** agents and Claude Code subagents as markdown files; hooks around every tool.
- **What it may do:** rules in plain text.

## What is ours

1. **Rules that are code.** An agent may think and suggest freely; what it does is checked against your list.
2. **Receipts.** The same evidence for you and for the next agent.
3. **A no that teaches.**
4. **Making things is a first-class citizen.** A film goes through the same six steps as a bug fix, so what is learned in one
   place can be used in another.
5. **It lasts.** Models get better every month; what you want, allow, made and learned carries over to the next one, in files.

## How we keep ourselves honest

A connection stays only if it wins a comparison with the way it was before.

| Connection | Measured by | State |
|---|---|---|
| Receipt with a delegated answer | false claims caught, true work still accepted | in: false claims caught went from 0 of 5 to 4 of 5, true work accepted 5 of 5 (one run of ten made-up handoffs, a 9B model); a plain warning caught 0 of 5 |
| A no with words | how often the next try is approved | built, being collected |
| Receipt on board tasks, messages and scheduled runs | the same as the first | next |
| Receipt on films, pictures and sound: model, plan, takes, what the judge saw | wrong claims about a film; remaking one from its receipt | next |
| Your verdict on a piece reaches the next brief | share of first tries you keep | next |
| A second computer (a Raspberry Pi that is always on) sharing the board, the rules and the receipts | jobs done while the PC sleeps; wrong claims about them | later, the Pi runs on its own today |
| Check-in points chosen by what a mistake would cost | your minutes per finished piece | later |

## Where it is going

**One workspace across the computers you have.** Today VaultOne lives on one PC and reaches your phone. The next step is small
helpers beside it, each doing what it is good at.

I already built the first one as a project of its own: **a Raspberry Pi 4 as a local compute node.** It opens its own Wi-Fi, and whoever joins
gets the full English Wikipedia, a place for files, and a small AI that answers with the actual paragraph from an article, all
without internet. It draws little power, so it can stay on day and night. Side by side, the two would share the work:

| The Pi: small, always on | The PC: strong, on when needed |
|---|---|
| keeps the schedule and the board awake while the PC sleeps | runs the large models and the studios |
| looks things up in its offline library | writes, codes, makes films |
| answers simple questions, keeps files at hand | takes over what is too big for the Pi |

The connection between them is planned, not built. The rules would be the same on both: one list of what may happen, and a receipt
for whatever comes back. A spare laptop or a home server could join the same way.

**Receipts and verdicts everywhere.** What is true of delegated work today should hold for scheduled runs, films and pictures too:
you see what was really done, and what you thought of it shapes the next one.

**More studios,** each with the same parts: models in a line, a judge, comparisons, and a record of what worked.
