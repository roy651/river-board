# river-board on IBM Bob: what the adapter relies on

Every fact `skills/board/agent_bob.py`, `skills/board/board_hooks.py` (on Bob), `board.py init` and `board.py doctor`
use about IBM Bob's shell (Bob Shell 2.0 or later, the `bob` command), with its source. Read on 2026-12-21 from Bob
Shell 2.1.0: its bundled code, `bob.js`, and one recorded Bob session, whose hook inputs are the fixtures in
`tests/fixtures/bob/` (the environment left out). Only the shell was read, not the IDE and not `bob run`. The hooks
river-board installs were run by hand with the recorded inputs. "The board runs Bob" was read from Bob Shell 2.2.0 on 2026-12-22,
from its own guide (`ACP.md` in the npm package), its bundle and live turns.

Sources: B = Bob Shell 2.1.0's `bob.js` (minified, the names below are its own). R = the recorded session. L = live
turns of Bob Shell 2.2.0's `bob acp`. G = its guide.

## What river-board does on Bob

Install: the one line of the README, which runs `python3 <plugin>/skills/board/board.py init --agent bob --yes`. That writes river-board's plugin folder,
`~/.bob/plugins/river-board/`: `plugin.json`, `hooks/hooks.json` (SessionStart, UserPromptSubmit, Stop, PostCompact, each
`python3 "<board_hooks.py>" <start|prompt|stop|compacted> --agent bob`, timeout 10) and the skill `skills/board/SKILL.md` (a
copy of `bob/skills/board/SKILL.md`, made by `bob/make_skill.py`). Bob loads the folder by itself, with no enable
step. A Bob session already open picks it up after a restart. `init --undo --agent bob --yes` removes it. Run init
again after a plugin update: doctor says when the copy is stale. Bob runs the hooks only in trusted folders
(`~/.bob/trustedFolders.json`).

What works: the SessionStart hook hands the board's status and waiting replies to the session, the UserPromptSubmit
hook hands waiting replies with each prompt, and the Stop hook keeps the turn's text (the last assistant message) on
the board. In Bob the skill is `river-board:board` (`/river-board:board`). Explain uses Claude Code's `claude` when
it is installed, else a Bob without tools (see "A turn in which Bob can only answer").

Known limits:

- Replies arrive on the next prompt. Bob's Stop hook cannot continue a session and Bob does not wake an idle session,
  so a reply written while Bob is idle waits until the person types in that session, or the board runs Bob (see "The board
  runs Bob" in the reference). Bob has no waiter, and the
  skill says so: the replies on a Bob session's cards reach it at its next prompt, through the hooks, and only the
  replies on its own cards.
- Session name: in a Bob shell, `board.py` works as the session `bob` (cards it opens get `owner: "bob"`, `status` and
  `check` show bob's cards). On a board another agent opened, Bob is not the home session. A board Bob opens names its
  home session `bob`. A joined folder keeps its joined name. `RIVER_BOARD_SESSION=<name>` in Bob's environment names
  another session. Bob's SessionStart hook, and its UserPromptSubmit hook when it hands something over, say "You work
  on this board as the session bob."
- A Claude Code or Codex session started from inside a Bob command inherits `BOB_SESSION=1`, so its `board.py`
  commands act as `bob`. Set `RIVER_BOARD_SESSION` or pass `--session` to override.
- Doctor: `doctor --agent bob` counts only `hooks_seen.json` entries of Bob (an entry with no `agent` counts as Claude
  Code), so a Claude session's hooks do not make it print ok. Nothing seen: "no IBM Bob hook seen yet". Without
  `--agent` (and on the page) any agent's hooks count.
- Bob's shell has no session id: the hooks note it per folder in `.claude/board/agent_sessions/bob/<12 hex>.json`
  (git-ignored), and `board.py` reads the note of the folder it runs in (`RIVER_BOARD_SESSION_ID` overrides). Two
  Bob sessions in the same folder share a note: the last prompter wins. A note older than 12 hours is not used.
- Trust needed: in an untrusted folder Bob skips every hook without a word. Doctor's "folder trust" line says which:
  a `DONT_TRUST` entry is a problem, a folder with no entry an `info` line. Doctor cannot see `disableGlobalHooks` or
  `security.folderTrust.enabled` in Bob's settings (river-board never reads those files).
- No meters, phone push, claude.ai mirror or waiter steps in the skill. `BOB_SESSION=1` makes a shell Bob's even
  beside another agent's variables.
- A machine with the Codex skill linked at `~/.agents/skills/river-board` shows Bob a second board skill (Bob also
  reads `~/.agents/skills`). Doctor prints an info line, "other skills": "IBM Bob also reads ~/.agents/skills, where
  Codex's river-board skill is, so it lists two board skills", with the fix "Use river-board:board, the one from the
  Bob plugin. On a machine without Codex, init --undo --agent codex --yes takes the Codex skill out."

## Plugin folder

| Fact | Source |
|---|---|
| Bob scans `~/.bob/plugins/*` and `<workspace>/.bob/plugins/*` for plugin folders, and sees new and removed folders as they come and go. | B (`G_i`, `pluginRoots`, `scanDirectory`, `watchRoot`) |
| A plugin folder needs a `plugin.json` that names it: `name` is the only required key, and `disabled` defaults to false. There is no enable step and no marketplace. | B (`h6e`) |
| A plugin's hooks come from `hooks/hooks.json`. Its top level passes through, its `hooks` object is checked strictly: an unknown key or event voids the whole hooks block. Bob expands `${PLUGIN_ROOT}` and makes `plugins/.data/<dir>`. | B (`X_i.readPluginHooks`, `Y_i`) |
| The hooks file has the Codex shape: `{"hooks": {"<Event>": [{"hooks": [{"type": "command", "command", "timeout"}]}]}}`, timeout in seconds. | B, R |
| Plugin skills load only from real `skills/<name>/` folders, named `<plugin>:<name>`, so the skill is a copy and its name is `river-board:board`. | B (`readSkillsContents`) |
| Plugin hooks run only in trusted folders, and only while `disableGlobalHooks` is off. | B (`getHooks`) |
| A hook's command runs through Node's `exec`: `sh -c`, and `cmd /c` on Windows, with the input as UTF-8 on stdin. So on Windows the command names Python's own path, not `python3`. | B (2.2.0, `QBo`), IBM's page on lifecycle hooks |
| On Windows npm installs the command as `bob.cmd`, and Bob runs its own shell commands with `powershell.exe`, or with `$BOB_BASH_PATH`. Read, never seen on a Windows machine. | B (2.2.0, `r9e`), IBM's `bobshell.ps1` |
| Hooks can also come from the user's `~/.bob/settings/settings.json` or a workspace's `<ws>/.bob/settings.json` (the recorded session used the workspace file). river-board writes neither. | B, R |

## Hook inputs and outputs

| Fact | Source |
|---|---|
| Every event's input has `session_id` (32 hex), `cwd` and `hook_event_name`. SessionStart adds `source`, UserPromptSubmit `prompt`, Stop `last_assistant_message`. | R |
| No transcript path, no turn id, no `stop_hook_active`, no model. So a turn's text is the last assistant message alone, and river-board takes the turn's start from the time the prompt was noted. | R |
| Plain text that SessionStart and UserPromptSubmit print reaches the model: the recorded session's last message quotes both. | R |
| JSON `hookSpecificOutput.additionalContext` is parsed for any event. river-board prints plain text. | B |
| Stop cannot continue a turn: its exit code 2 and `decision: block` are ignored. river-board's Stop hook prints nothing. | B |
| A Notification event (`idle_prompt` after 60 s) exists, but it cannot add text to the session. | B |

## Session id and detection

| Fact | Source |
|---|---|
| The shell commands Bob runs get `BOB_SESSION=1` (and `BOB_SUPERVISED`) and no session id. | R |
| A running Bob shows as `node` in `ps` (`bob` is a node script), so the process walk that tells Codex from Claude Code does not find it. `BOB_SESSION=1` decides instead. Checked with a stand-in script, not a running Bob. | B |
| `bob --resume <id>` opens a conversation again. The id is the one the hooks receive and `bob acp` calls the session id. One that belongs to another folder is refused, so the board's line starts in the conversation's folder. Not tried with a conversation the board started. | B (2.2.0), the package's README |
| `bob --version` prints the version (2.1.0 on the machine this was written on). | run by hand |

## Skills and trust

| Fact | Source |
|---|---|
| User skills are read from `~/.bob/skills/<name>/SKILL.md`, workspace skills from `<ws>/.bob/skills`. Bob also reads `~/.agents/skills` and `~/.claude/skills`, and `.agents/skills` and `.claude/skills` in the workspace. A name counts once: the workspace's first, then the home folder's, each time `.bob`, `.agents`, `.claude`. It watches these folders and reads a new, changed or removed skill without a restart. | B (2.2.0, `WorkspaceSkillsManager`) |
| `~/.bob/trustedFolders.json` rates folders `TRUST_FOLDER`, `TRUST_PARENT` (trusts the entry's parent) or `DONT_TRUST`. In an untrusted folder Bob skips every hook and the workspace skills without a word. There is no hook approval prompt. | B |

## The board runs Bob (`bob acp`, Bob Shell 2.2.0)

| Fact | Source |
|---|---|
| `bob acp` speaks the Agent Client Protocol: JSON-RPC messages, one per line, on stdin and stdout. It ends by itself, with exit code 0, when its input closes. | G, L |
| The plugin's SessionStart, UserPromptSubmit and Stop hooks run there. What UserPromptSubmit prints reaches the model, and Stop runs before the prompt's answer comes. | L |
| Its shell and its hooks have no `BOB_SESSION`. The board sets `RIVER_BOARD_AGENT=bob`, `RIVER_BOARD_SESSION` and `RIVER_BOARD_DRIVEN` (the board's folder) for them. | L, B |
| `bob --version` prints the version. The board's server and the installer do not ask that: they read it from the `package.json` of Bob's package (`agent_bob.version_in_files`), so that nothing starts Bob before the first card, but for one case: a conversation of Explain or the overview that could not be deleted is deleted at the server's next start, through `bob acp`. Older than 2.0 the installer installs nothing for Bob. Doctor reads the files too. | run by hand |
| `initialize` gives the version in `agentInfo.version`, on 2.0.7 and 2.1.0 too. Those say `bob/extensions` version 1 and send no follow-up forms. | L, run by hand |
| `session/load` replays the conversation and ends with a `usage_update`; `session/resume` replays nothing and gives no cost. A conversation that is gone answers -32002. | L, B |
| The replay comes before the answer to `session/load`: each prompt as one `user_message_chunk`, each message whole as one `agent_message_chunk`, each tool call as one `tool_call` that is complete already (`rawInput`, output, status). It has no times, no permission requests, no cost of a turn, and nothing of what a prompt hook added. A refused call is `failed` with "Rejected by user" in its output. | L |
| `usage_update.cost.amount` is what the conversation cost so far, over every process, with the currency `XXX`. A turn's cost is the difference. | L |
| A prompt while the conversation runs elsewhere answers -32603 "Internal error" with `data.details` "Task <id> is currently running", at once and with no model call. A lost race for the lock says "is running in another window". | L, B |
| The lock is a lease of 30 seconds that the running Bob renews, so it outlives a killed Bob by up to that long. | B |
| Signed out, `session/new` answers -32000 "Authentication required". | L |
| When the coins are used up, or the plan ended, the turn fails with the error `BudgetExceededError` or `TrialExpiredError`: the name, a colon and an object with `title` and `description`. The card shows the description. Not seen in a turn. | B |
| A tool call is told of as `tool_call` with the status `pending`, before its permission request, then as `tool_call_update` with `in_progress` and `completed`. The board counts a tool as started from `in_progress` on, or once you allowed it. | L |
| When a follow-up form comes back with a choice and other text, Bob's tool gives the model the text only. So the board puts the choice in the text too. | B |
| Bob asks only for what its own approval settings do not allow already (its `approval` key in `~/.bob/settings/settings.json`, "Tool Auto-approval" in the IBM Bob app's Settings; river-board never reads that file). With them open it creates files and runs commands with no request, so none reaches the board. | reported from use, 2026-12-22 |
| `session/request_permission` has `toolCall` (`title`, `rawInput.command` for a shell command) and `options` with `optionId`, `name` and `kind`. Some commands, such as `echo`, need no permission. | L |
| A follow-up question is `elicitation/create` with `_meta["bob/form"]` `followup`, a field `answer` with the choices and a text field `other`. The client has to say it takes forms. | G, L |
| A folder with no trust decision is trusted for the session, and nothing is saved. One marked untrusted is refused. | G |

| `bob acp --auto-approve` approves every tool call but those for which Bob requires a person: a command its check finds risky, one on the ask list, its own folder, outside the workspace when that is not allowed. It holds for the process. The deny list is checked before it. It has no effect in an untrusted folder. | B |
| With it, `echo`, `mkdir ... && touch ... && ls`, `python3 -c ...` and a new file ran with no request. `rm -rf sub && ls -la` still asked, with "Allow once" and "Reject" and no "Always allow", and a follow-up question still came. | L, 2026-12-23 |
| A command that runs goes from `pending` to `in_progress`, then to `completed`, or to `failed` when it exits with an error. One that was rejected goes from `pending` to `failed`. So the list of what ran takes those that were `in_progress`. | L, 2026-12-23 |
| A tool call names its `kind`: `edit` or `delete` for its tools that change files, `read`, `execute`, `search`, `fetch` or `other`. `locations` has the file, from the tool's argument `path`, `file`, `filePath` or `uri`. So the card names the changed files. | B |
| `session/cancel` in the middle of a permission request ends the prompt at once with the stop reason `cancelled`, and the tool call as `failed`. The next prompt in the same process goes on with the conversation: Bob knew what was said before. Told "Your request was allowed: <command>. Go on where you stopped.", it asked for the same command again, with the same arguments and a new `toolCallId`. The same after the process was stopped with the request open and `session/load` in a new one. | L, 2026-12-23 |
| "Always allow" (`allow_always`) is not offered for what always needs a person, such as a risky command. | B, L |

**What you write on a card starts Bob. Each turn costs coins, about 0.1 for a small one, and Bob asks you only for what its own approval
settings do not allow.** The board runs every Bob it can, with no switch: its version has to be 2.2.0 or later.

The switch "Bob works without asking (risky)" (`meta/settings.bobWithoutAsking`) is the person's alone. So are "Explain
with" and "Overview in the morning digest". They are changed on the page, in the settings menu. The server refuses such a
write from `board.py`, Bob's own included, and a restored snapshot keeps the board's present values. This keeps commands apart,
not programs: one that runs as the person can read the server's token and post as the page does.

## A turn in which Bob can only answer (Bob Shell 2.2.0)

Explain and the written overview give Bob texts that teammates wrote, so the turn must not be able to act. Asking the person is no protection: Bob
runs read-only tools, and what its settings approve, without asking.

| Fact | Source |
|---|---|
| A workspace's `.bob/custom_modes.yaml` adds modes. One with `groups: []` gets none of the grouped tools, which are all that read, write, run, browse or start something. Without a group are the follow-up question, registered only for a client that takes forms, and three helpers that find and run MCP tools among those the mode allows: none here, and MCP is off. | B |
| A package can bring a tool without a group, which such a mode lets through. Extensions of others load only with `BOB_EXTENSIONS=true`, which the board leaves out of the turn's environment. IBM's premium packages (for i, Java, Z and more) and the free ones load by what the account has, whatever the environment. What stands against their tools is that the board ends Bob at the first tool call: a tool that needs no approval can have begun by then. No such package was tried. | B |
| A tool the model calls that the mode does not allow is refused (`not_allowed_in_mode`) before it runs. `switch_mode` is in the group `mode`, so such a mode cannot be left. | B |
| `session/new` with `_meta["bob/mode"]` opens the conversation in that mode, and answers -32602 "Unknown mode" for one it did not read. | G, L |
| Told to read a file, write one and run a command, Bob in such a mode called no tool and said it had none. The same order in its own mode `ask` started a read. | L, 2026-12-22 |
| A prompt that holds `$name` of a skill gets that skill's text put in front. The board breaks such names in the text. | B |
| `session/delete` takes the conversation out of Bob's list. It first stops a prompt that runs there, needs no sign-in, and answers the same for an id that is not there. The board deletes the conversation however the turn ended: gone on with later, it would be in a mode with tools. | L, B |
| Bob adds no limit of its own to the length of a prompt; the model's context is the limit. The largest overview input is 40 000 bytes. Not tried with a real Bob. | B |
| An explanation took 5 seconds and cost 0.018. | L |

## The sign-in

| Fact | Source |
|---|---|
| The sign-in is one secret in Bob's own encrypted store, under `~/.bob/settings`, its key in the keychain. Bob checks when it expires at each start, and when it needs a token. | B |
| An expired one is renewed when it has a refresh token. With none (an SSO session without one), or when the server refuses it, Bob deletes the sign-in, and says "Authentication required" from then on. So the first start after it ran out finds it gone, whoever started it. | B |
| A renewed sign-in is saved before Bob goes on. A process killed between the server's answer and that save could lose it, since the old refresh token may be spent. A second Bob that finds its token refused looks in the store for one the other just saved. | B |
| So the board does not kill a Bob that starts or works: it closes its input, on which Bob ends by itself within 0.05 s. It kills one only at a tool call in a closed turn, or when Bob does not end within 3 seconds. | L |

## Not used (so not relied on)

- Why a turn failed: Bob 2.2.0 has no hook event for a turn that ends with an error (its events are `SessionStart`,
  `SessionEnd`, `UserPromptSubmit`, `Stop`, `PreToolUse`, `PostToolUse`, `PreCompact`, `Notification` and `Interrupt`). For the
  turns the board runs itself, the driver says what went wrong on the card.
- Waking an idle Bob session: Bob does not push the end of a background command. The board starts a turn instead.
- A turn's full text beyond the last message: it is in `~/.bob/db/bob.db`, which river-board does not read. Neither
  does it read `~/.bob/settings.json*`, `~/.bob/settings/*` or `~/.bob/google_accounts.json`.
