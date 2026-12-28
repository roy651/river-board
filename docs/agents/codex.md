# river-board on Codex: what the adapter relies on

Every fact `skills/board/agent_codex.py`, `skills/board/board_hooks.py` (on Codex), `board.py init` and `board.py
doctor` use about OpenAI's Codex CLI, with its source. Read on 2026-12-17 from the public documentation and from the
Codex source at tag `rust-v0.178.0` (the latest release then, 2026-12-15).

Codex 0.180.0 was tried on 2026-12-24 on a Mac, with small hooks made for the try, not river-board's own, and then with turns the board ran
itself. "Tried" below marks what was seen there. The fixtures in `tests/fixtures/codex/` are built by hand, `rollout_0180.jsonl` after a file recorded in the try.

The documentation pages under `developers.openai.com/codex/...` redirect (308) to `learn.chatgpt.com/docs/...`; the
URLs below are the pages actually read.

## The sandbox blocks the board (tried)

Codex runs a session's commands in a sandbox. In its mode `workspace-write` they can neither connect to nor listen on
127.0.0.1, where the board's server is. A server started from there could not write outside the project. Codex sets
`CODEX_SANDBOX_NETWORK_DISABLED` for such commands, and `board.py` then says what blocks it, with the two ways a person has:

- Codex asks to run a command outside its sandbox, and the person allows it for `board.py`. That a session asks for this by itself was not tried.
- `codex -c sandbox_workspace_write.network_access=true`. With it the board works. It opens the whole network to every command of that session.

River Board changes neither. Hooks run outside the sandbox: Codex says so on the screen where it asks about them.

## Hooks

Sources: H = <https://learn.chatgpt.com/docs/hooks> (redirect of <https://developers.openai.com/codex/hooks>);
S = <https://github.com/openai/codex/tree/rust-v0.178.0/codex-rs/hooks/schema/generated> (the generated JSON schemas H
links to); R = <https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/core/src/hook_runtime.rs>;
C = <https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/hooks/src/engine/command_runner.rs>.

| Fact | Source |
|---|---|
| Events include `SessionStart`, `UserPromptSubmit` and `Stop` (14 in all). None runs when a turn ends with an error of the service, as Claude Code's `StopFailure` does (`PostModelRequest` runs per request, also for one that is tried again), so the board cannot say why a Codex session stopped. Read again on 2026-12-23. | H |
| User hooks live in `$CODEX_HOME/hooks.json`, `~/.codex/hooks.json` when `CODEX_HOME` is unset; also `/etc/codex/hooks.json`, a trusted project's `.codex/hooks.json`, or inline `[hooks]` in `config.toml`. | H |
| `hooks.json` has a top-level `"hooks"` object keyed by event name; each event holds a list of matcher groups, each group a `"hooks"` list of handlers `{"type": "command", "command": ..., "timeout": <seconds>}`. An optional top-level `"description"`. | H |
| Hooks from several files are combined; the same command in two files can run twice. | H |
| Hooks are on by default (`[features] hooks = false` turns them off). | H |
| A hook that is not managed runs only after the person reviews and trusts its exact definition (`/hooks` in the CLI). A new or changed hook is skipped until trusted. Codex asks by itself at its start: "Folder access" in a folder it does not know, then "Hooks need review" (tried: the questions, not the answers). `/hooks` is for who skipped it. Trust is kept as `trusted_hash` under `[hooks.state]` in the user's `config.toml` (read in the 0.180.0 source), and the app server's `hooks/list` tells it for each hook (tried). | H |
| `matcher` applies to `SessionStart` only (on `source`: `startup`, `resume`, `clear`, `compact`, `fork`); it is ignored for `Stop` and `UserPromptSubmit`. | H |
| A command hook runs with the session's `cwd` as its working folder. | H |
| The command runs through the default shell with `-lc`, so shell syntax and quoting work. | C |
| Default timeout 600 s for these events. | H |
| Every command hook gets on stdin: `session_id`, `transcript_path` (string or null), `cwd`, `hook_event_name`, `model`. | H, S |
| `SessionStart` adds `source` and `permission_mode`. | S `session-start.command.input.schema.json` |
| `UserPromptSubmit` adds `turn_id`, `prompt`, `permission_mode`. | S `user-prompt-submit.command.input.schema.json` |
| `Stop` adds `turn_id`, `stop_hook_active` (true when this turn was already continued by a Stop hook), `last_assistant_message` (string or null: "Latest assistant message text, if available"), `permission_mode`. | H, S `stop.command.input.schema.json` |
| The hook's `session_id` is the session's id (`sess.session_id()`), the same value Codex puts in `CODEX_SESSION_ID` for shell commands (see below). | R lines 174-178, 499-504, 787-793 |
| `SessionStart`: plain text on stdout, or `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "..."}}`, is added to the session as developer context. | H, S `session-start.command.output.schema.json` |
| `UserPromptSubmit`: the same, with `"hookEventName": "UserPromptSubmit"`. `{"decision": "block", "reason": ...}` would block the prompt (river-board never does). | H, S `user-prompt-submit.command.output.schema.json` |
| `Stop`: plain text on stdout is invalid. `{"decision": "block", "reason": "..."}` does not reject the turn: Codex continues with `reason` as the next prompt. | H, S `stop.command.output.schema.json` |
| Exit 0 with no output: nothing happens. | H |
| A plugin's hooks get `PLUGIN_ROOT` and `PLUGIN_DATA`, and also `CLAUDE_PLUGIN_ROOT` and `CLAUDE_PLUGIN_DATA` for compatibility. | H |

The page warns that the transcript format is not a stable interface (H).

## Session id in shell commands

Source: <https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/protocol/src/shell_environment.rs> and
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/core/src/exec_env.rs>,
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/core/src/tasks/user_shell.rs> (lines 170-171).

- Codex sets `CODEX_THREAD_ID` (the thread id) and `CODEX_SESSION_ID` (the session id) in the environment of the shell
  commands it runs. For a main session the two are equal; a hosted child can differ (R, `run_session_end_hooks`).
- Thread ids are UUIDv7 (<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/protocol/src/thread_id.rs>), so
  they match the board's session id pattern `[A-Za-z0-9-]{1,100}`. The documentation's example `thr_123` does not;
  the fixtures use a UUID.
- `ignore_default_excludes` is true by default, so the shell environment keeps variables whose names contain KEY, SECRET or
  TOKEN (read again for 0.180.0). river-board's variables are not affected either way.

## Transcript (rollout) format

Sources: <https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/history/src/lib.rs> (`RolloutLine`, line 701),
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/history/src/rollout_payload.rs> (`RolloutItemWire`),
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/protocol/src/protocol.rs> (`EventMsg`, line 1542;
`TurnStartedEvent`, line 2547; `AgentMessageEvent`, line 2943).

- One JSON object per line: `{"timestamp": "<ISO time>", "type": "<item type>", "payload": {...}}` (the item is
  flattened beside `timestamp`, tagged by `type` in snake case).
- An event is `"type": "event_msg"` with `payload.type` in snake case. A turn starts with `task_started` (alias
  `turn_started`), whose payload has `turn_id`. The agent's messages are `item_completed` events with an `AgentMessage` item, its text in
  `item.content[].text` (0.180.0, tried), and `agent_message` events with `message` in older files.
- A turn that the Stop hook continued keeps its `turn_id` and has no second `task_started` (tried), so its text is that of both parts.
- The files are `~/.codex/sessions/<year>/<month>/<day>/rollout-<local time>-<session id>.jsonl`; a resumed session goes on in its file (tried).
- Older rollouts may be compressed to `.zst` (<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/rollout/src/compression.rs>);
  the adapter reads plain JSONL only and falls back to the hook's `last_assistant_message`.

## Headless mode and resume

Source: <https://learn.chatgpt.com/docs/non-interactive-mode> (redirect of <https://developers.openai.com/codex/noninteractive>).

- `codex exec` prints progress to stderr and only the final agent message to stdout; `--json` makes stdout JSON Lines
  (`thread.started`, `turn.started`, `turn.completed`, `turn.failed`, `item.*`, `error`).
- `--output-schema <file>` asks for a final answer that matches a JSON schema; `-o` writes the last message to a file.
- `--ephemeral` keeps no rollout file; `--skip-git-repo-check` runs outside a git repository; the default sandbox is
  read-only; `--ignore-user-config` skips `$CODEX_HOME/config.toml`.
- With no prompt argument the prompt is read from stdin (`codex exec -`).
- `codex exec resume <SESSION_ID>` or `--last` continues a session. In the terminal it is `codex resume <SESSION_ID>`.

river-board does not use `codex exec` yet: Explain on a Codex board runs Claude Code's `claude` command when it is
installed (see reference.md, Agents). These facts are here for a Codex Explain later.

## Skills

Source: <https://learn.chatgpt.com/docs/build-skills> (redirect of <https://developers.openai.com/codex/skills>).

- A skill is a folder with `SKILL.md`, whose front matter needs `name` and `description`.
- Codex reads user skills from `$HOME/.agents/skills`, and repository skills from `.agents/skills` in each folder from
  the current one up to the repository root. Symlinked skill folders are supported.
- The person mentions a skill with `$<name>` or picks it with `/skills`.
- Tried on 2026-12-28 with 0.180.0, a home folder of its own and a stand-in for the model service: a skill folder that appears in either place, also when `.agents/skills` was not there before, is in the next turn of a conversation
  that runs. The app server says `skills/changed` and lists it with `skills/list`. A skill that goes, or changes, is not told to that conversation. In this try the text for the model had each skill's name and path, without the sentence, also for
  Codex's own skills. Whether that is so with an account was not looked at.

## Plugins and marketplaces

Sources: <https://developers.openai.com/plugins/build/plugins>, <https://learn.chatgpt.com/docs/plugins>.

- A Codex plugin has `.codex-plugin/plugin.json` (or a root `plugin.json`), skills in `skills/<name>/SKILL.md`, and
  hooks in `hooks/hooks.json` by default. Codex "accepts legacy and Claude-compatible manifests" and reads a
  repository's `.claude-plugin/marketplace.json` as a legacy marketplace.
- `codex plugin marketplace add owner/repo`; installed plugins go to `~/.codex/plugins/cache/<marketplace>/<plugin>/<version>/`.
- Lifecycle hooks in plugins are "supported only for plugins installed manually in Codex desktop", and installing a
  plugin does not trust its hooks.

Because of that last point river-board does not rely on a Codex plugin install: `board.py init` writes the hooks to
the user's `hooks.json` and links the skill into `~/.agents/skills`.

## The board runs Codex (`codex app-server`)

Sources: T = tried on 2026-12-24 with 0.180.0 on a Mac, a ChatGPT account. A = <https://learn.chatgpt.com/docs/app-server>. J = the JSON schema
that `codex app-server generate-json-schema` writes for this version. P = the source, `app-server/src/request_processors/thread_processor.rs`.

| Fact | Source |
|---|---|
| JSON messages, one per line, on the standard input and output, as JSON-RPC without its `jsonrpc` field. `initialize`, then the notification `initialized`. `userAgent` holds the version (`river_board/0.180.0 (...)`). It starts in a fraction of a second and ends when its input closes. | A, T |
| `codex login status` ends with 0 when signed in, after 0.02 to 0.17 seconds. It fails with "Not logged in" when signed out, and with other words when it cannot read its settings. Only the first count as signed out, and only in the wait after a press on Sign in: it says them too where a provider of the person's own needs no login, which `account/read` knows (`requiresOpenaiAuth: false`). | T on 2026-12-28, "Not logged in" from the words in the program |
| `account/read` gives `account: null` with `requiresOpenaiAuth: true` when signed out. A turn is accepted all the same, and fails with status 401 after about 20 seconds of retries. | T |
| `thread/start` with no `sandbox` in a folder with no trust decision opens it read-only and notes nothing. With `workspace-write` it notes a git checkout as trusted in the person's `config.toml`, without a question: the whole repository, for a worktree the main one, for a submodule itself. A folder with neither `.git` nor `.codex` is not noted. | T, P |
| A command runs in a process group of its own. Killing the group of the app server leaves it running. When the input of the app server closes, it ends its commands and itself, in about a second. | T |
| `config/read` gives those decisions as `projects.<folder>.trust_level`. | T |
| With a writable sandbox `approvalsReviewer` is `auto_review`: a model answers the requests, and none reaches the client. With `"approvalsReviewer": "user"` they do. | T |
| `thread/resume` keeps `approvalPolicy: never` and `dangerFullAccess` that the conversation was given before. With `approvalPolicy`, `approvalsReviewer` and `sandbox` named, those hold, and the answers to `thread/start` and `thread/resume` say all three. The board reads them back, and names them with each `turn/start` too. | T |
| In `workspace-write` a command can write the project's `.claude` folder, with the board's files. `.git`, `.codex` and `.agents` are protected. So the board keeps what decides over asking outside (`board_trust.py`). | T |
| With `network_access = true` a command in the sandbox reaches 127.0.0.1. `config: {"sandbox_workspace_write.network_access": false}` at `thread/start` and `thread/resume` goes over the person's settings, and the answer says `networkAccess: false`. | T |
| `sandbox: "workspace-write"` keeps `writable_roots` of the person's `[sandbox_workspace_write]`, and goes over `default_permissions` (`:read-only`, `:workspace`, `:danger-full-access` or one of the person's own). So the board looks at both settings and takes the narrower, and `read-only` for what it does not know. | T |
| In a folder marked `untrusted` the asking is `untrusted` by itself: for all but harmless commands. | T |
| An unknown id answers "no rollout found for thread id ...". | T |
| One program per conversation: a second one gets "thread ... already has an active writer", also while the first is idle. | T |
| `item/commandExecution/requestApproval` comes after `item/started` of the same item. `decline` works although `availableDecisions` does not list it: the item ends as `declined` and the turn goes on. | T |
| The other requests: `item/fileChange/requestApproval`, `item/permissions/requestApproval`, `item/tool/requestUserInput`, `mcpServer/elicitation/request`. Of these only the one for a file outside the folder came in the tries. | A, J, T |
| A tool of an MCP server from the person's settings ran without a request. | T |
| Asked for a question to the person, it sent an `agentMessage` with `delivery: "async"` and `questions: [{title, options}]`, and the turn ended without waiting. The answer is the next prompt. | T |
| `turn/interrupt` ends a turn that waits for an answer, and closes the request. | T |
| Commands are given with their shell (`/bin/zsh -lc 'ls'`). `/tmp` is writable in the sandbox. | T |
| `thread/tokenUsage/updated` comes after each answer of the model, with the last one and the whole conversation. `inputTokens` includes `cachedInputTokens`. | T |
| `hooks/list` gives `trustStatus` for each hook, `account/rateLimits/read` the used share of the plan's windows. Neither starts a turn. | T |

Not tried: Windows, Linux, an API key, a used-up limit, more access or an MCP server's tool that asks, a git checkout trusted from the board,
the conversation in a terminal and on the board in turns.

## Status line

Source: <https://learn.chatgpt.com/docs/config-file/config-reference> (redirect of
<https://developers.openai.com/codex/config-reference>).

- `tui.status_line` is an ordered list of built-in item ids (or null to hide it). Nothing documents a status line that
  runs a command with JSON input, so the board's meters cannot be fed on Codex.

## Not documented (so not relied on)

- Waking an idle Codex session when a background command ends. The board's waiter does not work on Codex: replies
  reach the session through the Stop hook (as a continuation) and the UserPromptSubmit hook (as context). In the try,
  `codex queue --thread <session id> --message "..."` started a turn in an idle session that an app server had loaded. The board does not use it: it runs a turn itself, see above.
- A list of installed plugins a tool can read, so the update dot and What's new are not available on Codex.
- The exact `codex --version` output (`codex-cli 0.180.0` in the try); `doctor` shows its first line as it is.
