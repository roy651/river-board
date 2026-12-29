"""Bob's version is read from the files of its package, so that asking for it starts no Bob: a package as npm, pnpm and yarn put it there,
behind a link or behind a small script, and what the installer, the board and doctor say with and without it. The Bob here is a script that
notes each start. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_bob_version_0602.py
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "skills" / "board"))

import agent_bob  # noqa: E402
import board_doctor  # noqa: E402
import board_install  # noqa: E402

# What the package managers write, as npm 11, pnpm 10 and yarn 1 do. The scripts for Windows are read the same way here.
NPM_CMD = """@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\\node.exe" (
  SET "_prog=%dp0%\\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\@ibm\\bob\\dist\\bob.js" %*
"""
PNPM_CMD = """@SETLOCAL
@IF NOT DEFINED NODE_PATH (
  @SET "NODE_PATH=C:\\somewhere\\node_modules"
)
@IF EXIST "%~dp0\\node.exe" (
  "%~dp0\\node.exe"  "%~dp0\\global\\5\\node_modules\\@ibm\\bob\\dist\\bob.js" %*
) ELSE (
  @SET PATHEXT=%PATHEXT:;.JS;=;%
  node  "%~dp0\\global\\5\\node_modules\\@ibm\\bob\\dist\\bob.js" %*
)
"""
PNPM_SH = """#!/bin/sh
basedir=$(dirname "$(echo "$0" | sed -e 's,\\\\,/,g')")

if [ -x "$basedir/node" ]; then
  exec "$basedir/node"  "$basedir/global/5/node_modules/@ibm/bob/dist/bob.js" "$@"
else
  exec node  "$basedir/global/5/node_modules/@ibm/bob/dist/bob.js" "$@"
fi
"""
# pnpm 12's script holds 150 lines before these.
PNPM_12_SH = """#!/bin/sh
basedir="$basedir_abs"
if [ -x "$basedir/node" ]; then
  exec "$basedir/node"  "$basedir_abs"/'../global/v11/b0d6/node_modules/@ibm/bob/dist/bob.js' "$@"
else
  exec node  "$basedir_abs"/'../global/v11/b0d6/node_modules/@ibm/bob/dist/bob.js' "$@"
fi
# cmd-shim-target={target}
"""
YARN_CMD = """@"%~dp0..\\Data\\global\\node_modules\\.bin\\bob.cmd"   %*
"""
YARN_INNER_CMD = """@IF EXIST "%~dp0\\node.exe" (
  "%~dp0\\node.exe"  "%~dp0\\..\\@ibm\\bob\\dist\\bob.js" %*
) ELSE (
  node  "%~dp0\\..\\@ibm\\bob\\dist\\bob.js" %*
)
"""

NOBODYS = "#!/bin/sh\necho started >> \"{starts}\"\necho 9.9.9\n"   # a command from which no package is found


class Place(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="board-bob-version-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "Avery O'Brien"
        self.bin, self.starts = self.root / "bin", self.root / "starts"
        self.bin.mkdir(parents=True)

    def package(self, modules, version="2.2.0", name="@ibm/bob"):
        """Bob's package in that node_modules folder. Gives its program."""
        folder = self.root / modules / name
        (folder / "dist").mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps({"name": name, "version": version}))
        program = folder / "dist" / "bob.js"
        program.write_text(NOBODYS.format(starts=self.starts))
        program.chmod(0o755)
        return program

    def command(self, text, name="bob", folder="bin"):
        path = self.root / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
        return str(path)

    def link(self, program):
        (self.bin / "bob").symlink_to(program)
        return str(self.bin / "bob")

    def found(self, executable):
        return mock.patch.object(agent_bob, "cli_executable", lambda: executable)


class ReadTest(Place):
    def test_a_link_as_on_a_mac(self):
        self.assertEqual(agent_bob.version_in_files(self.link(self.package("lib/node_modules"))), "2.2.0")

    def test_the_package_of_before_has_another_name(self):
        self.assertEqual(agent_bob.version_in_files(self.link(self.package("lib/node_modules", "1.0.6", "bobshell"))), "1.0.6")

    def test_the_scripts_of_npm_and_pnpm(self):
        for name, text, modules in (("bob.cmd", NPM_CMD, "bin/node_modules"), ("bob.CMD", PNPM_CMD, "bin/global/5/node_modules"), ("bob", PNPM_SH, "bin/global/5/node_modules")):
            with self.subTest(modules + " " + name):
                if not (self.root / modules).exists():
                    self.package(modules, "2.1.0")
                self.assertEqual(agent_bob.version_in_files(self.command(text, name)), "2.1.0")

    def test_the_script_of_pnpm_11_and_later(self):
        program = self.package("global/v11/b0d6/node_modules", "1.9.3")
        self.assertEqual(agent_bob.version_in_files(self.command(PNPM_12_SH.format(target=program))), "1.9.3")

    def test_the_two_scripts_of_yarn(self):
        self.package("Data/global/node_modules", "2.0.9")
        self.command(YARN_INNER_CMD, "bob.cmd", "Data/global/node_modules/.bin")
        self.assertEqual(agent_bob.version_in_files(self.command(YARN_CMD, "bob.cmd")), "2.0.9")

    def test_what_is_no_package_of_bob_gives_nothing(self):
        other = self.package("lib/node_modules", "3.0.0", "some-other-bob")
        around = self.command("#!/bin/sh\nexec /usr/bin/env node \"$BOB_PLACE\" \"$@\"\n", "around")
        broken = self.package("broken/node_modules")
        (broken.parents[1] / "package.json").write_text("{")
        for executable in (str(other), around, str(broken), str(self.root / "gone"), str(self.bin)):
            with self.subTest(executable):
                self.assertEqual(agent_bob.version_in_files(executable), "")
        self.assertFalse(self.starts.exists())

    def test_a_script_that_names_itself_comes_to_an_end(self):
        turning, found = self.command("#!/bin/sh\nexec \"$basedir/bob\" \"$@\"\n"), []
        look = threading.Thread(target=lambda: found.append(agent_bob.version_in_files(turning)), daemon=True)
        look.start()
        look.join(10)
        self.assertEqual(found, [""])

    def test_a_program_one_may_not_look_at(self):
        """Path.is_file raises there before Python 3.14, and took the other agents of the machine with it."""
        closed = self.package("closed/node_modules").parents[1]
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o755)
        for named in (str(closed / "dist" / "bob.js"), "/" + "x" * 5000 + "/bob.js"):
            with self.subTest(named[:40]):
                self.assertEqual(agent_bob.version_in_files(self.command('#!/bin/sh\nexec "' + named + '" "$@"\n')), "")


class SaidTest(Place):
    """What stands on that version. No line of it starts Bob."""

    def bob(self, version):
        return self.found(self.link(self.package("lib/node_modules", version)))

    def tearDown(self):
        self.assertFalse(self.starts.exists(), "Bob was started")

    def test_the_installer_and_the_board(self):
        with self.bob("2.2.0"):
            one = board_install.Found("bob")
            self.assertEqual((one.shown, one.too_old, one.cannot_run, one.doubt, agent_bob.drive_problem()), ("IBM Bob 2.2.0", False, "", "", ""))

    def test_a_version_nobody_can_read_does_not_stand_in_the_way(self):
        """The board asks Bob itself at the first turn (board_driver.py, `initialize`)."""
        with self.found(self.command(NOBODYS.format(starts=self.starts))):
            one = board_install.Found("bob")
            self.assertEqual((one.shown, one.too_old, one.cannot_run, agent_bob.drive_problem()), ("IBM Bob (its version is not known)", False, "", ""))
            self.assertEqual(one.doubt, "The board needs Bob 2.2 or later, and no file says which version this one is.")

    def test_the_board_wants_a_newer_one_than_the_installer(self):
        with self.bob("2.1.0"):
            one = board_install.Found("bob")
            self.assertEqual((one.too_old, one.cannot_run), (False, agent_bob.DRIVE_UPDATE_WORDS))

    def test_the_words_for_an_old_one_hold_no_command(self):
        with self.bob("1.9.3"):
            one = board_install.Found("bob")
            self.assertTrue(one.too_old)
            words = one.update_words()
            self.assertEqual(words, "IBM Bob 1.9.3 is older than 2.0, which River Board needs. Update it the way your company or IBM's page (https://bob.ibm.com/download) says.")
            fix = agent_bob.version_line()[3]
        for text in (words, fix, agent_bob.DRIVE_UPDATE_WORDS, agent_bob.INSTALL_HINT):
            self.assertNotRegex(text, r"npm|pnpm|install -g|terminal")

    def test_doctor(self):
        """Connecting Bob runs doctor too, so it starts none either."""
        with self.bob("2.2.0"):
            self.assertIn("IBM Bob 2.2.0 at", board_doctor.agent_line(agent_bob)["detail"])
            self.assertEqual(agent_bob.version_line()[1:3], ("ok", "2.2.0 (2.0 or later)"))
        with self.found(self.command(NOBODYS.format(starts=self.starts), folder="elsewhere")):
            self.assertIn("IBM Bob (version unknown) at", board_doctor.agent_line(agent_bob)["detail"])
            self.assertEqual(agent_bob.version_line()[1], "info")


if __name__ == "__main__":
    unittest.main()
