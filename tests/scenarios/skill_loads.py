"""/river-board:board loads the board skill of the plugin version that is enabled, with its arguments, by itself.

Runs without the system prompt that names this checkout's files, so nothing but Claude Code points the conversation
at the skill.

1. t1 in proj-a: /river-board:board open. Claude Code gives the conversation this checkout's skill folder ("Base
   directory for this skill"), the argument `open` takes effect (a board is opened), and every board.py it ran is this
   checkout's.
"""

from harness import SKILL_FOLDER

NAME = "skill-loads"
OBJECTIVES = ["O5"]
COVERS = ["skills/board/SKILL.md", "commands/*",  # a command file named board would hide the skill again
           ".claude-plugin/plugin.json", "hooks/hooks.json"]
TURNS = 1
MINUTES = 3
HINT = False


def run(box):
    proj_a = box.folder("proj-a")

    box.start("t1", proj_a)
    box.say("t1", "/river-board:board open")
    path = box.transcript("t1")
    text = path.read_text(errors="replace") if path else ""
    box.check("Claude Code loaded this checkout's skill", "Base directory for this skill: " + str(SKILL_FOLDER) in text,
              "transcript " + (str(path) if path else "not found"))
    box.check("the argument open took effect: a board in proj-a", (proj_a / ".claude" / "board.json").exists())
    box.check_own_copy("t1")

