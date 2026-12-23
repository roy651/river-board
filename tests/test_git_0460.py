"""Tests of board_git.py (0.46.0): the board's server keeps a board out of the project's git repository, leaves one alone that
is in it, and doctor says what is in there. Also the shared folder's place and the path in a hook's command. Real git, scratch
repositories and a scratch HOME.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_git_0460.py
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_board import BoardTest

import agent
import agent_bob
import agent_claude
import board_git
import board_platform


def git(folder, *arguments):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null", *arguments], cwd=folder,
                          env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null"), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


class GitTest(BoardTest):
    """A board in a git repository, or in a folder of one."""

    def repository(self, inside=""):
        top = Path(tempfile.mkdtemp(prefix="board-repo-")).resolve()
        git(top, "init", "-q")
        self.project = top / inside
        (self.project / ".claude").mkdir(parents=True)
        (self.project / ".claude" / "board.json").write_text(json.dumps({"mode": "local", "title": "T", "session": "home"}))
        return top

    def run_server(self):
        server = self.start_server()
        server.kill()
        server.wait()

    def added(self, top):
        """What `git add -A` takes that is not committed yet."""
        git(top, "add", "-A")
        return [line for line in git(top, "status", "--short", "-z").split("\0") if line]

    def test_a_new_board_never_reaches_the_repository(self):
        for inside in ("", "my [shop] *s"):
            top = self.repository(inside)
            (top / ".gitignore").write_text("mine\n")
            self.run_server()
            self.assertEqual(self.added(top), ["A  .gitignore"], inside)
            self.assertEqual((top / ".gitignore").read_text(), "mine\n")
            exclude = top / ".git" / "info" / "exclude"
            once = exclude.read_text()
            self.run_server()
            self.assertEqual(exclude.read_text(), once)

    def test_an_older_board_git_does_not_know_is_hidden_and_its_pointer_left(self):
        top = self.repository()
        folder = self.project / ".claude" / "board"
        (folder / "data").mkdir(parents=True)
        (folder / ".gitignore").write_text("sessions.json\n")
        self.run_server()
        self.assertEqual(self.added(top), ["A  .claude/board.json"])
        self.assertIn("sessions.json", (folder / ".gitignore").read_text().splitlines())

    def test_a_board_in_the_repository_stays_and_doctor_says_how_to_take_it_out(self):
        top = self.repository()
        folder = self.project / ".claude" / "board"
        card = folder / "data" / "streams" / "w1.json"
        card.parent.mkdir(parents=True)
        card.write_text(json.dumps({"id": "w1", "data": {"title": "A"}, "version": 1}))
        git(top, "add", "-A")
        git(top, "commit", "-q", "-m", "a board")
        self.assertEqual(board_git.tracked_line(self.project)[0], "info")  # cards alone: no token
        (folder / "server.json").write_text(json.dumps({"port": 0, "pid": 1, "token": "x"}))
        git(top, "add", "-A")
        git(top, "commit", "-q", "-m", "and its token")
        self.run_server()
        ignored = folder / ".gitignore"
        self.assertNotIn("*", ignored.read_text().splitlines() if ignored.exists() else [])
        said = self.cli("doctor").stdout
        self.assertRegex(said, r"problem +board in git +git tracks 2 files of this board, among them server\.json, which holds a token")
        command = said.split("leaves the files here: ")[1].split(" and commit.")[0]
        subprocess.run(["/bin/sh", "-c", command], check=True, env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null"))
        git(top, "commit", "-q", "-m", "out")
        self.assertTrue(card.exists())
        self.assertEqual([name for name in self.added(top) if "board/" in name], [])
        self.assertIsNone(board_git.tracked_line(self.project))

    def test_without_a_repository_git_is_not_started(self):
        with mock.patch.object(board_git, "git", side_effect=AssertionError("git was started")):
            board_git.keep_out(self.project, True)
            self.assertIsNone(board_git.tracked_line(self.project))
        self.assertEqual((self.project / ".claude" / "board" / ".gitignore").read_text(), "*\n")

    def test_a_git_that_does_not_answer_leaves_an_older_board_as_it_is(self):
        self.repository()
        with mock.patch.object(board_git, "git", return_value=None):
            board_git.keep_out(self.project, False)
        self.assertFalse((self.project / ".claude" / "board" / ".gitignore").exists())


class SharedFolderTest(unittest.TestCase):
    def test_the_list_of_boards_stays_where_a_machine_has_it(self):
        home = Path(tempfile.mkdtemp(prefix="board-home-"))
        old, new = home / ".claude" / "river-board", home / ".river-board"
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            def folders():
                return agent.shared_folder(agent_claude), agent.shared_folder(agent_bob)
            self.assertEqual(folders(), (old, new))   # nothing there yet
            (old / "boards").mkdir(parents=True)
            self.assertEqual(folders(), (old, old))   # a machine from before 0.46.0
            (new / "boards").mkdir(parents=True)
            self.assertEqual(folders(), (new, new))   # Bob came first, and an older plugin made the other


class HookPathTest(unittest.TestCase):
    def test_a_shell_reads_the_path_in_a_hook_as_it_is(self):
        for name in ("José", "a$HOME b", 'q"uote', "back`tick", "plain folder", "back\\slash"):
            path = Path("/x") / name / "river-board" / "skills" / "board" / "board_hooks.py"
            quoted = agent_bob.hook_command(path, "start")[len("python3 "):-len(" start --agent bob")]
            shown = subprocess.run(["/bin/sh", "-c", "printf %s " + quoted], capture_output=True, text=True, env={"HOME": "/h", "PATH": "/bin:/usr/bin"}).stdout
            self.assertEqual(shown, str(path))
            self.assertEqual(board_platform.path_in_hook(quoted[1:-1]), str(path))
        self.assertEqual(board_platform.path_in_hook("/x/Jos\\u00e9/a"), "/x/José/a")  # as 0.45.0 wrote it
        self.assertEqual(agent_bob.hook_command("/x/y z.py", "stop"), 'python3 "/x/y z.py" stop --agent bob')


if __name__ == "__main__":
    unittest.main()
