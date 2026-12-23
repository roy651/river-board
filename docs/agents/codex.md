# river-board on Codex: what the adapter relies on

Every fact `skills/board/agent_codex.py`, `skills/board/board_hooks.py` (on Codex), `board.py init` and `board.py
doctor` use about OpenAI's Codex CLI, with its source. Read on 2026-12-17 from the public documentation and from the
Codex source at tag `rust-v0.178.0` (the latest release then, 2026-12-15). Nothing here was checked against a running
Codex: Codex is not installed on the machine this was written on, and the fixtures in `tests/fixtures/codex/` are built
from these documented shapes, not recorded.

The documentation pages under `developers.openai.com/codex/...` redirect (308) to `learn.chatgpt.com/docs/...`; the
URLs below are the pages actually read.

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
| A hook that is not managed runs only after the person reviews and trusts its exact definition (`/hooks` in the CLI). A new or changed hook is skipped until trusted. Where trust is stored is not documented. | H |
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
- By default the shell environment drops variables whose names contain KEY, SECRET or TOKEN (exec_env.rs; the config
  reference below says the default of `ignore_default_excludes` is true). river-board's variables are not affected.

## Transcript (rollout) format

Sources: <https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/history/src/lib.rs> (`RolloutLine`, line 701),
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/history/src/rollout_payload.rs> (`RolloutItemWire`),
<https://github.com/openai/codex/blob/rust-v0.178.0/codex-rs/protocol/src/protocol.rs> (`EventMsg`, line 1542;
`TurnStartedEvent`, line 2547; `AgentMessageEvent`, line 2943).

- One JSON object per line: `{"timestamp": "<ISO time>", "type": "<item type>", "payload": {...}}` (the item is
  flattened beside `timestamp`, tagged by `type` in snake case).
- An event is `"type": "event_msg"` with `payload.type` in snake case. A turn starts with `task_started` (alias
  `turn_started`), whose payload has `turn_id`. The agent's messages are `agent_message` events with `message`.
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
- `codex exec resume <SESSION_ID>` or `--last` continues a session.

river-board does not use `codex exec` yet: Explain on a Codex board runs Claude Code's `claude` command when it is
installed (see reference.md, Agents). These facts are here for a Codex Explain later.

## Skills

Source: <https://learn.chatgpt.com/docs/build-skills> (redirect of <https://developers.openai.com/codex/skills>).

- A skill is a folder with `SKILL.md`, whose front matter needs `name` and `description`.
- Codex reads user skills from `$HOME/.agents/skills`, and repository skills from `.agents/skills` in each folder from
  the current one up to the repository root. Symlinked skill folders are supported.
- The person mentions a skill with `$<name>` or picks it with `/skills`.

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

## Status line

Source: <https://learn.chatgpt.com/docs/config-file/config-reference> (redirect of
<https://developers.openai.com/codex/config-reference>).

- `tui.status_line` is an ordered list of built-in item ids (or null to hide it). Nothing documents a status line that
  runs a command with JSON input, so the board's meters cannot be fed on Codex.

## Not documented (so not relied on)

- Waking an idle Codex session when a background command ends. The board's waiter does not work on Codex: replies
  reach the session through the Stop hook (as a continuation) and the UserPromptSubmit hook (as context).
- Where hook trust is stored, so `doctor` cannot tell whether the hooks are trusted, only whether they fired.
- A list of installed plugins a tool can read, so the update dot and What's new are not available on Codex.
- The exact `codex --version` output; `doctor` shows its first line as it is.
