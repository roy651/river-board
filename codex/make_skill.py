"""Writes codex/skills/river-board/SKILL.md, the board skill for Codex, from the Claude Code skill.

The Claude Code text (skills/board/SKILL.md) is not reworded: only the agent's name and tool names change, by the
replacements in RENAMES, the sections in LEFT_OUT are dropped, and the section in codex/skill_preface.md goes after
the front matter. Run it after a change to either file:

  python3 codex/make_skill.py

tests/test_agent_codex.py fails when the file it writes differs from the one in the plugin.
"""

import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SOURCE = PLUGIN / "skills" / "board" / "SKILL.md"
PREFACE = PLUGIN / "codex" / "skill_preface.md"
TARGET = PLUGIN / "codex" / "skills" / "river-board" / "SKILL.md"

# In order. The lowercase `claude` of the data (`who: "claude"`, claude_ids.json) and claude.ai stay as they are.
RENAMES = [
    (r"(?m)^name: board$", "name: river-board"),
    (r"(?m)^argument-hint: .*\n", ""),  # Claude Code's key; docs/agents/codex.md lists name and description
    (r"/river-board:board\b", "$river-board"),
    (r"`/board\b", "`$river-board"),
    (r"\bCLAUDE_CODE_SESSION_ID\b", "CODEX_SESSION_ID"),
    (r"\bClaude Code\b", "Codex"),
    (r"\bClaude\b(?!\.ai)", "Codex"),
    (r"the Bash tool with `run_in_background`", "the shell tool, in the background"),
    (r"this skill's folder", "the board's scripts folder"),
]

# Sections Codex skips (the preface says so). They name Claude Code's products, which the renames would get wrong.
LEFT_OUT = ["Connected on the page", "Board on the phone", "Phone push"]


def without_sections(text, titles):
    """The text without each `## <title>` section, from its heading to the next `## ` heading."""
    for title in titles:
        start = text.index("\n## " + title + "\n") + 1
        end = text.index("\n## ", start) + 1
        text = text[:start] + text[end:]
    return text


def skill_text(source, preface):
    text = without_sections(source, LEFT_OUT)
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
