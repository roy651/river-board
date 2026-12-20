# Codex fixtures

Built by hand from Codex's documented shapes, not recorded from a running Codex (Codex was not installed where they
were written). Sources, at Codex `rust-v0.178.0`:

- `session_start.json`, `user_prompt_submit.json`, `stop_hook.json`: the hook inputs, with the fields the generated
  schemas require (`codex-rs/hooks/schema/generated/*.command.input.schema.json`) and the documentation's field list
  (https://learn.chatgpt.com/docs/hooks). The session id is a UUID, as Codex makes them (`protocol/src/thread_id.rs`).
- `rollout.jsonl`: a rollout file as `RolloutLine` (`history/src/lib.rs`) and `EventMsg` (`protocol/src/protocol.rs`)
  serialize: `{"timestamp", "type", "payload"}`, with `event_msg` events `task_started` (`turn_id`) and
  `agent_message` (`message`). The `response_item` and `turn_context` lines stand for the other line types the
  adapter skips; their payloads are trimmed.

The `model` values are placeholders. PROJECT is replaced by the test's project folder; `transcript_path` is relative to this folder.
See docs/agents/codex.md for every fact and its URL.
