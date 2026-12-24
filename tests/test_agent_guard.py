"""Guard: only the adapters, agent_claude.py, agent_codex.py, agent_bob.py and agent_antigravity.py, name an agent's variables, files and
command. Every other .py file of the skill (the board's core and agent.py) asks the adapter through agent.current().
Standard library only. (agent_codex.py and agent_bob.py may name Claude Code's: on their boards Explain runs `claude`,
and the registry of boards is shared.)

The patterns are a tripwire, not a proof: they catch the names below, in code, strings and comments alike. They leave
these out on purpose, since they are not Claude Code's:
- the project's .claude/board.json and .claude/board/ folder, written as ".claude" / "board" or ".claude/board...":
  river-board's own place for a board, a project convention;
- `who: "claude"` in talk lines and the server's claude_ids.json and `claude_session` parameter: data on disk and the
  waiter's request, kept as they are;
- .claude-plugin/plugin.json: the plugin's own manifest, which gives the version.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
ADAPTER = "agent_claude.py"
ADAPTERS = {ADAPTER, "agent_codex.py", "agent_bob.py", "agent_antigravity.py"}

FORBIDDEN = {
    "a Claude Code environment variable": re.compile(r"CLAUDE_"),
    "a path in ~/.claude": re.compile(r"~/\.claude"),
    # A ".claude" string, alone or starting a path, unless it is the project's board folder or pointer.
    "a .claude folder other than the project's board": re.compile(r"""["']\.claude(?:["'](?!\s*/\s*["']board(?:\.json)?["'])|/(?!board\b))"""),
    "Claude Code's list of installed plugins": re.compile(r"installed_plugins"),
    "Claude Code's list of marketplaces": re.compile(r"known_marketplaces"),
    "claude in print mode": re.compile(r"claude -p"),
    "a claude command line option": re.compile(r"""["']--model["']"""),
    "a Claude model": re.compile(r"""["']haiku["']"""),
    "a field of Claude Code's hook input": re.compile(r"transcript_path|last_assistant_message"),
    "a field of Claude Code's transcript": re.compile(r"isCompactSummary|isMeta"),
    "the claude command": re.compile(r"""which\(\s*["']claude["']|\[\s*["']claude["']\s*,|(?:Popen|run|call|check_output)\(\s*["']claude"""),
    "a Codex environment variable": re.compile(r"\bCODEX_(?:HOME|SESSION_ID|THREAD_ID|API_KEY)\b"),
    "a path in ~/.codex": re.compile(r"~/\.codex"),
    "a .codex folder": re.compile(r"""["']\.codex"""),
    "the codex command": re.compile(r"""which\(\s*["']codex["']|\[\s*["']codex["']\s*,|codex exec"""),
    "a Bob environment variable": re.compile(r"\bBOB_(?:SESSION|SUPERVISED)\b"),
    "a path in ~/.bob or a .bob folder": re.compile(r"""~/\.bob\b|["']\.bob["'/]|\.bob/"""),
    "an Antigravity environment variable": re.compile(r"\bANTIGRAVITY_[A-Z]"),
    "a path in ~/.gemini": re.compile(r"""~/\.gemini\b|["']\.gemini["'/]"""),
    "the agy command": re.compile(r"""which\(\s*["']agy["']|\[\s*["']agy["']\s*,"""),
    "the bob command": re.compile(r"""which\(\s*["']bob["']|\[\s*["']bob["']\s*,"""),
}


def matches(line):
    """What the line names that only the adapter may name, as the FORBIDDEN keys it matches."""
    return [what for what, pattern in FORBIDDEN.items() if pattern.search(line)]


def findings(folder):
    """Each line of the core files that matches a forbidden pattern, as "file:line: what (text)"."""
    found = []
    for path in sorted(folder.glob("*.py")):
        if path.name in ADAPTERS:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for what in matches(line):
                found.append(path.name + ":" + str(number) + ": " + what + " (" + line.strip() + ")")
    return found


class AgentGuardTest(unittest.TestCase):
    def test_only_the_adapter_names_claude_code(self):
        self.assertEqual(findings(SKILL), [])

    def test_each_coupling_is_caught(self):
        caught = [
            'sid = os.environ.get("CLAUDE_CODE_SESSION_ID")',
            'folder = Path.home() / ".claude" / "river-board"',
            'home = Path.home()\nfolder = home / ".claude"',
            'folder = Path.home().joinpath(".claude")',
            'folder = os.path.join(os.path.expanduser("~"), ".claude")',
            'path = project / ".claude" / "settings.json"',
            'path = ".claude/settings.json"',
            'command = "python3 ~/.claude/river-board/statusline.py"',
            'path = base / "installed_plugins.json"',
            'known = read_json(base / "known_marketplaces.json")',
            'executable = shutil.which("claude")',
            'argv = ["claude", "-p", prompt]',
            'return [executable, "-p", "--model", MODEL, "--safe-mode"]',
            'MODEL = "haiku"',
            'lines = lines_from_end(hook.get("transcript_path"))',
            'text = hook.get("last_assistant_message")',
            'if record.get("isMeta") or record.get("isCompactSummary"):',
            'sid = os.environ.get("CODEX_SESSION_ID")',
            'path = Path.home() / ".codex" / "hooks.json"',
            'path = "~/.codex/hooks.json"',
            'executable = shutil.which("codex")',
            'argv = ["codex", "exec", "--json"]',
            'flag = os.environ.get("BOB_SESSION") == "1"',
            'supervised = os.environ.get("BOB_SUPERVISED")',
            'folder = Path.home() / ".bob" / "plugins"',
            'path = "~/.bob/trustedFolders.json"',
            'skills = project / ".bob/skills"',
            'executable = shutil.which("bob")',
            'argv = ["bob", "--version"]',
            'sid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID")',
            'folder = Path.home() / ".gemini" / "antigravity-cli"',
            'path = "~/.gemini/settings.json"',
            'executable = shutil.which("agy")',
            'argv = ["agy", "acp"]',
        ]
        self.assertEqual([line for line in caught if not matches(line.split("\n")[-1])], [])

    def test_the_projects_board_and_the_plugin_manifest_pass(self):
        passing = [
            'board_dir = project / ".claude" / "board"',
            "pointer = Path(project) / '.claude' / 'board.json'",
            'sys.exit("This folder has a .claude/board.json already.")',
            'path = ".claude/board/meters"',
            'manifest = PLUGIN_ROOT / ".claude-plugin" / "plugin.json"',
            'fetch(base + ".claude-plugin/plugin.json", MANIFEST_MAX)',
            'who = "Claude" if t.get("who") == "claude" else "The person"',
            'self.claude_ids_file = data_dir.parent / "claude_ids.json"',
            'noted = board_dir / "agent_sessions" / "bob.json"',
        ]
        self.assertEqual([line for line in passing if matches(line)], [])

    def test_the_guard_sees_the_core_files(self):
        names = {path.name for path in SKILL.glob("*.py")}
        self.assertTrue({"board.py", "board_server.py", "board_hooks.py", "board_explain.py", "board_meters.py", "board_updates.py", "agent.py"} <= names)
        self.assertTrue(FORBIDDEN["a Claude Code environment variable"].search((SKILL / ADAPTER).read_text(encoding="utf-8")))
        self.assertTrue(FORBIDDEN["a Codex environment variable"].search((SKILL / "agent_codex.py").read_text(encoding="utf-8")))
        self.assertTrue(FORBIDDEN["a Bob environment variable"].search((SKILL / "agent_bob.py").read_text(encoding="utf-8")))
        self.assertTrue(FORBIDDEN["a path in ~/.bob or a .bob folder"].search((SKILL / "agent_bob.py").read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
