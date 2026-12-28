# river-board on Antigravity: what the adapter relies on

Every fact `skills/board/agent_antigravity.py`, `board_driver.py` (for Antigravity), `board.py init` and `doctor` use about Google's
Antigravity on the command line (`agy`), with its source. Tried on macOS with a private account: `agy` 1.6.2 on 2026-12-22, and 1.6.2 to 1.6.4 on
2026-12-24 (it updated itself in between). Not tried: Windows, Linux, a business account, the desktop app.

Sources: L = live turns of `agy acp`, `agy -p` and the terminal. D = the documentation on antigravity.google. S = the schema of the Agent
Plugins specification 1.1.0 (agent-plugins.org). V = `agy plugin validate`.

river-board reads nothing under `~/.gemini`, where the sign-in, the settings and the conversations are.

## The account

| Fact | Source |
|---|---|
| On a private account Google uses what is written to improve its products and to train, and people may read it. The switch is "Enable Telemetry" in `/config`, always off for a business account. In the app it is under Settings, Account. Google's page on this setting: https://antigravity.google/docs/settings#data-collection-settings | D (terms) |
| Running the unmodified program through its own interfaces, such as the Agent Client Protocol, is allowed. Using its sign-in elsewhere is not. | D (terms) |

The board says the first of these in four places: the installer, the connection check, the i of the session's tab, and the question at
"Antigravity works without asking (risky)".

## The plugin folder and its hooks

| Fact | Source |
|---|---|
| A plugin folder in `<project>/.agents/plugins/<name>/` loads by itself, with its hooks and skills, in `agy acp`, in `agy -p` and with no question about trust. A skill is listed under its own name, so the board's is `/board`. | L |
| Skills are also read from `~/.agents/skills` (since 1.5.16) and from `.agents/skills` in the workspace, not from `.claude/skills`. In `agy acp` a skill folder that appears, changes or goes while a conversation runs is so in its next turn, also when `.agents/skills` was not there before. The model gets the name, the path and the sentence, and reads the file with its own tool. | 1.6.4 on 2026-12-28, with a home folder of its own and a stand-in for the model service; its changelog |
| `hooks.json` in the plugin's root has `$schema` and `hooks`, an object of events, each a list of `{command, args}`. No other key is allowed. No shell reads the arguments. | S, V, L |
| Such a plugin loads "while the enable-agent-plugins-spec and enable-agent-plugins-spec-1-1 flags are on". Google can turn that off. A turn the board runs then stops with "Install river-board's hooks", since nothing was handed over. | V |
| Inputs: `hook_event_name`, `session_id`, `cwd`; UserPromptSubmit adds `prompt`, Stop `continuation_active`. No text of the turn. | S, L |
| Outputs: `{"additional_context": text}` for SessionStart and UserPromptSubmit, `{"decision": "continue", "reason": text}` for Stop. All three reached the model. | S, L |
| SessionStart runs at the first prompt of a new conversation, after UserPromptSubmit, and not when a conversation is loaded. | L |
| The shell of a session has `ANTIGRAVITY_CONVERSATION_ID`, the same id as the hooks' `session_id`, and `ANTIGRAVITY_ROOT_CONVERSATION_ID`. | L |

## The board runs Antigravity (`agy acp`)

| Fact | Source |
|---|---|
| Protocol 1. `initialize` gives the version. The program ends by itself in half a second when its input closes. | L |
| A new or loaded conversation is in the mode `default`, which asks "before edits and commands, per your permission settings". The terminal starts in `auto`, which does not. The board sets `default` with `session/set_mode` all the same. | L, D |
| Signed out, `agy -p` opens the login page in the browser by itself and asks for a code that only its own window takes. So the board asks `agy login --status` before each start, and starts nothing when that says no. | L, 2026-12-28 |
| `agy login --status` ends with 0 when signed in, after 0.4 to 0.9 seconds. It ends with 1 both for "not signed in" and for "could not verify saved credentials", as without a network. So only the words "not signed in" count as signed out. | L, 2026-12-28 |
| `session/load` replays the conversation before it answers. An unknown id answers -32002, and signed out is -32000. | L, D |
| A tool call is told of as `in_progress`, then `pending`, then `session/request_permission` comes. Nothing ran before the answer. The options are Allow (`allow_once`) and Deny (`reject_once`). | L |
| "Antigravity works without asking (risky)" rests on that: the conversation stays in `default`, and the board answers each request with the option of the kind `allow_once` (`board_allow.py`). Its own mode `auto` was not tried, and what it lets through is Google's to change. | L for the request and the answer |
| The kinds of tool seen in a request: `execute`, with the command, and `edit` and `read`, with the file in `locations`. The board also allows `delete`, `move`, `search` and `fetch` of the protocol, and asks about any other kind. | L, and the protocol's schema |
| A command is in `rawInput.CommandLine`, beside `WaitMsBeforeAsync` and `toolSummary`. | L |
| `agy usage --json` gives, for each group of models, a bucket for the `5h` and the `weekly` window with `remaining_fraction`, what is left of it, and `reset_time` where some is used. It takes no model turn. The usage panel reads it. | L |
| After Deny the prompt ends with `end_turn` and no text, and no Stop hook runs. A prompt that says so makes it go on. | L |
| A question is `elicitation/create`. The message is "The agent has a question."; the question is the title of the field `q1`, and `q1_other` takes words. Several questions are `q1`, `q2`, ... in one form. It reads both the choice and the words. | L |
| The prompt's result has `usage.totalTokens`, with what came from the cache. There is no price. A small first turn takes about 20,000. | L |
| Two programs can have one conversation open. Neither is refused, and the turn of one of them is gone afterwards without a message. | L |
| Every program that has it open holds `~/.gemini/antigravity-cli/conversations/<id>.db` open: `agy acp`, and `agy --conversation <id>` in a terminal, there already on its first-run screen. The file is let go when the program ends. | L |
| A command that takes longer than `WaitMsBeforeAsync` goes on in the background. | L |

## A used-up quota

| Fact | Source |
|---|---|
| The words the board looks for in an error: "quota limit", "quota reached", "quota exhausted", "exhausted your quota", "out of quota", "usage limit reached" and `RESOURCE_EXHAUSTED`. Which of them `agy acp` answers with, and whether as an error at all, was not seen. When none fits, the ask is "Antigravity could not finish", with its own words. | The texts inside the program, 1.6.4 |
| `agy usage --json` gives what is left of the five-hour and the weekly limit, and when they reset, with no turn. | L |

## Why Explain and the written overview do not run through it

Their texts can come from a teammate, so the turn must have no tool at all, as Bob's mode with no tool groups has none.

| Fact | Source |
|---|---|
| Its modes are `default`, `accept-edits`, `auto` and `plan`. None is without tools: in `plan` it wrote a file and ran a command after Allow. | L |
| `agy -p` with rules that deny commands, files and addresses still had `search_web`, which can send a text out. | L |
| `agy -p` with an agent of its own that has no tools, and the same rules, still had `manage_task`. Such an agent was not tried in `agy acp`, where the board could end the program at the first tool call. | L |

## Not tried

The switch "Antigravity works without asking" with the real program (its tests use a stand-in), a turn typed in a terminal beside the board (the terminal stood at its first-run screen), a used-up quota, images in a prompt, a signed-out
turn, a very long conversation.
