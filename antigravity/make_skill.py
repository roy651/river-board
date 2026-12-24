"""Writes antigravity/skills/board/SKILL.md, the board skill for Antigravity, from the Claude Code skill.

Made the way bob/make_skill.py makes Bob's, whose waiter steps and helpers it takes: neither agent has a waiter. The
section in antigravity/skill_preface.md goes after the front matter. Run it after a change to either file, or to Bob's maker:

  python3 antigravity/make_skill.py

tests/test_agent_antigravity.py fails when the file it writes differs from the one in the plugin. `board.py init --agent
antigravity` copies it into the project's .agents/plugins/river-board/.
"""

import importlib.util
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SOURCE = PLUGIN / "skills" / "board" / "SKILL.md"
PREFACE = PLUGIN / "antigravity" / "skill_preface.md"
TARGET = PLUGIN / "antigravity" / "skills" / "board" / "SKILL.md"

loaded = importlib.util.spec_from_file_location("bobs_make_skill", PLUGIN / "bob" / "make_skill.py")
bobs = importlib.util.module_from_spec(loaded)
loaded.loader.exec_module(bobs)

# In order. The lowercase `claude` of the data (`who: "claude"`, claude_ids.json) and claude.ai stay as they are.
RENAMES = [
    (r"/river-board:board\b", "/board"),
    (r"`CLAUDE_CODE_SESSION_ID`", "`ANTIGRAVITY_CONVERSATION_ID`"),
    (r"\bClaude Code\b", "Antigravity"),
    (r"\bClaude\b(?!\.ai)", "Antigravity"),
    (r"the Bash tool with `run_in_background`", "the shell tool, in the background"),
    (r"this skill's folder", "the board's scripts folder"),
]


def as_antigravity(words):
    """A waiter step as Bob's skill words it, for Antigravity."""
    return words.replace("IBM Bob", "Antigravity").replace("Bob", "Antigravity").replace("--agent bob", "--agent antigravity")


def skill_text(source, preface):
    text = bobs.without_sections(source, bobs.LEFT_OUT)
    for old, new in bobs.WAITER_STEPS:
        if text.count(old) != 1:
            raise SystemExit("antigravity/make_skill.py: a waiter step is not found once in SKILL.md: " + old[:60])
        text = text.replace(old, as_antigravity(new))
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
