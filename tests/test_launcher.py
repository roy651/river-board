"""Tests of the command `river-board` and the icon (board_launcher.py), with the installer on scratch machines (test_install_0460.Machine):
where they go, what they start, the questions, and what an uninstall takes away. The icon is an app on a Mac and a menu entry on Linux,
and each system tests its own.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_launcher.py
"""

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_install_0460
from test_install_0460 import PLUGIN, Machine  # puts the skill's folder on the path
import board_launcher  # noqa: E402
import board_platform  # noqa: E402

MAC = sys.platform == "darwin"
APP = "Applications/River Board.app"
MENU = ".local/share/applications/river-board.desktop"
DESKTOP = {} if MAC else {"DISPLAY": ":0"}


class LauncherTest(unittest.TestCase):
    def machine(self, **options):
        machine = Machine(self, **options)
        machine.command = machine.home / ".river-board" / "bin" / "river-board"
        machine.icon = machine.home / (APP if MAC else MENU)
        self.addCleanup(self.stop_start_page, machine)
        return machine

    def stop_start_page(self, machine):
        try:
            os.kill(json.loads((machine.home / ".river-board" / "start.json").read_text())["pid"], 9)
        except (OSError, ValueError):
            pass

    def start(self, machine, *options, command=None, **more):
        return subprocess.run([str(command or machine.command), *options], cwd=machine.project, env=machine.environment(RIVER_BOARD_NO_BROWSER="1", **more), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)


class CommandTest(LauncherTest):
    def test_the_command_opens_the_start_page_and_passes_commands_on(self):
        machine = self.machine()
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("It makes the command river-board, which opens a page with all your boards, in ~/.river-board/bin.", said)
        self.assertIn('add this line to your shell\'s file, such as ~/.zshrc or ~/.bashrc: export PATH="$HOME/.river-board/bin:$PATH"', said)
        self.assertFalse((machine.home / ".local").exists())
        page = self.start(machine)
        self.assertRegex(page.stdout, r"http://127\.0\.0\.1:\d+/\?key=", page.stderr)
        self.assertEqual(json.loads(self.start(machine, "get", "meta", "board").stdout)["data"]["title"], "Dana's shop")
        self.assertEqual(self.start(machine, "get", "meta").returncode, 2)  # board.py's own words for what is missing

    def test_a_link_where_the_folder_for_commands_is(self):
        machine = self.machine()
        local = machine.home / ".local" / "bin"
        local.mkdir(parents=True)
        said = machine.run("--yes")[1]
        self.assertIn("in ~/.river-board/bin with a link in ~/.local/bin.", said)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', said)
        self.assertEqual(os.readlink(local / "river-board"), str(machine.command))
        self.assertIn("http://", self.start(machine, command=local / "river-board").stdout)
        said = machine.run(PATH=str(machine.bin) + ":" + str(local))[1]
        self.assertIn("For the page with all your boards, type river-board.", said)
        self.assertNotIn("export PATH", said)
        self.assertEqual(machine.run("--uninstall", "--yes")[0], 0)
        self.assertEqual((list(local.iterdir()), (machine.home / ".river-board").exists()), ([], False))

    def test_another_command_of_that_name_is_left_alone(self):
        machine = self.machine()
        mine = machine.home / ".local" / "bin" / "river-board"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine")
        machine.run("--yes")
        self.assertEqual(machine.run("--uninstall", "--yes")[0], 0)
        self.assertEqual(mine.read_text(), "mine")

    def test_from_an_icon_the_agents_are_found_all_the_same(self):
        machine = self.machine()
        machine.run("--yes")
        text = machine.command.read_text()
        folders = re.search(r"^folders=(.*)$", text, re.M).group(1)
        self.assertEqual(folders.split(":")[:3], [str(machine.home / ".local" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"])
        self.assertIn(str(machine.bin), folders.split(":"))  # where Bob was at the install
        shown = machine.root / "copy"
        (shown / "skills" / "board").mkdir(parents=True)
        (shown / "skills" / "board" / "board_start.py").write_text("import os\nprint(os.environ['PATH'], 'RIVER_BOARD_FROM_ICON' in os.environ)")
        machine.command.write_text(re.sub(r"(?m)^copy='?/.*$", lambda found: "copy=" + str(shown), text))
        self.assertEqual(self.start(machine, RIVER_BOARD_FROM_ICON="1", PATH="/usr/bin:/bin").stdout.strip(), folders + ":/usr/bin:/bin False")
        self.assertEqual(self.start(machine, PATH=str(machine.bin) + ":/bin").stdout.strip(), str(machine.bin) + ":/bin:" + folders + " False")

    def test_with_claude_code_alone_it_runs_the_newest_copy_claude_has(self):
        machine = self.machine(agents=())
        plugins = machine.home / ".claude" / "plugins"
        entries = []
        for version in ("0.9.0", "0.51.0"):
            copy = plugins / "cache" / version
            shutil.copytree(machine.github, copy, ignore=shutil.ignore_patterns(".git", "archive"))
            entries.append({"scope": "user", "version": version, "installPath": str(copy)})
        (plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {"other@x": [{"version": "9.0.0", "installPath": "/x"}], "river-board@cc-plugins": entries}}))
        machine.claude()
        code, said = machine.run("--yes")
        self.assertEqual((code, machine.app.exists()), (0, False), said)
        self.assertIn("http://", self.start(machine).stdout)
        self.assertIn(str(plugins / "cache" / "0.51.0"), subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(json.loads((machine.home / ".river-board" / "start.json").read_text())["pid"])],
                                                                        capture_output=True, text=True).stdout)
        shutil.rmtree(plugins)
        gone = self.start(machine)
        self.assertEqual(gone.returncode, 1)
        self.assertIn("River Board's files are not on this machine any more. Install it again: curl", gone.stderr)
        self.assertEqual(machine.run("--uninstall", "--yes")[0], 0)
        self.assertFalse((machine.home / ".river-board" / "bin").exists())

    def test_an_uninstall_ends_the_start_page(self):
        machine = self.machine()
        machine.run("--yes")
        self.start(machine)
        pid = json.loads((machine.home / ".river-board" / "start.json").read_text())["pid"]
        code, said = machine.run("--uninstall", "--yes")
        self.assertEqual(code, 0, said)
        self.assertIn("the command river-board", said)
        self.assertFalse(board_platform.process_alive(pid))
        self.assertFalse((machine.home / ".river-board").exists())


@unittest.skipUnless(MAC or sys.platform.startswith("linux"), "an icon is for a Mac and Linux")
class IconTest(LauncherTest):
    def screen(self, machine, icon, *options):
        """The install on a terminal, with `icon` as the answer to the icon's question."""
        with mock.patch.object(test_install_0460, "ICON_QUESTION", re.compile("(?!)")), mock.patch.object(Machine, "environment", self.with_desktop(machine)):
            return machine.on_terminal(["\n", icon], *options)

    def with_desktop(self, machine):
        plain = Machine.environment
        return lambda same, **more: plain(same, **dict(DESKTOP, **more))

    def test_asked_once_and_no_is_no(self):
        machine = self.machine()
        code, screen = self.screen(machine, "n\n")
        self.assertEqual((code, machine.icon.exists()), (0, False), screen)
        self.assertEqual(screen.count("Make an icon for the page with all your boards too, ~/" + (APP if MAC else MENU) + "? [Y/n]"), 1)
        machine.publish("9.0.0")
        code, screen = self.screen(machine, "")
        self.assertEqual((code, screen.count("Make an icon")), (0, 0), screen)

    def test_yes_makes_none_and_the_option_does(self):
        machine = self.machine()
        self.assertEqual(machine.run("--yes", **DESKTOP)[0], 0)
        self.assertFalse(machine.icon.exists())
        self.assertIn("It makes an icon for that page, ~/" + (APP if MAC else MENU) + ".", machine.run("--dry-run", "--icon", **DESKTOP)[1])
        self.assertFalse(machine.icon.exists())
        code, said = machine.run("--yes", "--icon", **DESKTOP)
        self.assertEqual((code, machine.icon.exists()), (0, True), said)
        code, said = machine.run("--uninstall", "--yes", **DESKTOP)
        self.assertEqual((code, machine.icon.exists(), machine.command.exists()), (0, False, False), said)

    def test_what_is_there_and_not_ours_stays(self):
        machine = self.machine()
        theirs = machine.icon / "Contents" / "Info.plist" if MAC else machine.icon
        theirs.parent.mkdir(parents=True)
        theirs.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.other"}) if MAC else b"[Desktop Entry]\nName=Other\n")
        before = theirs.read_bytes()
        code, said = machine.run("--yes", "--icon", **DESKTOP)
        self.assertEqual(code, 0, said)
        self.assertIn("is there already and is not River Board's. It was left as it is.", said)
        self.assertEqual(machine.run("--uninstall", "--yes", **DESKTOP)[0], 0)
        self.assertEqual(theirs.read_bytes(), before)

    @unittest.skipUnless(MAC, "a Mac's app")
    def test_the_app_is_whole_signed_and_runs_the_command(self):
        machine = self.machine(home='Ann "a$b" José')
        code, said = machine.run("--yes", "--icon")
        self.assertEqual((code, machine.icon.exists()), (0, True), said)
        checked = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(machine.icon)], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        manifest = plistlib.loads((machine.icon / "Contents" / "Info.plist").read_bytes())
        self.assertEqual((manifest["CFBundleIdentifier"], manifest["CFBundleName"], "CFBundleIconName" in manifest), (board_launcher.BUNDLE_ID, "River Board", False))
        picture = (machine.icon / "Contents" / "Resources" / "applet.icns").read_bytes()
        self.assertEqual((picture[:4], int.from_bytes(picture[4:8], "big")), (b"icns", len(picture)))
        machine.command.write_text('#!/bin/sh\necho "$RIVER_BOARD_FROM_ICON" > "' + str(machine.root / "ran") + '"\n')
        ran = subprocess.run(["/usr/bin/osascript", str(machine.icon / "Contents" / "Resources" / "Scripts" / "main.scpt")], capture_output=True, text=True, timeout=60)
        self.assertEqual((ran.returncode, (machine.root / "ran").read_text()), (0, "1\n"), ran.stderr)
        self.assertEqual([path.name for path in machine.icon.parent.iterdir()], ["River Board.app"])

    @unittest.skipUnless(MAC, "a Mac's app")
    def test_without_a_second_signature_the_app_is_made_all_the_same_or_said(self):
        folder = Path(tempfile.mkdtemp(prefix="board-icon-")).resolve()
        self.addCleanup(shutil.rmtree, folder, True)
        place, picture = folder / "Applications" / "River Board.app", PLUGIN / "skills" / "board" / "icon-512.png"
        with mock.patch.dict(os.environ, {"HOME": str(folder)}), mock.patch.dict(board_launcher.APPLE_TOOLS, codesign="/usr/bin/false"):
            self.assertEqual(board_launcher.make_icon(place, picture), "The icon was not made: macOS could not sign the app.")
        self.assertEqual(list(place.parent.iterdir()), [])

    @unittest.skipIf(MAC, "a Linux menu's entry")
    def test_the_menu_entry(self):
        machine = self.machine(home="a$b 100%")
        code, said = machine.run("--yes", "--icon", **DESKTOP)
        self.assertEqual((code, machine.icon.exists()), (0, True), said)
        entry = dict(line.split("=", 1) for line in machine.icon.read_text().splitlines()[1:])
        self.assertEqual((entry["Name"], entry["Terminal"], Path(entry["Icon"]).read_bytes()), ("River Board", "false", (PLUGIN / "skills" / "board" / "icon-512.png").read_bytes()))
        self.assertTrue(entry["Exec"].endswith('/a\\\\$b 100%%/.river-board/bin/river-board"'), entry["Exec"])
        self.assertTrue(entry["Exec"].startswith('env RIVER_BOARD_FROM_ICON=1 "'), entry["Exec"])

    @unittest.skipIf(MAC, "a Mac has a desktop always")
    def test_without_a_desktop_there_is_no_question(self):
        machine = self.machine()
        self.assertNotIn("Make an icon", machine.on_terminal(["\n"])[1])
        self.assertIn("It makes no icon: there is no desktop here.", machine.run("--yes", "--icon")[1])


if __name__ == "__main__":
    unittest.main()
