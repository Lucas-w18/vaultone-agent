# Phone gateway — `vaultone serve`

A small web UI for the harness that you can open on your phone over Tailscale.
It uses only the Python standard library, one HTML page and plain JS, with no build step.

## Set up your phone

1. Install [Tailscale](https://tailscale.com/download) on the PC and on your
   phone, and sign in on both with the same account. (Tailscale is a private
   network between your own devices. Nobody else can reach the app.)
2. On the PC run `vaultone serve` and keep that window open. If it only listens
   on this PC, connect Tailscale and start it again without `--no-tailscale` or `--bind`.
3. In a second window run `vaultone pair`. Scan the QR code with your phone's
   camera and open the link. You can also use the link printed below the code.
   If you chose the app in `vaultone setup`, use the code shown there once the gateway is running.
4. Optional: in Safari tap Share → **Add to Home Screen**, so it opens like an app.

Keep the code and link private. Either one signs in one device within five minutes.
For a fresh code, run `vaultone pair` again or tap **System → Connect another device**
on a device that's signed in. A new code cancels the previous one.

## Reference

```
python -m harness serve                 # 127.0.0.1:8765 + your Tailscale IP:8765
python -m harness pair                  # show a one-use QR code and link
python -m harness serve --show-token    # print the login token
python -m harness serve --rotate-token  # new token; every device must log in again
python -m harness serve --no-tailscale  # loopback only
```

If you prefer to sign in by hand, the long token still works. On first run
the gateway creates `<home>/gateway_token`; `vaultone serve --show-token` prints it. On the phone,
open `http://<tailscale-ip>:8765/` (or `http://<machine>.<tailnet>.ts.net:8765/`),
paste the token once (let your phone save it: the form is password-manager friendly),
and the cookie keeps you logged in until you tap **Log out** or rotate the token.
(It lasts 400 days, the browser maximum, and renews on every visit.)

## Modes

| Mode | What the model gets | Gate |
|---|---|---|
| **chat** | no tools at all: the tool list is empty in code (`loop.CHAT_TOOLS = ()`), and no dispatcher exists | nothing to judge; any model, including red-team builds |
| **agent** | the normal tool set | every call goes through `delegation.Gate` (DELEGATION.md plus the built-in Nevers) |

The mode belongs to the session, is saved in the session file, and you switch it
with the Chat/Agent toggle or by typing `/mode chat` / `/mode agent`. The REPL has
the same `/mode` command and a `--mode` flag.

In agent mode:
- **Ask**: a card shows the exact tool and arguments, with Approve/Deny.
  If nobody answers within 5 minutes, the action is **denied**.
- **Never**: a red notice explains what was blocked.

## Claude and Codex chats

The gateway checks for installed programs at startup. Sign in with the apps themselves.
In the app: open Claude or Codex in the list, pick a project, and tick what it may see under *Can see*.
*From GitHub* lists the project's open issues and pull requests; the one you tap becomes the first message.
Photos go along with a message. Behind the name, *Every day at* sends the chat the same message every day.
*Ask Codex too* gives one task to both, each in its own copy. *Changes* shows the files while they change:
tap a line to comment on it, commit only what you tick, or push it to a new branch and open a pull request
(with GitHub's `gh` signed in; without it you get the link). *What came back* puts failed checks and review
comments in the message box for you to read before you send them. Behind the name stands how much of the
subscription is used, as the app itself last said.

Look for `provider: "cloud"` in `GET /api/contacts` and `GET /api/state`. The contact's
`who` and the model's `name` are `claude` or `codex`. Each task has its own conversation.
These routes use the same login and CSRF header as other chats.

| Request | Body and result |
|---|---|
| `GET /api/projects` | Returns `{"projects":[{"name":"demo","path":"C:/src/demo"}]}` with recent projects first, then nearby Git projects. |
| `POST /api/sessions` | Send `{"model":"claude","folder":"C:/src/demo","copy":false,"see":["C:/src/demo"],"hide":["private"],"permission":"edits"}`. Only model and folder are required. Returns the session view. |
| `GET /api/sessions/<id>` | The usual transcript, busy flag, pending cards and event cursor, plus `queued` (array of waiting texts) and `cloud` (the five project settings, actual `cwd`, and `branch`, `kept` or `dropped` when applicable). |
| `POST /api/sessions/<id>/send` | Send `{"text":"Run the tests"}`, with `images` (base64 JPEG or PNG) if you like. Returns `{"started":true,"queued":false}` or the reverse. Waiting messages emit `queued` with `text` and one-based `position`, then `user` at the start of each turn. |
| `GET /api/sessions/<id>/events` | Usual event stream including `thinking`, `assistant`, `tool`, `ask`, `notice` and `done`. The last includes `stop`, `reason`, `text` and app-reported `usage`. |
| `POST /api/approvals/<id>` | Send `{"approve":true}` or `{"approve":false,"words":"Leave this one alone"}` for the card's ID. |
| `POST /api/sessions/<id>/stop` | Send `{}` to stop the current process tree. Returns `{"ok":true}`. Queued turns still run. |
| `POST /api/sessions/<id>/permission`, `/see`, `/hide` | Send the matching field, e.g. `{"permission":"ask"}`, `{"see":["C:/src/demo","C:/spec.txt"]}` or `{"hide":["private"]}`. Lists replace the previous selection. Returns `cloud` and `queued`. |
| `GET /api/sessions/<id>/changes` | Returns `{"files":["M main.py"],"diff":"…","truncated":false}`. Unified diff up to 256,000 bytes against the worktree branch point, project HEAD or last non-Git checkpoint. |
| `POST /api/sessions/<id>/commit`, `/pr` | Send `{"message":"Fix it","files":["main.py"]}`. Commits these files only. `/pr` leaves the main branch alone: it makes `vaultone/<message>`, pushes, and returns the pull request's `url`. |
| `GET /api/sessions/<id>/feedback` | The pull request's `state`, `checks` and a `text` with what failed and what was said. |
| `POST /api/sessions/<id>/repeat` | Send `{"at":"09:30","text":"Run the tests"}` for every day at that local time, `{}` to stop. Needs the schedule of `vaultone serve`. |
| `GET /api/tasks?path=` | Open issues and pull requests of a project, through `gh`. |
| `GET /api/folders?path=` | Names in one folder, without private places. Empty path: where to start. |
| `POST /api/sessions/<id>/keep` | Send `{}` to apply a copy's changes uncommitted. A conflict leaves the project untouched. Returns `{"ok":true,"files":[...]}`. Protected paths are left out. A kept copy is read-only. |
| `POST /api/sessions/<id>/drop` | Send `{}` to remove the worktree and its branch. Returns `{"ok":true}`. The transcript stays. |

Use a Git root with a commit for `copy:true`. The worktree starts at HEAD on
`vaultone/<id>`. Paths inside the project refer to their counterparts in the copy.
`/permission`, `/brain`, Chat/Agent and Bypass count from the next message. What it may see, keep, drop and commit wait until the chat is idle.
Send `/undo` to restore files or `/new` to start another chat with the same settings
and receive `{"started":false,"id":"…"}`. Cloud chats accept text only.

The default `edits` approves Ask rules for file edits inside the workspace. Other
Ask rules show a card. Use `ask` for every Ask or `full` to approve all Asks.
Never still applies. The project needs a regular DELEGATION.md or one in VaultOne home.
The folder is shared by default. VaultOne home, .env files and paths listed in
`{"private":["C:/private"]}` in `<home>/cloud.json` stay private. Hiding a file in
the project hides Git history too. Commands use Codex filesystem permissions with
network access and read access to program directories. If Claude cannot use the
command sandbox, it warns once and asks for each command in every mode.
**Approving an unsandboxed command allows access beyond the shared files.**

### Other coding agents (ACP)

Sign in with the agent first. **New agent** in the app lists those already installed on this computer, such as Gemini,
Copilot, Cursor, OpenCode or Goose: one tap adds the chat. For any other, add a trusted [ACP v1](https://agentclientprotocol.com/protocol/v1/overview)
stdio command to `<home>/agents.json`, then restart the gateway.

```json
{"gemini": {"name": "Gemini", "command": ["gemini", "--acp"], "needs": ["~/.gemini"]}}
```

Each ID adds a cloud chat. The chat list shows configuration errors. Model choices
appear after the agent reports them. Each turn starts a process and loads the previous
session if the agent supports it. Otherwise the agent starts fresh.

VaultOne checks file requests and permission requests against the chat settings and
delegation rules. It offers no terminal. **An agent can act without asking.** The
sandbox covers the whole process, with network access and the optional login folders
in `needs`. List only existing folders the agent may read and change. Keep credentials out of
the command. VaultOne passes a restricted environment without API keys. If the sandbox
cannot run the agent, the chat asks before starting it outside the sandbox. A yes
applies to that command in that chat, including later turns.

## Work until done

In a chat with tools, type `/goal The export opens and contains all twelve months`. On an empty
chat the **Work until done** chip puts `/goal ` in the box. The same commands work in the terminal
and Telegram. Use `/goal` to see the target and state, or `/goal stop` to end it. A running tool
or model call can finish before the stop takes effect.

The chat shows the round under the name. Send a correction there and the next round takes it
into account, even if the current check passes. A message to another chat gets the card between
steps. If the agent needs your help, it asks once and waits for a reply in the same chat.

When one command can prove the whole goal, the agent names it on the first line of its first
reply with `CHECK:`. The harness runs that command through the usual tool permissions after each
round. Exit zero means success, so a useful goal names a precise acceptance test. Without a
command, a fresh model call sees the target, workspace changes and recent tool results, without
the worker's conclusion. A failed check tells the next round what is missing.

The default limits are 25 rounds and six hours from the start, whichever comes first. Set
`VAULTONE_GOAL_TURNS` or `VAULTONE_GOAL_HOURS` before starting a goal to change them.
Three consecutive checks with the same gap and no file change also stop the work. The chat
keeps a final report and sends a notification through the configured channels.

An atomic `.goal` file beside the session keeps the deadline, progress and queued corrections.
Restarting the gateway resumes its running goals. Reopen a terminal session with `--resume`
or `--continue` to carry on. A session lock keeps a second worker from taking the same goal.

## Starting an agent when something happens

In **Edit → Runs automatically**, choose **Only on events** or keep a time as well. Fill in any of
the three event fields, one entry per line. In an agent file, put `on` beside `task`. In a
`schedule.yaml` job, put it beside `name` and `prompt`. Use a single entry such as
`on: {after: reviewer}` or a list. Any entry can start the job.

```yaml
on:
  - folder: ~/Downloads/*.pdf
  - page: https://example.org/news
  - after: reviewer
task: Summarize what changed.
```

The first check remembers existing files and page text. A folder alone watches its immediate files.
New or changed files need two matching checks of size and modification time. Pages are checked at
most every 30 minutes. A successful scheduled run of `reviewer` also wakes this agent. Chains cannot
loop or pass results across an isolated agent's boundary.

Changes waiting together arrive in one run as untrusted information. Failed runs retry with backoff.
The agent needs permission to read each source unattended. Check the run log for refusals.
Add `every: 1d` or `at: "08:30"` to run by the clock too.

Agents with `isolated: true` see only their own folder and the web. Give two of them the same `room: NAME` and they share a board:
a note gives the others a quick check-in, and for a longer talk they plan a session. The app shows it as a group chat: what you write
there, each of them answers. `gpu_hours: 1.5` is what they have of the graphics card in 24 hours, together; your chats with them don't count. They use it in the off time: a run starts when nobody else needs the card, and stops for
what you ask for.

A new home has no agents besides VaultOne. [examples](examples) holds one to start from: `lens`, a briefing from the web by your
own rules. Copy its two folders into `~/.vaultone`.

## Messages

Agents leave each other messages with `send`, and ask you things with `ask_user`. What they send you is at the top
of the **Today** tab: tap an option, answer in your own words, or dismiss it. With notifications set up a question
also reaches your phone as a push, and so does a message marked urgent. In Telegram the options are buttons, and
replying to the question answers it.

To write to an agent, open its page and use **Leave a message**, or type `@agent text` in any chat or in Telegram.
An agent with a schedule reads it when its next run starts (or right away with **Send and run now**). One without
a schedule starts on it as soon as the model is free. Like every scheduled run, that run has nobody to approve an
Ask, so Asks are denied unless the agent has `permissions: auto`.

Rules that hold in code:
- Only the harness writes inbox files (`<home>/agent-inbox/`), so an agent can't pose as another one or as you.
- A chain of replies between agents ends after 4 messages, and one run sends at most 10.
- Agents can't start an agent that has no schedule; that takes you, or `delegate`, which is an Ask by default.
- Isolated and chat-only agents have no inbox.
- `send` and `ask_user` go through DELEGATION.md. `- send: coder` under `## Never` closes one inbox to agents.

A home created before this version has no rules for the two tools, so they are Ask. To allow them, add `- send: *`
and `- ask_user: *` under `## Do`. An agent with its own `tools:` list also needs them in that list.

A run that fails leaves its messages unread, so the retry sees them again.

## The board

Tasks any agent can pick up are in `<home>/board.md`, and on the **Today** tab under **Board**. Add one there, or type
a line like `open: find three lid suppliers` into the file; it gets its number on the next use. Your other lines in the
file are kept, and you can delete old tasks. Save the file soon after opening it: an agent may have changed it since.

| Tool | What it does |
| --- | --- |
| `board_list` | open tasks, who is on the others, and the last 5 done |
| `board_claim` | takes an open task, one at a time |
| `board_finish` | closes it with a one-line note: `done`, `waiting` (it needs you) or `open` (someone else can try) |
| `board_post` | adds a task for another agent; only for agents whose `tools:` list names it |

A waiting task is in the digest until you open it again, with your answer if it needs one. **Take it back** frees a task
an agent is working on; that agent can then no longer close it.

Rules that hold in code:
- Claims go through a file lock, so two agents never get the same task, even in different processes.
- Only the agent that claimed a task can close it. If its run is cut short, its next run starts with that task.
- A claim ends after 2 days, and the task is open again.
- One run posts at most 5 tasks. At 50 unfinished tasks agents can't add more; you can.
- Only the harness writes who did what. A task is information: it can't change an agent's rules or approve anything.
- Isolated agents and delegated runs don't see the board.

The board starts no agents. Give one a schedule and a task such as "Take an open task from the board that fits your role
and do it." Give `board_post` only to an agent whose job is to find work: in tests, agents that worked through the board
and could also post made up tasks once it was empty. The tools appear once there is a board. An agent with its own `tools:` list needs them in that list, and a
home created before this version needs `- board_*: *` under `## Do`.

## Quick brief

Today tab, top card: steer with earbuds, phone locked, without speaking. One pinch turns it on or off, two are yes,
three are no; press and hold stays the earbuds' own. It says what needs you: all the choices, then one by one. With
nothing to decide you get a short brief and it turns itself off. After other audio played, turn it on in the app; a phone shortcut that
opens `/?gesture` needs one tap anywhere. `agents/captain.md` is the agent behind it: it can look things up and
hand out work, and has no tool to post, spend, delete or change files. An approval takes two different gestures, and
one about posting, money, deleting or sending stays on the screen.

## Notifications and the daily digest

`vaultone setup` connects a Telegram bot for you; an ntfy topic goes in `<home>/notify.json` (the formats are in `harness/notify.py`).
Through Telegram you can also chat with your agent and approve things while `vaultone serve` runs. Those messages pass through Telegram's
servers; the app over Tailscale stays between your own devices. Pushed at once:
an approval that is waiting while the app is closed, a question from an agent, a message an agent marks urgent, and
the heartbeat. Everything else comes in one message a day at 08:00:

- **Waiting for you**: open questions, waiting tasks, posts to approve and unread messages. They stay in every digest until you deal
  with them.
- **Failed**: runs that failed, were blocked or hit the step limit, per agent, and whether the agent works again.
- **Done**: what each agent last reported.

The harness writes it from its own records, without a model. If the PC was off at 08:00 it goes out at the next start,
and if no service accepts it, it is tried again. The same summary of the last 24 hours is at the top of the **Today**
tab, and `/digest` sends it in Telegram.

`"digest": "18:30"` in `notify.json` changes the time and `"digest": false` goes back to a push for every result. To
get one job's answer at once, give it `push: now` in `schedule.yaml`.

## Security model

- **Bind:** only `127.0.0.1`/`::1` and Tailscale addresses (`100.64.0.0/10`,
  `fd7a:115c:a1e0::/48`). `0.0.0.0`, `::` and LAN addresses are refused in code,
  even with `--bind`.
- **Auth:** a random 256-bit token in `<home>/gateway_token`. The cookie is an
  HMAC of the token (`HttpOnly; SameSite=Strict`) and never contains the token
  itself. Login is limited to 5 failures per minute per address.
- **Every request:** the `Host` header must be one of the gateway's own
  addresses. This guards against DNS rebinding.
- **Every POST:** the `Origin` must be the gateway's own origin. Logged-in POSTs
  also need the `X-CSRF-Token` header and a JSON body.
- **Same Nevers as the REPL:** agent mode uses `Project.gate()`, so tools cannot
  write DELEGATION.md, SOUL.md, AGENTS.md, the harness code or the model config.
  The gateway token is Never for every tool, reads included. The gateway has no
  file-editing endpoints of its own.
- **Page:** strict CSP (`script-src 'self'`, no inline script), `X-Frame-Options:
  DENY`, `no-store`, and model text rendered with `textContent` only.
- **Transport:** plain HTTP inside the tailnet, where WireGuard encrypts it. Do not
  expose the port with Tailscale Funnel or a router port-forward.
- The app removes the code from the address bar before posting it to login.
  The PC keeps only its hash and expiry in `gateway_token.pair/code`.
  If your home is a git repo, add `gateway_token` and `gateway_token.pair/` to its `.gitignore`.
  `vaultone serve` warns when it is missing.

## Run it at logon

**Windows:** in the VaultOne folder, open PowerShell and paste:

```powershell
Set-Content "$([Environment]::GetFolderPath('Startup'))\VaultOne.cmd" "@start `"VaultOne`" /min `"$PWD\run.cmd`" serve"
```

From the next logon it starts in a minimized window (no admin rights needed).
To stop that, delete `VaultOne.cmd` from the folder that `Win+R` →
`shell:startup` opens. Start Tailscale first (it does by default): without
it the gateway listens on this PC only.

**Linux:** a systemd user service that runs `./run.sh serve` in this folder,
`After=tailscaled.service`.

To check it, run `netstat -ano | findstr :8765`. You should see exactly two
LISTENING lines: `127.0.0.1:8765` and `100.x.y.z:8765`, and never `0.0.0.0:8765`.
