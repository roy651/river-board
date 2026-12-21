# Scenario tests

The unit suite checks river-board's code piece by piece. A scenario test checks a change the way a person meets it:
real Claude Code conversations type `/river-board:board`, start their waiters, and work on boards. The runner checks
what they leave behind: the board's files, `board.py`'s answers, the conversations' transcripts and, with Playwright,
the page.

A run costs model turns and minutes, so scenarios run only when the person approves them. `tests/check.py` runs the
unit suite first, then proposes the scenarios a change touches.

## Running

From the plugin folder (`plugins/river-board`):

```
python3 tests/check.py                                   # unit suite, then the proposed scenarios (nothing runs)
python3 tests/check.py --objectives O2,O4                # also the scenarios that cover these objectives
python3 tests/check.py --no-units --run skill-loads      # run named scenarios (after the person's yes)
python3 tests/scenarios/run.py list
python3 tests/scenarios/run.py run not-listening --keep  # keep the scratch folder and transcripts for a look
```

The named scenarios run at the same time, each in its own scratch folder; every line of the output starts with its
scenario's name, and each scenario ends with the minutes it took.

Needs: `claude` signed in, `screen` (ships with macOS), `lsof`. For the page checks, Node with Playwright for Node:
set `NODE_PATH` to the `node_modules` folder holding `@playwright/test`. Without it those checks are reported as
SKIP, not as passed.

## What a scenario uses, and what it leaves

- A scratch folder under the system's temp folder, holding the project folders (`proj-a`, ...) and `home`, the boards'
  registry (`RIVER_BOARD_HOME`). The person's own boards are not read or written.
- Each conversation runs `claude --setting-sources project,local --plugin-dir <this checkout's plugin>` in a detached
  `screen` session, so the marketplace install of river-board (enabled in `~/.claude/settings.json`) is not loaded.
  The runner prints `screen -r <name>` for each, to watch one while it runs.
- The system prompt names this checkout's `SKILL.md`, `topics.md` and `board.py` by their full path, except in
  `skill-loads`, which checks that Claude Code finds the skill by itself. Every scenario checks that each `board.py`
  command its conversations ran was this checkout's.
- `RIVER_BOARD_NO_BROWSER=1`: `board.py start` opens no tab in the person's browser. `RIVER_BOARD_NO_METERS=1`: the
  SessionStart hook leaves the person's status line and `~/.claude/river-board/` scripts alone.
- The variables of a Claude Code session the runner may run in (`CLAUDECODE`, `CLAUDE_CODE_*` but the sign-in ones)
  are not passed on, so a scenario conversation is not taken for a child of that session.
- Claude Code asks whether to trust each new scratch folder; the runner answers yes. It keeps that answer in
  `~/.claude.json`, which the runner does not edit: those entries name folders that no longer exist.
- At /exit Claude Code asks what to do with the running waiter; the runner takes the default, "Exit and stop
  tasks", as a person pressing Enter does. A permission prompt stops the scenario: the conversations may use only the tools in `harness.ALLOWED_TOOLS`.
- At the end, the runner ends the conversations, stops the scratch boards' servers and waiters (only processes
  running this checkout's scripts from inside the scratch folder), and deletes the scratch folder and the
  conversations' transcripts under `~/.claude/projects`. With `--keep`, the folder and transcripts stay.

## The scenarios

| Scenario | Objectives | Turns, minutes (measured 12-21, sonnet) | What it checks |
|---|---|---|---|
| `record-and-fallback` | O1, O2 | 1, 1 | the session record after `/river-board:board open`; the board found from a folder with no board; exit 5 on a board without the conversation's record |
| `second-session-and-move` | O2, O3, O4 | 4, 2 | a second conversation as `bee`; `board.py sessions` home first with resume commands; a card moved to `bee` wakes it; `bee` kept after its conversation ends |
| `not-listening` | O2 | 1, 2 | after the conversation ends, `sessions` says last heard, and the page marks the session not listening a minute later |
| `skill-loads` | O5 | 1, 1 | `/river-board:board open` loads this checkout's skill with its folder and argument, with no hint in the system prompt |

The objectives are those of the session-aware board design (O1 find the right board, O2 one visible record per
session, O3 bring sessions back, O4 cards follow sessions, O5 updates reach running conversations, O6 test beside the
live board).

## Adding a scenario

A module in this folder with `NAME`, `OBJECTIVES`, `COVERS` (plugin paths, `fnmatch` patterns, that make
`check.py` propose it when they change), `TURNS`, `MINUTES`, optionally `HINT = False`, a docstring whose first line
says what it shows and whose steps say what it checks, and `run(box)` (see `harness.Box`). Add its module name to
`SCENARIOS` in `run.py`. Check outcomes on files and `board.py`'s output, not on the conversation's wording.
