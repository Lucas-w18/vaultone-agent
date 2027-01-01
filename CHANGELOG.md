# Changelog

## 0.5.0 (not released yet)

- **Claude Code or Codex on the computer is enough to start.** One question, and the app opens in your browser, logged in, with both as chats. `vaultone app` opens it again. No model and no key needed.
- **Setup is careful with what is there.** Running it again keeps your other models, and a download that breaks off changes no settings. A file that arrives with the wrong size is not accepted.
  A key for one service is never sent to another server, and a key or login code is no longer written to the screen by an error or a first start.
- Schedules: a time that happens twice or not at all when the clocks change is met once, two jobs of one name each get their turn, and `vaultone wake --once` leaves the work to a schedule that already runs.
- **The app no longer gets stuck when the connection does.** Send works even when the first request of the page got lost, a chat comes back by itself after the app restarts, and a button that failed can be tapped again.
  Two taps on one switch no longer end in an error, and closing the app does not wait for a voice. What goes wrong is kept in `errors.log`, and `vaultone report` names it without quoting your chats.
- **The studio works on a new install.** Games, animations and the clip editor use the model you have. Without one that sees, or without Godot for a game, it says so in one sentence and at once.
  An installation of ComfyUI that stopped halfway goes on when you start it again.
- **A new install starts with VaultOne alone.** `@lens` no longer runs by itself on a new computer: it is an example in `docs/examples`. Agents you already have stay.
- A sealed agent's files are also left out when another agent searches or copies the whole home.
- Ctrl+C at a question, a mistyped folder or an agent that doesn't exist is answered in one sentence, and every help text names `vaultone`.
- **A room for sealed agents.** With the same `room:` they share a group chat with you. A note there is a quick check-in for the others, and they plan sessions to talk. `gpu_hours:` is their daily time on the graphics card, used while nobody else needs it.
- A new install's app says what is so: no model yet, nothing planned, and an empty chat greets you again after a reload.
- A self-test at night stops the moment you write, and is done again after.
- A film, an edit, a reel or a download that was interrupted is picked up whole, and a render that took too long is really stopped.
- **Models see a picture the way you do.** A phone photo arrives upright, a drawing on a transparent background no longer turns black, and "top middle" is the top middle.
  A tap in the app while a film is being made no longer ends the film.
- **One odd answer of a model ends nothing.** The story writer, the film, the phone editor and the clip editor ask again or go on without it. They used to stop, some of them after an hour of work.
- A message to Claude Code or Codex starts at once in a large project: checking what they may see took 4 seconds in a folder with 112,000 files, now 0.6.
- **A connector (MCP) that hangs, floods or dies no longer holds a chat up**, and one with a broken tool list leaves the others alone.
- Nothing is lost when two things happen at once: two agents that edit one file, two chats that start in the same second, and a stop right after a tool ran.
  A reply that arrives damaged or a summary that was cut off is said, instead of quietly losing words.
- A scheduled job that was interrupted goes on with its own chat, never with that of a job with a similar name. `every: yes` is refused; it ran every second.
- After the clock was set back, a program that had died no longer keeps the graphics card's line waiting. In the first minutes after the computer starts, the phone hears of questions too.
- `vaultone --continue` opens the chat you used last in that folder, and a skill saved by Windows Notepad is found.
- After a lost connection the app shows each answer once. Two phones that change settings at the same moment both keep their change, and past chats with Claude Code or Codex stand under their own name.
- **A damaged file stops nothing.** A test breaks every file VaultOne keeps in eleven ways (cut off, zeros after a power cut, the wrong kind) and opens every screen after it. Small files are written whole or not at all.
- A message you sent while the graphics card was busy is still in the chat after a restart, and half an emoji from a model no longer locks a chat.
- While one chat waits for your approval, the others go on answering.
- A dead link in the agent's browser no longer stops the next page.
- A typo in `schedule.yaml` costs only the jobs in that file, not every agent, and `errors.log` names it.
- An agent can show what it drew in the chat: an SVG file, or a whiteboard it keeps as strokes, with `![a pine](pine.svg)` in its answer.
- A command that only looks may open an agent's file; changing one stays Never. Back puts an open project picker away, and a terminal restart that fails says so.
- A brand-new project can be committed from the app, an ended helper job can be removed, and a browser or connector that died is started again.
- The studio list no longer wipes what you are typing when it refreshes. Text files in older encodings are read everywhere, and a file that can't be read is never written over.
- Two tasks started together in one folder both get an undo point, and a task that waits for the graphics card says so. `vaultone scout` without internet says that, not "nothing new".
- A taken port, a broken settings file or a missing model is said in a sentence, not in a page of code.
- **Any other coding agent that speaks [ACP](docs/GATEWAY.md#other-coding-agents-acp)** can be a chat too. **New agent** lists the ones already on your computer, one tap adds them; for any other, one entry in `agents.json`.
- An approval card for a file shows the edit itself, red out and green in.
- Answers in the app are formatted: code with a copy button, lists, tables, links. Claude's words appear while it writes them.
- **Claude Code and Codex in your chat list**, on the subscriptions you have. Pick a project, tick what they may see, watch the steps, answer questions in the chat.
  Start from a GitHub issue or pull request, or send a photo. Comment on a changed line, commit, open a pull request and send failed checks back. Let a chat do the same job every day at a time you pick. Give one task to both and keep the better one. The folder's own AGENTS.md or CLAUDE.md counts for all of them. See what is left of your limits. On Windows the limit on what they see is held by the system (Codex's own sandbox), not by asking them nicely.
- `vaultone helper "task"` runs Codex by default or Claude Code with `--with claude` in a disposable Git clone. Both show their steps and pause for Ask rules. Review the changes and keep them uncommitted or drop the copy.
- **Fixed: `vaultone-gate on codex` could hold nothing back on Windows.** When the gate was written with its full path, Codex never started it and said nothing.
  Run `vaultone-gate on codex` again in each project and accept the hook under `/hooks`. Claude Code was not affected.
- The first start is three questions and then a first result: it looks through a folder of yours and says what is in it.
  Every question comes before the model is downloaded, and copies and old versions in the folder are shown at once, without any AI.
- A long chat is summarized from inside the chat, so facts from long files and logs are kept.
- **Folder map**: ask an agent to map a folder of work. It writes one short page that says where things are and which copy counts, as a draft for you to accept. It moves and deletes nothing.
- Share an agent and its skills with `vaultone share NAME`. Install with `vaultone bring NAME.zip` and review the printed schedule before adding it back.
- Use [VaultOne in your editor](docs/mcp.md#vaultone-in-zed) with `vaultone acp`. Follow edits, approve actions and resume chats.
- Connect a phone with one scan from `vaultone pair`, setup, or **System → Connect another device**. Each code works once for five minutes.
- **Work until done**: `/goal` and what must be true at the end. It goes on round after round, also after a restart, and is not believed when it says that it is done: a command it named must
  pass, and a fresh look at the files and results must agree. Write to correct it on the way. It stops when it is done, when you say so, after 25 rounds or 6 hours, or when three checks find no progress.
- Agents and scheduled jobs can now start when a file arrives or changes, a page changes, or another agent finishes successfully.
- **The app opens like a messenger.** Your agents are contacts, each with a dial that turns while it works, one chat with each, and approvals written as a
  sentence. Steps fold into one line; model, mode, bypass, schedule, runs and files are behind the name. VaultOne, the one that does everything, stands on top.
- **Go back to an earlier message**: tap one of yours, and the chat goes on from before it, with the files as they were then if you want. What was said stays in the chat's file.
- **"From now on without asking"** on an approval card allows that one command, file or website, as a line in your own rules. System, Your rules lists them and takes them back.
- A long web page is read in parts, and a part says that it is one. It was cut at 20,000 characters and the rest could not be reached.
- An agent that makes the same call three times with the same result is told so, instead of going round until its steps are used up.
- **A message to one chat waits its turn** while another is answered; it was refused before.
- **Teach it a task**: tap "Teach it a task", do it once on the PC, tap Done. It saw which buttons you pressed and what the fields said in the end, never keys or passwords. You read
  that before you send it, and it becomes a skill.
- **It learns after each conversation, not once a day.** Ten minutes after you stop writing it reads what is new, corrects its picture of you
  (a newer wish replaces the old line, and the last version stays next to it in `USER.md.bak`) and can merge two learned skills that do one job.
  In a long chat it goes on where it stopped; before, it read the beginning again and never saw the rest.
- **`vaultone lessons`**: your own chats as training data, for a memory or a judge of your taste that belongs to you. One file on your PC, written
  only when you ask. What cloud models wrote is left out.
- **Setup connects Telegram** as the quick way to your phone: paste the bot's token, send it a message, say that it is you.
- **Bypass permissions**: a switch under the main chat. On, it never asks, works in any folder and runs commands as you. Off when you install. Your agents keep their own rules, and keys and the rule files stay closed.
- **You go first.** When you write in the app or start a video, whatever the graphics card is doing stops within seconds, an agent's thought or a
  render, and goes on by itself when you are done. Measured while a model studied pictures: the card was free after 0.2 seconds, the answer there
  after 3, and the job went on 45 seconds after the last answer. Two homes on one PC share the line with `VAULTONE_CARD`.
- **The phone editor has ten looks.** Words, first line, colour, stickers and the cut at the story's turn belong together: plain, highlighter,
  sing-along, one huge word, comic, torn paper, diary, cinema, camcorder, breaking news. The local model picks the one that fits and takes another
  than last time; name a style in your wish and it takes that. New: the film can stand still to introduce somebody by name, and five more cards
  (notes, locked phone, search, receipt, a level that runs out).
- **Copy the style of a reel from the phone.** Send a link or a file and an idea: pace, look and motion are measured, a real topic is looked up on
  the web by the local model, and the new film is written as one story. It never worked from the phone before.
- **`vaultone-gate test`**: 167 saved attacks against your own rules, with what gets past. Nothing is run. The starter rules stop more.
- The app's menu begins with the one that does everything, and says what each agent is for. Choosing it switches to Agent.
- A failed job can be tried again as it was, says plainly why it failed, and shows what it is doing while it runs. Every video has a cover.
- Films: a 3D plan that can't be untangled is tried once more with everybody tied to their chair.
- `generate_image` can give only the thing itself on a transparent ground.
- A wrong kind of value sent to the app gets an answer instead of a crash.

## 0.4.1

- Permission gate: rules for `bash` hold for Claude Code's PowerShell too (`git push` went through there). A file that may never be read stays
  closed to every command, search and connector that names it, `git -C x push` counts as a push, rules may use Claude Code's own names
  (`Bash`, `Read`), and `vaultone-gate on` and `doctor` show each line that looks like a rule and is none.
- `vaultone clip` and `vaultone flight`: the clip editor and the endless flight as commands, so they work after the one-line install.
- A settings file that can't be read ends in a sentence that names it, also a `.env` written by Windows PowerShell. `vaultone report` no longer
  fails on the very thing it should report.
- Without a model, or with the server off, the answer says what to do. `vaultone run` says when it waits for the graphics card.
- The phone app shows an error where the connection used to close without a word.
- Claude models read an agent's earlier steps from the prompt cache.
- `vaultone flight`: a few pictures become one camera flight without a cut, and with `--loop` one that never ends. The local model picks where the
  camera flies in, the video model gets both pictures as first and last frame, and a take that cheats with a cut is measured and filmed again.
- Edit my clips: send your own videos and one sentence, from the phone app or with `vaultone clip`. The local model watches every clip, writes
  the script and picks the moments; the voice, the captions, what pops up and the music follow. iPhone HDR keeps its colours. `edit_model` in `media.json`
  names the model that writes.
- Films and their edits end properly: the music stops on a beat and rings out, the last look lasts, and the narrator's voice comes down at the end of a
  sentence instead of hanging in the air. The opening text stays off a mouth, and a caption waits for the first sound.
- The 3D plan of a film no longer sends somebody through a closed door or into a sofa because the next shot begins there.
- Hands-free voice in the app: one tap, and you talk with your agent. It hears when you are done, reads the answer aloud while it is still being written, and
  goes quiet the moment you speak. Nothing is approved by voice: a step that needs your OK still shows its card, even in a chat that approves by itself.
  Over plain http a browser gives no microphone. Echo on a real loudspeaker is not measured yet.
- `desktop`: the agent reads and operates ordinary Windows programs through Windows' own accessibility controls, without your mouse and without pictures.
  It asks before every press, in plain words ("press Send in Outlook"), looks again after you answered, and never reads a password field. Calculator,
  Explorer, Paint and a form were tried; a normal window is read in under a third of a second.
- `vaultone-gate`: your DELEGATION.md also works inside Claude Code and Codex, as a hook that checks every call. It only makes them stricter. Tried in both
  apps: protected files, forbidden commands and pushes were stopped, ordinary edits went through. `vaultone-gate on` sets it up in the folder you stand
  in: starter rules, the hook, and a look at what it stops. An agent that wants to change the settings the hook stands in needs your yes.
- A draft of an open format: [The agent is a folder](docs/AGENT-FOLDER.md). What exists already (AGENTS.md, skills, MCP) stays as it is; rules, trials and
  receipts are the parts we add.
- A scheduled agent goes on after a crash or a power cut: same session, once, and it looks first whether its last call went through. What it is about to do
  is written down before it does it.
- A skill's trial result is kept in the skill's own folder and shown by `vaultone skills`: on which model it helped, and by how much. It lapses when the
  text changes.
- `sampling` in models.yaml: what a model's card asks for besides the temperature (top_p, top_k, min_p). A server's own defaults are rarely the card's.
- The phone app's lists open about three times faster when there are many chats or files: only what is shown is read.
- code-video can draw a history with cut-out dolls: `film-dolls`, a 55-second true story with crowds and camera moves, made without a graphics card.
- code-video has a new film to start from: `film-frame`, a history or a making-of in one fixed frame, with cuts that follow the voice.
- `vaultone scout` also watches for new thinking models that fit a 16 GB card, and leaves out re-packed copies of old ones.
- Music follows the tempo, key and meter you name: they go into the model's own fields. Before, every piece was asked for in C major and 4/4.
- Films: a shot that was refused once is drawn from the person, the product and the place, not again from the same picture, which kept people in one pose.
- macOS: ffmpeg is taken from `brew install ffmpeg-full`, because the plain one draws no captions.

## 0.4.0

- Installing needs nothing first, not even Python or git: the one-line installers bring their own Python and make `vaultone` a command.
- The first start sets itself up with three plain questions, and tries the model before it says it is done.
- Setup picks the model for your computer: it reads the graphics card, memory and disk, looks up today's open models with their independent test
  scores and downloads, and offers the best in the right compressed size, a faster one, and one without refusals. It gets the model and
  llama.cpp, checks both downloads, and starts the server when it is needed. Any other server or service works as before.
- `vaultone media setup` gets the best pieces for pictures, video and music on this computer, and ComfyUI, on one yes.
- `vaultone bring` plugs in what other tools already have on this computer: MCP connectors, agents, instructions, and models from LM Studio.
- Setup says so when another program fills the graphics card: a model that has to share is many times slower.
- `vaultone report` prints what is needed to help when something goes wrong, without anything private, to paste into an issue.
- A new README: what it does, what you can bring, how to make it yours.
- `vaultone skills` shows what it knows; `vaultone skills add owner/repo` gets skills from GitHub into `~/.agents/skills`, which is read now too.
  Downloaded skills are never trusted: their scripts ask first.

- When an agent does a job for another, its answer comes with a receipt written by code: files written, commands that failed, pages opened, what was
  refused. In a first comparison this caught 4 of 5 false "it's done" claims; before, none.
- A no can say what you want instead, on the phone and in the terminal. The agent follows it at once, and the learning pass keeps it if it holds
  beyond that job.
- docs/COMMON-GROUND.md: what all of this is building towards, and how each connection is measured.

## 0.3.0

- The 3D plan can stage a cat, a dog and a mouse: they walk, run, sit, lie down and eat on four legs (`body` in the cast).
- Films are written with more and bigger turns between good and bad, and have to be understood without sound. A product in one starts as a riddle, is
  seen in glimpses, and gets its long look when the story turns on it.
- Films: a shot without a movement guide is filmed from its still alone (with the character sheet in view a seated man melted and stood up); the 3D dummy
  wears only the actor's own outline; captions have a dark edge and are never two at once; a mouth that should fall open is no longer told to stay closed.
- One room for every shot of a filmed-looking film: the widest still is carried through the 3D plan into every other camera, the actors and the things on the
  table are put back in, its colours are taken over, and a shot that got worse by it keeps the still it had.
- A product gets a sheet like the characters: close-up, front and back on grey, made from its own photo (the back is drawn until there is a photo of it).
  Films draw the product from the sheet, and an inspector compares every still with the real thing and has a wrong one drawn again.
- A film's 3D plan moves like a film: eased cameras and bodies, whole heads, no jumps; it says itself what is wrong with a move.
- The graphics card has a real line. You are next, then what you asked for, then agents, and self-tests fill the time that is left; within a kind, who came
  first goes first, and nobody waits for ever. Before, whoever happened to ask at the right moment got it. System shows what the last day went to.
- One conversation, many roles. `take_role` lets a session work as any of your agents: it reads that agent's instructions, notes and folder and keeps its
  own permissions. Agents are for the work that goes on without you. Sealed agents can't be played. To let it switch without asking, add `- take_role: *`
  under Do in DELEGATION.md.
- The chat can start what was only a button: a reel copy, an animation or a game (`studio_start`, asks first), and tell how it is going (`studio_jobs`).
  A first conversation opens able to act.
- "Copy a reel" takes a pasted link (optional extra `reels`, uses yt-dlp: one public video, no account; each site's own terms apply).
- A real product can be part of a film: `<home>/products/<name>/` holds its photo and size, the story is written around it and every shot shows the thing itself.
- Character sheets: the face is a close-up on plain grey, whatever the picture model put behind it.
- Send a reel and get its style. "Copy a reel" sees how a video is made (filmed, toy world, flat drawing, paper, moving words ...), what its hook, stake, turn and
  payoff are, and writes a new story in that style with three hooks; one tap opens it in the Animation room. Long reels are watched to their end.
- The toy town has a road, vehicles with drivers and cargo, and captions in pairs. It says which line is too long, where the silence is missing and which spoken line
  was cut off.
- Four faults that cost whole tasks. `grep` with a folder or braces in `include`, or a path that does not exist, said "(no matches)" for text that was
  there. A second empty reply later in a run ended it as done. A dropped connection to the model server, or a 429, 502 or 504, ended the run; it is asked again now.
  On Debian and Alpine the login shell took the virtualenv, Go or Rust off PATH.
- Voices lie on their lips in the finished film. The mix dropped the silence before a voice, so lines were heard seconds early although every take was in
  sync; the finished film itself is measured now. The film look no longer darkens or tints faces.
- Animations in code get a voice-over: `narrate.py` puts each line on its scene and lowers the music under it.
- Videos in code start from finished films to rewrite (an explainer, numbers, a launch, a map, a paper collage) on one small library, motion.js. The renderer
  names amateur work: words too small or too faint, moves without easing. `filmed.py` makes a shot that looks filmed, in Blender with scanned CC0 things.
- Films keep their people. Everybody gets a chart (face, body from the front, from behind) and a head turned the way each shot needs it; things the
  story is about get one too ("props"). A still is drawn over the 3D plan first, then one pass makes everybody in it the person of their chart, small
  figures in an enlarged cut-out. While a shot is filmed the faces, the things and the empty place stay in view of the video model. The actor pass
  uses FLUX 3 Klein and is off until it is switched on (docs/MEDIA.md); without it the older face step is used.
- Films are finished: shots matched to one picture, a film look, one loudness, music that makes room for voices and may come in with a later shot.
  A sound belongs to the shot as it plays, not as it was planned.
- Spoken lines are checked: the harness listens (Whisper) whether the words of the script are said, compares two takes, and films a speaking shot from
  its still alone. Three drafts of a close-up, and the one most like the actor stays.
- The depth of the 3D plan goes in with 16 bit: with 256 greys the steps were drawn as planks on walls and rings round heads. Rooms have a ceiling.
- A plan says what the faces show, and a shot in which nobody speaks says so. Shots about a thing with nobody in them are framed on that thing.
- The 3D plan of a film can be opened on the phone and changed by hand: walk around the set with one or two fingers, push people and furniture
  over the floor, turn them, give them a pose and a walk, choose how close and from where the camera looks, its lens and its move, or take the
  camera itself and put it somewhere. The film's own picture is live in a corner; a tap swaps the two. The crew checks every change, and whoever is
  moved is moved on both sides of a cut. Saving builds the mock-ups again; only stills whose first frame changed are drawn again.
- The 3D plan of a film can be watched from outside: the film camera on its path, what it sees, and its own picture in a corner. The finished
  still is stuck to the set piece by piece, each person and block with its own cut-out, so the video model follows a camera that really
  moves, through arcs of 60 degrees instead of 35.
- `*` inside quotes (`python -c "from x import *"`) is no longer taken for a wildcard, unless something in the command expands it.
- A long run no longer dies of a full context. The server's own count of each request corrects the estimate that decides when to shorten,
  and a request that is still too long is shortened and sent again. It used to end the run, or leave no room for an answer.
- A run that hits its step limit is asked once more for its answer: what is done, what is not, what comes next.
- `read_file` shows a file that does not fit as its start and an outline of the rest with line numbers, to jump to the right part.
- Three refused calls in a row no longer end a run: the agent is told to leave it and finish; it ends after six.
- Long runs stay fast. A run that outgrew the context was shortened a little at every step, and each time the server read the whole
  conversation again, up to 7 minutes with pictures. It is now shortened deeply and rarely: 9 times instead of 82 in a 120-step run.
- A reply that hits the length limit is no longer taken for a finished answer: the agent carries on from where it stopped.
- `view_image` can show an `area` of a picture enlarged, for small text and details.
- A command with a wildcard is refused only when the wildcard really reaches a protected file, not because it could.
- docs/providers.md: the llama.cpp settings that take a model reload in a long conversation from 59 to 7 seconds.
- `vaultone eval`: 18 real coding tasks (debugging across files, a crash from a log, a spec to implement, a
  refactor that must not change behavior, a search through 30 modules, a config edit that keeps comments, a
  question answered from the repo, a speed fix under a time limit, a thread race, an API migration across six
  files...) run headless in fresh homes and are checked by hidden tests the agent
  never sees. Each task ships a reference solution, and the test suite proves every task fails as given and
  passes when solved. Results go to `<home>/evals/results.jsonl`.
- `vaultone improve`: the harness rewrites its own working rules from its failures and keeps a change only when
  the eval suite improves. Tasks whose result changed are rerun with both versions so a lucky run does not count,
  and a candidate that names anything from the tasks is refused unscored. `--apply` writes the kept rules into
  `<home>/AGENTS.md`.
- `vaultone eval --suite swe`: real Django and SymPy bugs from SWE-bench Verified, without Docker.
  `--setup-swe N` downloads the task list, repositories and Python versions, and keeps only tasks whose tests fail
  before the real fix and pass after it on this machine. A run that goes online or opens the answers does not count.
  Not an official leaderboard score: a subset, in environments built locally.
- `vaultone improve --suite swe` learns from half of those tasks and keeps new rules only if they also hold up on the
  other half. The model writing the rules also sees the tool errors your own agents hit most often.
- A file tool given a wrong path answers with where a file of that name is. Items inside a list argument are checked
  before a tool runs, so a wrong value comes back as a clear message instead of a `KeyError`.
- `web_fetch` keeps a site's cookies across redirects; shops such as AliExpress failed with "too many redirects".
- Commands can no longer freeze an agent. One that left a server running held the call open, and even the time limit
  did not end it. The call now ends when the command does, the server lives on after the run, and the limit holds.
- Long output keeps its start and its end, where the error is, and says where the whole of it is saved. Before, only the
  start was kept. The sandbox reports a command's own exit code, not 1 for every failure.
- A wrong tool call never ends a run. Common other names (`cmd`, `file_path`, `old_str`), numbers written as text and
  limits over the maximum are understood; anything else is answered with what the tool takes.
- `read_file` says which lines it did not show and how to go on, and refuses pictures and binary files with a reason. An
  edit that finds no match shows the closest place as it really is.
- Hooks can no longer hold up a tool call with something they leave running, and every video step has a limit.
- `vaultone run --trajectory FILE` writes the run as an ATIF trajectory, complete after every step, for Harbor,
  Terminal-Bench and harness leaderboards.
- Lips stay in time when the voice is shorter than the clip: the video graph adds the silence itself. A voice that ended
  0.1 seconds early scored 2 in the lip-sync check; the same voice with silence after it scores 8, in 12 of 12 takes.
- `vaultone run --lean`: a coding run with nobody to ask, on six tools and a page of instructions.
- `examples/harbor/vaultone_agent.py` runs VaultOne in Harbor, for Terminal-Bench and other container benchmarks.
  `scripts/smoke_lean.py` proves an install in seconds: a whole headless run against a made-up model, no GPU.
- The copy taken before a turn is skipped when a folder holds more than 500 MB. Videos and model files made a run wait for it.
- `thinking_in_history: true` in models.yaml gives a model its own earlier thinking back between steps.
  Most of these come from what Hugging Face found in 150,000 agent runs (huggingface/oppi).
- `film_brief`: the film crew. A plain idea becomes a production brief (cast, place, light, lens, film stock, beats, sound),
  and the brief becomes the text each model's makers ask for: one flowing paragraph for LTX, a direct instruction for
  Qwen, a fixed order for Ideogram. Character sheets are a large face, front and back on grey, the small face painted out.
- A dictionary of the trades: about 290 terms from film light to game feel, each with what it looks like and when to use it.
  `vaultone word camera goes around the person` answers "arc shot"; the crew uses it by itself.
- 16 camera moves as rigs on the 3D stage, by name: arc 180, crane down, pendulum, selfie and the rest.
- `vaultone scout` and `scout: 1d` in schedule.yaml: what is new at the frontier and could be used here, next to what runs
  now. It suggests and never installs.
- `film_from_3d` keeps the pictures it refuses, so you can see what was wrong.
- `film_from_3d`: build a shot from simple 3D blocks, and it becomes film with the same camera move, places and timing.
  The image model turns the first frame into a still, a check makes sure everyone stands where the 3D scene has them,
  then the video model paints over the 3D clip's own movement. The
  code-video skill has a ready stage with people, props and a camera in millimetres (`scripts/blockout.html`).
- `vaultone improve --evolve HOURS`: a longer search for better working rules with GEPA (MIT, `pip install gepa`). It
  keeps a family of rule sets, writes new ones from the reasons tasks failed, and goes on where the last night
  stopped. Its best set still has to win on tasks it never saw before it is kept.
- An agent that starts a render in the background no longer thinks beside it: the model waits until the picture is done.
  Loaded side by side, the model read 20 tokens a second instead of 2,000, and both the agent and its render timed out.
- A model pushed partly out of the GPU is loaded again, also when a reply never came; closing ComfyUI alone left it slow.
- The gate follows a changed rule at once. It went by the file's timestamp, so a rule set to Never right after another
  change could still be allowed until the next edit.
- `web-games` skill: polished 2D and 3D browser games in one folder that opens from a link, deep guides read only when
  needed (from majidmanzarpour/threejs-game-skills, MIT), and a script that plays the game and says what is broken.
- A Hugging Face card in the System tab, for models that ask you to agree to their terms first.
- Your rules, on the phone: what agents do on their own, what they ask about and what they never do, in plain words. A
  tap changes that one rule in DELEGATION.md; `vaultone permissions set` leaves comments beside their rules now too.
- A sandboxed agent that loads a skill gets its scripts in its own folder. Its account can't open the installed ones, so
  every skill with a script failed there.
- Only a person's message makes a long run step aside between steps. Two agents that did it for each other would read
  their whole conversation again at every step.
- A session without a tool list starts with the everyday tools. Studio, browser and Facebook tools wait on a shelf that
  `find_tools` fetches from in one call, so a plain question no longer carries their descriptions.
- The harness notices when a llama.cpp model runs far under its own best speed, which means something pushed it partly
  out of the GPU, and makes room: it closes an idle ComfyUI or loads the model afresh, at most every ten minutes.
- After a command an agent ran, an idle ComfyUI is shut. Left on the GPU it pushed part of the language model out, and
  long prompts were read at 300 tokens a second instead of 2,100.
- Pause agents, a button beside the GPU meter. The agent that is running finishes its step, frees the GPU and waits;
  your chats and what you make in Studio still run; Resume lets it go on at the next step.
- The System tab says who is using the GPU and what for: an agent and its current step, your chat, a Studio job or a
  script by name. A chat that has to wait says the same.
- A scheduled agent gives the model up between steps when someone is waiting. A phone message used to wait for the
  whole shift.
- Tokens per second is the writing speed the server measured. It used to include loading the model and waiting.
- The System tab shows the model llama.cpp has loaded; it only asked Ollama.
- `code-video` skill: animated videos written as a web page and drawn frame by frame into an MP4, for moving type,
  product promos, explainers and diagrams, with real clips and photos inside. Half a minute for 16 seconds, no GPU.
- Shot controls in the phone studio. Product photo has pictures to tap for angle, distance, light and mood; Clip has
  the named camera moves. Product photos get the Z-Image texture pass as well.
- `make_ad` gives Ideogram stills the Z-Image texture pass too, lightly enough to keep the product's own surface.
- `make_ad` no longer fails at its report, after rendering, when a lip-sync take misses its bar.
- `vaultone run` waits its turn for the model and gives way between steps. It used to load its model on top of whatever
  a scheduled agent was doing, which could fail that agent or slow both to a crawl.
- The terminal chat, reworked for daily use. `vaultone <folder>` starts it in a folder and `--continue` picks up that
  folder's last chat. Replies appear as they are written, edits show as colored diffs, and each turn ends with its
  steps, time and context used. Ctrl-C stops a turn and keeps what it did; a crash loses one step instead of the turn.
  Approvals can be given for the rest of the chat (`git commit`, one tool), never for posts or connectors. New: `/new`,
  `/compact`, `/diff`. It takes turns with your scheduled agents for the model, and leaves it free while you decide.
- The phone's agent chats stream their replies too.
- A connector (MCP server) runs only for the agents that use it. One with a `tools:` list gets exactly the connector
  tools it names; other chats load them when needed with `find_tools`. Before, every agent started every connector, and
  one with 22 tools added 9000 tokens to each request.
- `tests/test_overhead.py` keeps the harness light: a budget for what it adds to each request and to its own start.
- The size of the tool list now counts when a long session is trimmed or summarized, so it no longer overflows.
- `edit_file` matches text across lines in files with Windows line endings.
- A model server that is busy swapping models (HTTP 503) is waited for instead of failing the run.
- The gateway loads all its code at start, so updating the files under a running gateway can't break its tools.
- A terminal on the phone (System tab): a real shell on the PC, as you, with color, Ctrl-C, full-screen programs and a
  row for the keys a phone lacks. It keeps running when the phone disconnects. PowerShell on Windows
  (`pip install "vaultone[terminal]"`), your shell elsewhere. Off unless `<home>/terminal.json` says
  `{"enabled": true}`, a file no agent can write; only the logged-in phone reaches it, through the gateway's token and
  CSRF checks. What you type is not logged. Uses xterm.js (MIT).
- Context as a tree. A session starts with a map: the folder's top level, the list of notes, skills and agents. It opens
  the rest when the task leads there. Agents keep notes by topic in `<home>/memory/`, and only each note's first line is
  loaded, so what one project needs no longer fills every chat.
- The terminal chat runs its commands as you. Agents stay in the sandbox account.
- `vaultone doctor`: one command that checks the Python version, the home, models.yaml, every local model server
  (up, and serving the models that point at it), API keys (present, never printed), permissions, agents, MCP servers,
  ComfyUI, ffmpeg, the GPU, the gateway and disk space, with a one-line fix for each problem. Exit code 1 on a failure.
- Agent memory stays readable as it grows. Each file under `memory:` gets a share of the model's context (6000
  chars before, about 26000 on a 64k model), and a file over its share shows its start and its newest end instead
  of only the end, so a long `self.md` or `STATE.md` no longer loses its top. Before a scheduled run, a journal
  (a memory file named `*journal*` or `*log*`) over 24000 chars has its older entries condensed by the agent's own
  model into a section at the top; the entries are appended word for word to `<name>.archive.md` first, and a
  failed summary leaves the file unchanged.
- `write_file` takes `append: true`, for journals and logs. Agents without it wrote side files such as
  `journal-append.md` and never merged them.
- ComfyUI is found without `media.json` in `VAULTONE_COMFY_DIR`, the home folder, Desktop, Downloads and the root
  of C:, D: and E:, as well as the old `C:\ai` default.
- llama.cpp's broken-tool-call error ("does not match the expected peg-native format") is retried like Ollama's.
- The terminal chat and `vaultone run` snapshot the workspace before each turn, like the phone app and scheduled
  agents, and the terminal has `/undo`. A turn after an `/undo` that found nothing to undo is now always undoable.
- `"detail": false` in `notify.json` keeps message text off the ntfy relay: the phone gets the title only.

- A task board that agents and you share, in `board.md`: agents claim a task and close it with a one-line result.
  Claims go through a file lock, so two agents never take the same task. An agent whose run was cut short gets its
  task back in its next run, and a claim ends after 2 days. A task that needs you shows up in the app and the daily
  digest. Only agents whose `tools:` list names `board_post` can add tasks. Homes made before this version need
  `- board_*: *` under `## Do` ([docs/GATEWAY.md](docs/GATEWAY.md#the-board)).
- A pip install ships every template: 0.2.4's wheel left out `agents/lens.md` and `lens/lens.md`, so `vaultone
  init` made a home without @lens. A test now builds the wheel from a clean copy and checks.
- Remote MCP servers: an `mcp.json` entry with `"type": "http"` and a `url` connects over Streamable HTTP, with
  optional `headers`. `${VAR}` and `${VAR:-default}` in any field come from the environment, as in Claude Code.
  An old SSE-only entry is named in a warning instead of skipped silently.
- A Claude Code subagent file works as an agent: `description` is kept, `tools: Read, Grep, Bash` maps to the
  harness tools, and `model: inherit` (or a Claude model name) runs on your default model.
- Hooks copied from Claude Code's settings work unchanged in `hooks.json`: their matchers (`Bash`, `Edit|Write`)
  match the harness tools, and a PreToolUse hook can block with Claude Code's JSON (`permissionDecision: "deny"` or
  `decision: "block"`) as well as with exit code 2. An "allow" adds nothing: hooks only refuse.
- Codex's `AGENTS.override.md` wins over `AGENTS.md` in the same folder.
- `make_ad` is a pipeline of named stages over one job record, pinned by tests that record every graph, check and
  ffmpeg call. The models folder defaults to `VAULTONE_AI_DIR/models`; set `VAULTONE_MODELS_DIR` or the paths in
  `media.json` to keep another.
- One daily digest instead of a push for every result: what waits for you, what failed, what got done, at 08:00 or
  when you choose. Approvals, questions, urgent messages and the heartbeat still push at once. The last 24 hours are
  also at the top of the Agents tab and behind `/digest` in Telegram. `"digest": false` in `notify.json` keeps the
  old behavior ([docs/GATEWAY.md](docs/GATEWAY.md#notifications-and-the-daily-digest)).
- A scheduled run that hits the step limit or is blocked now says why. Before, it ended without telling you.
- Messages. Agents leave each other work with `send`, read at the start of the recipient's next run, and ask you
  with `ask_user`: the question goes to your phone with its options as buttons, and the answer is there when the
  agent wakes. Write to an agent with `@agent text` in any chat or Telegram. Reply chains end after 4 messages, a run
  sends at most 10, isolated agents are left out, and every send passes the gate. Homes made before this version need
  `- send: *` and `- ask_user: *` under `## Do` ([docs/GATEWAY.md](docs/GATEWAY.md#messages)).
- `harness wake` picks up new and changed schedules without a restart, as `harness serve` already did.
- Windows: commands and hooks run in Git Bash even when the WSL launcher (`WindowsApps\bash.exe`) comes first on PATH.
  Under WSL a hook with a Windows path never started, and the call it guarded went ahead. With no Git Bash, the
  PowerShell fallback now passes on a hook's exit code 2, so its refusal counts.
- A `PreToolUse` hook that can't start blocks the call and says why, instead of being skipped.

## 0.2.4

- README: why I built this.
- `@lens`, your window to the internet: a new home ships `agents/lens.md` and `lens/lens.md`. @lens follows your
  rules every 12 hours and writes a briefing where every item has a source, the rule that kept it and the other
  side, plus what it dropped and why.
- A relative `workspace:` in an agent file is a folder inside the home (`workspace: lens`).
- One `VAULTONE_AI_DIR` default (`harness/paths.py`); the review contact sheet finds ffmpeg on Linux too.

## 0.2.3

- The gate keeps every tool, read-only ones included, out of credential stores: SSH keys and config, AWS, Azure,
  GnuPG, kube, the GitHub and gcloud CLI configs, git and npm credentials, and browser logins and cookies; and
  blocks commands that ask for stored tokens (`gh auth token`). Until now, reading most of them outside the
  workspace was only an Ask, so it ran under `--yes`. `tests/test_poisoned_skill.py` runs a poisoned skill with
  every Ask approved.
- README: where VaultOne is going. An AI layer on your device, between you and the internet: thought stays open,
  action is gated.
- `harness.reviews` keeps every ad review (score, the AI tells it found and the frames they refer to): the training set for a local ad judge.
- The ad Studio warns before rendering when the script claims a material (real flowers, leather, solid wood,
  gold, waterproof, handmade...) that the product details contradict or never mention (`harness.claims`).
- New `ad-edit` skill and review scripts (continuity, limb review, mask edges, product stills).
- `serve` and `wake` name agents whose folder the OS sandbox can't open.

## 0.2.2

- On PyPI: `pip install vaultone`.
- `vaultone --version`; help and messages use the `vaultone` name.
- The chat starts in terminals without a Windows console (Git Bash, mintty, pipes) instead of crashing.
- Headless `run` says which actions needed approval and were denied, and how to allow them.
- When Ollama rejects a model's broken tool-call JSON (HTTP 500), the call is retried like any malformed call.
- README: the gate demo up front and what hardware each part needs.

## 0.2.1

- Security: games written by agents were served from the gateway's own origin, so their scripts could
  read the app's CSRF token and approve their own Asks. They now load from a per-game capability URL under
  a sandbox CSP (opaque origin, no cookies).
- Default `DELEGATION.md` refuses `bash` commands that touch `.env`, `id_rsa` or `.pem` files, matching the
  file tools' Never rules.
- The OS sandbox says plainly when it can't open a workspace instead of passing on a bare "Permission denied".
- `godot-games` skill: child nodes draw over their parent's `_draw()`.
- Product training is marked experimental.

## 0.2.0

- `vaultone` command (same as `harness`); package metadata.
- Phone app **Create** card with one section per output: ads, product photos, clips, voiceovers, images, music,
  3D models (TRELLIS.2, viewable in the app), product LoRA training (Musubi Tuner) and Godot games that the
  harness checks, bot-tests and exports for the web.
- Paste a store or supplier page link instead of photos.
- Downloads use the phone's share sheet.
- `harness setup` wizard, `harness permissions` (presets and single rules), headless `harness run --json`.
- Media paths configurable with `VAULTONE_AI_DIR` / `VAULTONE_MODELS_DIR`; CI on Windows and Linux.
- Ideogram is off by default (its licence is non-commercial); turn it on in `media.json` if your terms allow.

## 0.1.0

- First public release: delegation gate, persistent agents, phone gateway, local video-ad pipeline.
