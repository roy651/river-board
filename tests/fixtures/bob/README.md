# IBM Bob fixtures

Recorded from one real Bob Shell 2.1.0 session on 2026-12-21 (a hook that wrote each payload it got on stdin), with
the recorder's environment block left out and the session's folder replaced by PROJECT, which the tests replace by
their project folder:

- `session_start.json`: SessionStart, `source` startup.
- `user_prompt_submit.json`: UserPromptSubmit, the first prompt.
- `stop_hook.json`: Stop after that prompt. Its `last_assistant_message` quotes the marker lines the SessionStart and
  UserPromptSubmit hooks printed, which shows that plain text printed by those two hooks reaches the model.

Bob's payloads have no transcript path and no turn id. The session id is 32 hex digits.
