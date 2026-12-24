"""Tests of Update now (board_update_now.py): the board updates itself at one press, from the installer's folder and through a
stand-in for Claude Code's command, and what it says when that goes wrong. Each test has a machine of its own (test_install_0460).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_update_now.py
"""

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from test_board import CHROME, SKILL, wait_until
from test_install_0460 import VERSION, Machine
from test_layout_0380 import probe_in_frame

sys.path.insert(0, str(SKILL))
import board_update_now  # noqa: E402
import board_updates  # noqa: E402

ICON = "Applications/River Board.app" if sys.platform == "darwin" else ".local/share/applications/river-board.desktop"
# What the stand-in for `claude` does at `plugin update`: the copy that GitHub holds becomes the installed one.
CLAUDE_UPDATES = """
if [ "$2" = marketplace ]; then echo "Updated marketplace $4"; exit; fi
if [ "$1 $2" = "plugin update" ]; then
  exec python3 - "{github}" <<'END'
import json, shutil, sys
from pathlib import Path
github = Path(sys.argv[1])
version = json.loads((github / ".claude-plugin" / "plugin.json").read_text())["version"]
listed = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
target = listed.parent / "cache" / "mk" / "river-board" / version
shutil.copytree(github, target, ignore=shutil.ignore_patterns(".git", "archive"))
listed.write_text(json.dumps({{"version": 2, "plugins": {{"river-board@mk": [{{"scope": "user", "version": version, "installPath": str(target)}}]}}}}))
print("Updated river-board to " + version)
END
fi
"""


def press(machine, path, body=None, origin=True):
    """(status, answer) of a request as the page makes it, with its Origin, or as a script would, without."""
    server = json.loads((machine.project / ".claude" / "board" / "server.json").read_text())
    address = "http://127.0.0.1:" + str(server["port"])
    headers = dict({"X-Board-Token": server["token"], "Content-Type": "application/json"}, **({"Origin": address} if origin else {}))
    asked = urllib.request.Request(address + path, method="POST" if body is not None else "GET", data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(asked, timeout=20) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.loads(error.read())


def ended(test, machine):
    """What the board says of the update once it is over."""
    found = {}

    def over():
        try:
            found.update(press(machine, "/api/update")[1])
        except (OSError, ValueError, http.client.HTTPException):
            return False  # its server restarts, also in the middle of an answer
        return (found.get("last") or {}).get("state") in ("done", "failed")
    test.assertTrue(wait_until(over, 90), found)
    return found


def says_published(machine, version, folder=".river-board"):
    """The daily check has seen this version on GitHub."""
    base = board_updates.RAW_HOST + "/roy651/river-board/HEAD/"
    kept = machine.home / folder / "published.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({base: {"checkedAt": board_updates.stamp(board_updates.now()), "version": version, "changelog": None}}))


class InstallersFolderTest(unittest.TestCase):
    def machine(self, agents=("bob",)):
        machine = Machine(self, agents)
        code, said = machine.run("--yes", "--agent", "bob")
        self.assertEqual(code, 0, said)
        record = machine.app / board_updates.INSTALL_RECORD  # as an install from GitHub notes it; RIVER_BOARD_SOURCE still names the stand-in
        record.write_text(json.dumps(dict(json.loads(record.read_text()), source=board_updates.SOURCE)))
        says_published(machine, "9.0.0")
        self.start_again(machine)
        return machine

    def start_again(self, machine):
        """Each server reads that record once."""
        press(machine, "/api/stop", {"pid": json.loads((machine.project / ".claude" / "board" / "server.json").read_text())["pid"]})
        time.sleep(0.5)
        subprocess.run([sys.executable, str(machine.copy / "skills" / "board" / "board.py"), "--project", str(machine.project), "start"], check=True, capture_output=True,
                       env=machine.environment(RIVER_BOARD_AGENT="bob", RIVER_BOARD_NO_BROWSER="1"))

    def test_one_press_updates_the_folder_the_agents_files_and_the_board(self):
        machine = self.machine(("bob", "codex"))
        machine.publish("9.0.0")
        _, found = press(machine, "/api/update")
        self.assertEqual((found["how"], found["version"], found["working"], found["last"]), ("app", "9.0.0", [], None))
        self.assertIn("puts it in ~/.river-board/app, in place of " + VERSION, found["lines"][0])
        self.assertEqual(found["lines"][1], "It brings the files of IBM Bob up to date: ~/.bob/plugins/river-board.")
        self.assertEqual(press(machine, "/api/update", {"version": "9.0.0"})[1]["last"]["state"], "running")
        done = ended(self, machine)
        self.assertEqual((done["last"]["state"], done["last"]["version"]), ("done", "9.0.0"), done)
        self.assertIn("is installed in ~/.river-board/app", done["log"])
        self.assertEqual((machine.request("GET", "/api/ping")["version"], done["how"]), ("9.0.0", ""))
        self.assertFalse((machine.home / ".codex").exists())  # Codex did not run from that folder, so it is not connected now
        self.assertNotIn("steps", machine.docs("meta"))       # and Bob is no agent that came later
        self.assertIn("update.json", (machine.project / ".claude" / "board" / ".gitignore").read_text())

    def test_the_newest_version_comes_and_is_named_afterwards(self):
        """The daily check knows 9.0.0, and 9.1.0 has come since."""
        machine = self.machine()
        machine.publish("9.1.0")
        self.assertIn("It fetches the newest River Board (9.0.0 when the board last looked) from ", press(machine, "/api/update")[1]["lines"][0])
        press(machine, "/api/update", {"version": "9.0.0"})
        done = ended(self, machine)
        self.assertEqual((done["last"]["state"], done["last"]["version"]), ("done", "9.1.0"), done)

    def test_an_agent_that_was_removed_does_not_block_the_update(self):
        machine = self.machine(("bob", "codex"))
        self.assertEqual(machine.run("--yes", "--agent", "codex")[0], 0)
        (machine.bin / "codex").unlink()
        machine.publish("9.0.0")
        (machine.bin / "bob").unlink()  # with none left there is no button that could only fail
        found = press(machine, "/api/update")[1]
        self.assertEqual((found["how"], found["commands"]), ("commands", []))
        self.assertIn("it does not find the command of IBM Bob and Codex", found["lines"][0].replace("Codex and IBM Bob", "IBM Bob and Codex"))
        machine.agent("bob")
        lines = press(machine, "/api/update")[1]["lines"]
        self.assertIn("It brings the files of IBM Bob up to date: ~/.bob/plugins/river-board.", lines)
        self.assertIn("It leaves out Codex, whose command the board does not find.", lines)
        press(machine, "/api/update", {"version": "9.0.0"})
        done = ended(self, machine)
        self.assertEqual(done["last"]["state"], "done", done)

    def test_the_command_and_the_icon_stay_through_an_update_that_asks_nothing(self):
        machine = self.machine()
        self.assertEqual(machine.run("--yes", "--agent", "bob", "--icon", DISPLAY=":0")[0], 0)
        record = machine.app / board_updates.INSTALL_RECORD
        self.assertEqual(json.loads(record.read_text())["source"], board_updates.SOURCE)
        command, icon = machine.home / ".river-board" / "bin" / "river-board", machine.home / ICON
        made = lambda: {str(path): path.read_bytes() for path in [icon, *icon.rglob("*")] if path.is_file()}
        before, folders = made(), command.read_text().split("folders=")[1].splitlines()[0]
        self.assertTrue(before)
        command.write_text("copy=" + str(machine.copy) + "\nfolders=" + folders + ":" + str(machine.root) + ":/gone\n")
        machine.publish("9.0.0")
        self.assertIn("It writes the command river-board again: ~/.river-board/bin/river-board.", press(machine, "/api/update")[1]["lines"])
        press(machine, "/api/update", {"version": "9.0.0"})
        done = ended(self, machine)
        self.assertEqual(done["last"]["state"], "done", done)
        self.assertNotIn("[Y/n]", done["log"])
        self.assertEqual(made(), before)
        self.assertIn("board_start.py", command.read_text())
        found = command.read_text().split("folders=")[1].splitlines()[0].split(":")
        self.assertEqual((str(machine.root) in found, "/gone" in found), (True, False))  # where agents were found before, while it is there

    def test_an_update_by_the_button_makes_no_command_that_was_not_there(self):
        """The page did not show it. The next run of the line in a terminal asks."""
        machine = self.machine()
        folder = machine.home / ".river-board" / "bin"
        shutil.rmtree(folder)
        machine.publish("9.0.0")
        self.assertNotIn("river-board again", " ".join(press(machine, "/api/update")[1]["lines"]))
        press(machine, "/api/update", {"version": "9.0.0"})
        done = ended(self, machine)
        self.assertEqual((done["last"]["state"], folder.exists()), ("done", False), done)
        self.assertNotIn("The command river-board", done["log"])

    def test_a_failed_update_says_why_and_the_old_one_goes_on(self):
        machine = self.machine()
        for folder in (machine.github / ".git", machine.github / "archive"):
            folder.rename(folder.with_name(folder.name + "-away"))
        press(machine, "/api/update", {"version": "9.0.0"})
        failed = ended(self, machine)
        self.assertEqual(failed["last"]["state"], "failed")
        self.assertIn("River Board could not be fetched from", failed["last"]["reason"])
        self.assertEqual((machine.request("GET", "/api/ping")["version"], failed["how"]), (VERSION, "app"))  # and the button is there again
        self.assertEqual(json.loads((machine.copy / ".claude-plugin" / "plugin.json").read_text())["version"], VERSION)

    def test_an_update_that_was_cut_off_can_be_done_again(self):
        machine = self.machine()
        gone = subprocess.Popen(["true"])
        gone.wait()
        state = machine.project / ".claude" / "board" / "update.json"
        state.write_text(json.dumps({"state": "running", "how": "app", "version": "9.0.0", "startedAt": board_update_now.now(), "pid": gone.pid}))
        machine.publish("9.0.0")
        _, found = press(machine, "/api/update")
        self.assertEqual((found["last"]["state"], found["last"]["reason"]), ("failed", board_update_now.INTERRUPTED))
        self.assertEqual(press(machine, "/api/update", {"version": "9.0.0"})[0], 200)
        self.assertEqual(ended(self, machine)["last"]["state"], "done")

    def test_only_the_page_starts_it_and_only_what_it_showed(self):
        machine = self.machine()
        self.assertEqual(press(machine, "/api/update", {"version": "9.0.0"}, origin=False)[0], 403)
        for version in ("9.0.1", None, "9.0.0; true"):
            self.assertEqual(press(machine, "/api/update", {"version": version})[0], 409)
        self.assertFalse((machine.project / ".claude" / "board" / "update.json").exists())


class ClaudeTest(unittest.TestCase):
    def machine(self, update=None):
        machine = Machine(self, ())
        self.log = machine.claude((update or CLAUDE_UPDATES).format(github=machine.github))
        plugins = machine.home / ".claude" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "known_marketplaces.json").write_text(json.dumps({"mk": {"source": {"source": "github", "repo": "roy651/river-board"}, "installLocation": str(machine.github)}}))
        subprocess.run([str(machine.bin / "claude"), "plugin", "update", "river-board@mk"], env=machine.environment(), check=True, capture_output=True) if not update else self.old_install(machine, plugins)
        self.log.write_text("")
        says_published(machine, "9.0.0", ".claude/river-board")
        (machine.project / ".claude").mkdir()
        (machine.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "Shop", "session": "claude"}))
        listed = json.loads((plugins / "installed_plugins.json").read_text())["plugins"]["river-board@mk"][0]
        subprocess.run([sys.executable, listed["installPath"] + "/skills/board/board.py", "--project", str(machine.project), "start"], check=True, capture_output=True,
                       env=machine.environment(RIVER_BOARD_AGENT="claude", RIVER_BOARD_NO_BROWSER="1"))
        return machine

    def old_install(self, machine, plugins):
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"river-board@mk": [{"scope": "user", "version": VERSION, "installPath": str(machine.github)}]}}))

    def test_claudes_own_two_commands_run_and_the_board_moves_along(self):
        machine = self.machine()
        machine.publish("9.0.0")
        _, found = press(machine, "/api/update")
        self.assertEqual((found["how"], found["commands"]), ("claude", ["claude plugin marketplace update mk && claude plugin update river-board@mk"]))
        press(machine, "/api/update", {"version": "9.0.0"})
        done = ended(self, machine)
        self.assertEqual((done["last"]["state"], done["last"]["version"], done["last"]["sessions"]), ("done", "9.0.0", True), done)
        self.assertEqual(self.log.read_text().splitlines(), ["plugin marketplace update mk", "plugin update river-board@mk"])
        self.assertIn("Updated river-board to 9.0.0", done["log"])
        self.assertEqual(machine.request("GET", "/api/ping")["version"], "9.0.0")

    def test_a_no_of_claudes_is_said_in_its_words(self):
        machine = self.machine("echo 'Marketplace mk is blocked by policy' >&2; exit 1")
        press(machine, "/api/update", {"version": "9.0.0"})
        failed = ended(self, machine)
        self.assertEqual((failed["last"]["state"], failed["last"]["reason"]), ("failed", "Marketplace mk is blocked by policy"))
        self.assertEqual(self.log.read_text().splitlines(), ["plugin marketplace update mk"])  # the second one did not run
        self.assertEqual(machine.request("GET", "/api/ping")["version"], VERSION)


class OfferTest(unittest.TestCase):
    INSTALL = ("mk", {"scope": "user", "version": "0.50.0", "installPath": "/p"})

    def offer(self, install=None, clone=None, published="0.51.0", working=(), claude="/bin/claude"):
        with tempfile.TemporaryDirectory() as project, mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "claude"}), mock.patch("agent_claude.cli_executable", return_value=claude):
            return board_update_now.offer(project, install, {"version": published}, clone, list(working))

    def test_without_the_claude_command_the_page_gives_the_line_once(self):
        found = self.offer(self.INSTALL, claude=None)
        self.assertEqual((found["how"], len(found["commands"])), ("commands", 1))
        self.assertIn("type /reload-plugins in your open sessions", found["lines"][0])

    def test_an_install_for_one_project_is_updated_there(self):
        for scope in ("project", "local"):
            found = self.offer(("mk", dict(self.INSTALL[1], scope=scope)))
            self.assertTrue(found["commands"][0].endswith("claude plugin update river-board@mk --scope " + scope))

    def test_a_clone_of_the_persons_and_an_up_to_date_copy_get_no_button(self):
        self.assertEqual(self.offer(clone={"folder": "/c", "version": "0.50.0", "commands": ["git -C /c pull"]})["how"], "")
        self.assertEqual(self.offer(self.INSTALL, published="0.50.0")["how"], "")
        self.assertEqual(self.offer(self.INSTALL, published=None)["how"], "")

    def test_nothing_starts_while_an_agent_works_or_without_an_offer(self):
        with tempfile.TemporaryDirectory() as project, mock.patch.object(board_update_now.board_platform, "spawn_detached") as spawned:
            (Path(project) / ".claude" / "board").mkdir(parents=True)
            for change, words in (({"working": ["Bob"]}, "Bob is at work"), ({"how": "commands"}, "no such update"), ({"how": ""}, "no such update")):
                with self.assertRaisesRegex(board_update_now.NotNow, words):
                    board_update_now.start(project, dict({"how": "claude", "version": "0.51.0", "working": [], "last": None}, **change), "0.51.0")
            spawned.assert_not_called()
            board_update_now.start(project, {"how": "claude", "version": "0.51.0", "working": [], "last": {"state": "failed"}}, "0.51.0")
            spawned.assert_called_once()
            self.assertEqual(board_update_now.last_update(project)["state"], "running")

    def test_two_presses_start_one_update(self):
        """Both requests read what there is before either of them starts."""
        with tempfile.TemporaryDirectory() as project, mock.patch.object(board_update_now.board_platform, "spawn_detached") as spawned:
            (Path(project) / ".claude" / "board").mkdir(parents=True)
            found = {"how": "claude", "version": "0.51.0", "working": [], "last": None}
            board_update_now.start(project, dict(found), "0.51.0")
            with self.assertRaisesRegex(board_update_now.NotNow, "runs already"):
                board_update_now.start(project, dict(found), "0.51.0")
            spawned.assert_called_once()

    def test_a_copy_from_a_fork_is_updated_from_that_fork(self):
        fork, plain = "https://github.com/alice/river-board", {name: value for name, value in os.environ.items() if name != "RIVER_BOARD_SOURCE"}
        with mock.patch.dict(os.environ, plain, clear=True), mock.patch.object(board_updates, "install_record", return_value={"source": fork}), \
                mock.patch.object(board_update_now, "agents_of_app", return_value=(["bob"], [])), mock.patch.object(board_update_now, "run") as run:
            self.assertIn(" from " + fork + " and ", board_update_now.app_lines(Path("/work"), "0.50.0", "0.51.0", ["bob"], [])[0])
            board_update_now.update_app(Path("/work"), "0.51.0")
        self.assertEqual(run.call_args[0][2]["RIVER_BOARD_SOURCE"], fork)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    PAGE = """
window.board.version = "0.50.0"; window.board.changelog = async () => []; const presses = [];
let info = { how: "app", version: "0.51.0", lines: ["It fetches."], commands: ["curl x | sh"], working: [], last: null, log: "" }, running = "0.50.0", away = false;
window.board.ping = async () => ({ version: running, published: "0.51.0", clone: { folder: "/a", version: running, commands: ["curl x | sh"] } });
window.board.update = { info: async () => { if (away) throw new Error("away"); return info; }, now: async (version) => { presses.push(version); info = Object.assign({}, info, { last: { state: "running", version } }); return info; } };
let reloads = 0; reloadPage = () => { reloads++; };
const notice = () => byId("newsNotice").textContent, done = () => byId("updateDone").hidden ? "" : byId("updateDone").textContent;
checkInstalled(); await wait(100);
"""

    def probe(self, script):
        return probe_in_frame(self, 1280, {"docs": {"streams": [], "items": [], "talk": [], "meta": []}}, self.PAGE + script, ["--virtual-time-budget=60000"])

    def test_one_press_and_the_page_comes_back_with_what_is_left_to_do(self):
        result = self.probe("""
openNews(); await wait(100); const shown = notice(); byId("updateNow").click(); await wait(100); const during = notice();
away = true; await wait(4000); const waits = [newsDialog.open, reloads];
away = false; running = "0.51.0"; info = { how: "", version: "0.51.0", lines: [], commands: [], working: [], last: { state: "done", version: "0.51.0", sessions: true }, log: "Updated" }; await wait(6000);
finish({ shown, during, waits, presses, dialog: newsDialog.open, reloads, done: done(), kept: sessionStorage.getItem("board-update-done") });
""")
        self.assertIn("River Board 0.51.0 is published, and this board runs 0.50.0.It fetches.Update nowOr in a terminalcurl x | sh", result["shown"])
        self.assertIn("is being installed", result["during"])
        self.assertEqual((result["waits"], result["presses"], result["dialog"], result["reloads"], result["kept"]), ([True, 0], ["0.51.0"], False, 1, "1"))
        self.assertIn("River Board 0.51.0 is installed", result["done"])
        self.assertIn("/reload-plugins", result["done"])

    def test_while_bob_works_the_button_waits(self):
        result = self.probe("""
info.working = ["Bob"]; openNews(); await wait(100); const off = [byId("updateNow").disabled, notice().includes("Bob is at work. You can update when the turn is over.")];
info = Object.assign({}, info, { working: [] }); await wait(2000); finish({ off, on: !byId("updateNow").disabled });
""")
        self.assertEqual((result["off"], result["on"]), ([True, True], True))

    def test_a_failure_says_why_and_offers_it_again(self):
        result = self.probe("""
openNews(); await wait(100); byId("updateNow").click(); await wait(100);
info = Object.assign({}, info, { last: { state: "failed", version: "0.51.0", reason: "No space left" }, log: "x" }); await wait(3000);
finish({ said: notice(), again: !byId("updateNow").disabled, open: newsDialog.open, reloads });
""")
        self.assertIn("The last update did not go through: No space left.", result["said"])
        self.assertEqual((result["again"], result["open"], result["reloads"]), (True, True, 0))


if __name__ == "__main__":
    unittest.main()
