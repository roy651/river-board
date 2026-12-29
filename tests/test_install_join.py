"""Tests of the installer's --join: the one line that installs River Board, opens the board and joins a team (board_join.py),
against a real hub on this machine. Each test has a machine of its own (test_install_0460).

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_install_join.py
"""

import json
import sys
import unittest

from test_board import CHROME, SKILL
from test_hub import HubFixture
from test_install_0460 import Machine
from test_layout_0380 import probe_in_frame

sys.path.insert(0, str(SKILL))
import board_join  # noqa: E402
import board_updates  # noqa: E402

ASKED = "The board joins the team of your invite link, on the team server http://127.0.0.1:"


class JoinTest(unittest.TestCase):
    def setUp(self):
        self.hub = HubFixture(self).start()

    def machine(self):
        """A machine whose python3 notes what it is started with, its arguments and its variables."""
        machine = Machine(self)
        self.started = machine.root / "started"
        machine.script("python3", 'printf "%s\\n" "$*" >> "' + str(self.started) + '"; env >> "' + str(self.started) + '"; exec "' + sys.executable + '" "$@"')
        return machine

    def kept_secret(self, machine, link, said):
        """The invite is in nothing that was printed, no argument or variable of a process, and no file."""
        secret = link.rsplit("/", 1)[1]
        self.assertNotIn(secret, said)
        for path in machine.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(secret.encode(), path.read_bytes(), path)
        self.assertIn("board_install.py", self.started.read_text())

    def test_one_question_and_the_board_is_on_the_team(self):
        machine, link = self.machine(), self.hub.invite("Alice")
        code, screen = machine.on_terminal(["y\n"], "--join", link)
        self.assertEqual(code, 0, screen)
        before, after = screen.split("Go on? [Y/n]")
        self.assertIn(ASKED, before)
        self.assertIn("It makes a board for this folder", before)
        self.assertRegex(after, r'The board is on the team ".*" now, as Alice\. Look at the team\'s tab on the board: ')
        self.assertEqual(machine.request("GET", "/api/team")["link"]["name"], "Alice")
        self.kept_secret(machine, link, after + before.replace(link, ""))  # a terminal echoes nothing of the line here

    def test_a_dry_run_and_a_no_leave_the_invite_unused(self):
        machine, link = self.machine(), self.hub.invite("Alice")
        before = machine.files()
        code, said = machine.run("--dry-run", "--join=" + link)
        self.assertEqual((code, machine.changed(before)), (0, []), said)
        self.assertIn(ASKED, said)
        code, screen = machine.on_terminal(["n\n"], "--join", link)
        self.assertEqual((code, machine.changed(before)), (1, []), screen)
        self.assertEqual(self.hub.join(link)[0], 200)
        self.kept_secret(machine, link, said)

    def test_an_old_and_a_used_link_leave_a_board_that_works(self):
        used = self.hub.invite("Alice")
        self.hub.join(used)
        for link, why in ((self.hub.invite("Dan", days=0), "this invite has expired"), (used, "used"), ("http://127.0.0.1:" + str(self.hub.port) + "/join/nobody.first", "the hub refused the invite")):
            machine = self.machine()
            code, said = machine.run("--yes", "--join", link)
            self.assertEqual(code, 1)
            self.assertIn("is installed in ~/.river-board/app", said)
            self.assertIn(why, said)
            self.assertIn("Ask an admin of the team for a new link", said)
            self.assertEqual(machine.request("GET", "/api/team")["link"]["state"], "not joined")
            self.kept_secret(machine, link, said)

    def test_a_hub_that_is_away_and_the_same_line_again(self):
        machine, link = self.machine(), self.hub.invite("Alice")
        self.hub.process.kill()
        self.hub.process.wait()
        code, said = machine.run("--yes", "--join", link)
        self.assertEqual(code, 1)
        self.assertRegex(said, r"The board did not join the team: the hub at http://127\.0\.0\.1:\d+ did not answer.*run the same line again\.")
        self.kept_secret(machine, link, said)
        with open("/dev/null", "w") as nothing:
            self.hub.restart(nothing)
        code, said = machine.run("--yes", "--join", link)
        self.assertEqual(code, 0, said)
        self.assertIn("now, as Alice.", said)
        # And once more, as somebody does who opens the board with the same line.
        code, said = machine.run("--join", link)
        self.assertEqual(code, 0, said)
        self.assertIn("already, so your invite link is not used.", said)

    def test_a_folder_joined_to_another_board_lets_that_board_join(self):
        machine, link = self.machine(), self.hub.invite("Alice")
        self.assertEqual(machine.run("--yes")[0], 0)
        side = machine.home / "work" / "side"
        (side / ".claude").mkdir(parents=True)
        (side / ".claude" / "board.json").write_text(json.dumps({"mode": "joined", "board": str(machine.project), "session": "side"}))
        code, said = machine.run("--yes", "--join", link, folder=side)
        self.assertEqual(code, 0, said)
        self.assertIn("The board of ~/work/Dana's shop, which this folder works on, joins the team of your invite link", said)
        self.assertEqual(machine.request("GET", "/api/team")["link"]["name"], "Alice")
        code, said = machine.run("--join", link, folder=side)
        self.assertEqual(code, 0, said)
        self.assertIn("already, so your invite link is not used.", said)

    def test_what_is_no_invite_changes_nothing_and_is_not_repeated(self):
        machine = self.machine()
        before = machine.files()
        for given, why in ((["--join", "http://hub.example/join/abc.open"], "opens a new team"), (["--join", "--yes"], "no invite link"), (["--join", "http://hub.example/join/a;true"], "no invite link"),
                           (["--join="], "no invite link"), (["--join"], "--join needs the invite link behind it"), (["--uninstall", "--join", "http://hub.example/join/abc"], "do not go together")):
            code, said = machine.run(*given)
            self.assertEqual((code, machine.changed(before)), (1, []), said)
            self.assertIn(why, said)
            self.assertNotIn("abc", said)
        code, said = machine.run("--yes", "--join", "http://hub.example/join/abc", folder=machine.home)
        self.assertEqual((code, machine.changed(before)), (1, []), said)
        self.assertIn("go to its folder (cd), then run the line there", said)


class LineTest(unittest.TestCase):
    def test_the_line_holds_an_invite_and_nothing_else_a_shell_would_read(self):
        link = "http://127.0.0.1:8787/join/a-B_9.first"
        self.assertEqual(board_join.install_line(link), board_updates.INSTALL_LINE + " -s -- --join " + link)
        for bad in ("http://hub.example/join/a;reboot", "http://hub.example/join/$(id)", "http://hub.example/x", "ftp://hub.example/join/a", "http://hub.example/join/a b", None, {}):
            self.assertIsNone(board_join.install_line(bad))

    @unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
    def test_the_invite_shows_the_line_beside_the_link(self):
        link = "http://hub.example/join/abc.first"
        result = probe_in_frame(self, 1280, {"docs": {"streams": [], "items": [], "talk": [], "meta": []}}, """
teamForm.made = { link: "%s", line: "%s", invite: { name: "Mia", expiresAt: "2026-12-31T00:00:00Z" } };
const box = document.createElement("div"); box.append(...adminParts()); const shown = [...box.querySelectorAll(".codebox pre")].map(p => p.textContent);
box.querySelector(".codebox .copy").click(); const copied = teamForm.made.copied;
const windows = [...box.querySelectorAll(".hint")].find(h => h.textContent.startsWith("On Windows")), to = windows && windows.querySelector("a").href;
teamForm.made = { link: "x", line: null, invite: { name: "Mia", expiresAt: "2026-12-31T00:00:00Z" } };
finish({ shown, copied, to, bare: adminParts().filter(p => p.matches(".codebox")).length });
""" % (link, board_join.install_line(link)), ["--virtual-time-budget=20000"])
        self.assertEqual((result["shown"], result["copied"], result["bare"]), ([board_join.install_line(link), link], True, 1))
        self.assertEqual(result["to"], board_updates.ON_WINDOWS)


class AddedTest(unittest.TestCase):
    """An agent that comes to a board that is there: its page shows that agent's first steps."""

    def test_only_the_agent_that_is_new_is_noted(self):
        machine = Machine(self, ("bob",))
        machine.run("--yes")
        self.assertNotIn("steps", machine.docs("meta"))
        machine.agent("codex")
        code, said = machine.run("--yes")
        self.assertEqual(code, 0, said)
        self.assertEqual(list(machine.docs("meta")["steps"]["added"]), ["codex"])
        first = machine.docs("meta")["steps"]
        machine.publish("9.0.0")
        machine.run("--yes")
        self.assertEqual(machine.docs("meta")["steps"], first)  # an update adds nobody


if __name__ == "__main__":
    unittest.main()
