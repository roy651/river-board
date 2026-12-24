"""Writes bob/skills/board/SKILL.md, the board skill for IBM Bob, from the Claude Code skill.

Made the way codex/make_skill.py makes the Codex skill: the Claude Code text (skills/board/SKILL.md) is not reworded,
only the agent's name and tool names change, by the replacements in RENAMES, the sections in LEFT_OUT are dropped,
the waiter's steps are rewritten to the hooks' path by WAITER_STEPS (Bob has no waiter: replies arrive on the
person's next prompt), and the section in bob/skill_preface.md goes after the front matter. Run it after a change to either file:

  python3 bob/make_skill.py

tests/test_agent_bob.py fails when the file it writes differs from the one in the plugin. `board.py init --agent bob`
copies it into Bob's plugin folder.
"""

import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SOURCE = PLUGIN / "skills" / "board" / "SKILL.md"
PREFACE = PLUGIN / "bob" / "skill_preface.md"
TARGET = PLUGIN / "bob" / "skills" / "board" / "SKILL.md"

# In order. The skill keeps the name `board`: Bob names a plugin's skill <plugin>:<skill>, so it is river-board:board.
# The lowercase `claude` of the data (`who: "claude"`, claude_ids.json) and claude.ai stay as they are.
RENAMES = [
    (r"`/board\b", "`/river-board:board"),
    (r"`CLAUDE_CODE_SESSION_ID`", "Bob session id (noted by the hooks)"),
    (r"\bClaude Code\b", "IBM Bob"),
    (r"\bClaude\b(?!\.ai)", "Bob"),
    (r"the Bash tool with `run_in_background`", "the shell tool, in the background"),
    (r"this skill's folder", "the board's scripts folder"),
]

# Sections Bob skips (the preface says so): no meters, no claude.ai artifact tools, no phone push.
LEFT_OUT = ["Connected on the page", "Session meters", "Board on the phone", "Phone push"]


# The steps that start, restart or stop the waiter, each found once in the Claude Code text (the maker fails when one
# is gone, so a change to SKILL.md cannot bring a waiter step back unnoticed), and what Bob's skill says instead.
WAITER_STEPS = [
    (", add them only when the person agrees, and start `board.py wait --session <name>`.",
     ", and add them only when the person agrees. Replies arrive on your next prompt."),
    ("7. Start the waiter (see \"Wake-up\").", "7. Replies arrive on your next prompt: there is no waiter to start (see \"Wake-up\")."),
    ("the waiter runs as `wait --session <that name>`, and", "the session works as `<that name>`, and"),
    ("5. Start the waiter (see \"Wake-up\").", "5. Replies arrive on your next prompt: there is no waiter to start (see \"Wake-up\")."),
    ("""After `/board`, the session runs `python3 <this skill's folder>/board.py wait --session <name>` from the project
folder as a background command (the Bash tool with `run_in_background`). `<name>` is this session's name (see
"Several sessions on one board").""",
     """There is no waiter: replies arrive on your next prompt. The plugin's UserPromptSubmit hook hands this session what
waits for it with the person's next prompt, and its SessionStart hook at a session start, in the lines below. `<name>`
is this session's name (see "Several sessions on one board"). Where a line below says the waiter ends, read it as
what the hooks hand you."""),
    ("- On every wake: stamp `seenAt` on the replies and `dueHandled` on the due cards, start the waiter again, then act on",
     "- On every wake: stamp `seenAt` on the replies and `dueHandled` on the due cards, then act on"),
    ("""- After a plugin upgrade, stop the running waiter and start a new one: a waiter started by an older version does
  not know due times.""",
     """- After a plugin upgrade, run `board.py init --agent bob --yes` again, so the plugin folder has the new hooks and
  this skill. The one line that installs river-board (`install.sh`) does both."""),
    ("- Run one waiter per session at a time. Only the main session runs it, not a subagent.",
     "- Only the main session handles what the hooks hand over, not a subagent."),
    ("""- It ends with exit code 2 and says so when the session's process is gone. If it ends with any other error, say so
  once in the chat and start it again, except for the two refusals in the next bullet.""",
     "- There is no waiter, so its exit codes do not apply; the refusals in the next bullet apply to every board.py command."),
    ("""  do not start the waiter again under that name, and ask the person for this session's name.""",
     """  and ask the person for this session's name."""),
    ("""Stop waiting on the board: do not start the waiter again, and
  say so in your next reply.""", """Stop working on the board, and
  say so in your next reply."""),
    ("- Start the waiter again right after the `seenAt` stamps, before acting on the replies (see \"Wake-up\").",
     "- Stamp `seenAt` before acting on the replies (see \"Wake-up\")."),
    ("5. Run `board.py start` and start the waiter.", "5. Run `board.py start`."),
    ("""- Each session runs its own waiter with its own name, and it wakes only for replies on that session's cards. The
  server refuses a second waiter under a name that already listens.""",
     """- Bob has no waiter: the replies on a Bob session's cards reach it at its next prompt, through the hooks, and
  only the replies on its own cards."""),
    ("""It has written `meta/mirror.pollHandled` for that slot itself, so start it again
  at once, and read the page as "Board on the phone" says.""",
     """It has written `meta/mirror.pollHandled` for that slot itself. The phone
  page needs Claude Code (see the section "On IBM Bob" above)."""),
]


def without_waiter(text):
    """The text with each waiter step of WAITER_STEPS rewritten."""
    for old, new in WAITER_STEPS:
        if text.count(old) != 1:
            raise SystemExit("bob/make_skill.py: a waiter step is not found once in SKILL.md: " + old[:60])
        text = text.replace(old, new)
    return text


def without_sections(text, titles):
    """The text without each `## <title>` section, from its heading to the next `## ` heading."""
    for title in titles:
        start = text.index("\n## " + title + "\n") + 1
        end = text.index("\n## ", start) + 1
        text = text[:start] + text[end:]
    return text


def skill_text(source, preface):
    text = without_waiter(without_sections(source, LEFT_OUT))
    for pattern, replacement in RENAMES:
        text = re.sub(pattern, lambda match: replacement, text)
    end = text.index("\n---\n", 4) + len("\n---\n")  # the end of the front matter
    return text[:end] + "\n" + preface + text[end:].lstrip("\n")


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(skill_text(SOURCE.read_text(encoding="utf-8"), PREFACE.read_text(encoding="utf-8")), encoding="utf-8")
    print("Wrote " + str(TARGET))


if __name__ == "__main__":
    main()
