"""Tests of the work on a card (river-board 0.40.0): the commits, reviews and test runs board_work.py records, the sync
with git, the backfill, the counts a shared card carries, what the hub keeps and sums, and the line on the page.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_work_0400.py
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import test_team3_page
import test_team_w2_page
from test_board import CHROME, BoardTest, wait_until
from test_hub import river_hub, shared
from test_hub_w2 import HubTest
from test_team3_link import team_files

import board_server  # noqa: E402  (test_team3_link put the skill's folder on the path)
import board_share  # noqa: E402
import board_team  # noqa: E402
import board_work  # noqa: E402

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def at(**ago):
    return board_work.iso(NOW - timedelta(**ago))


class Repo:
    """A git repository in a temporary folder, with commits of a chosen time."""

    def __init__(self, test, name="project"):
        self.folder = Path(os.path.realpath(tempfile.mkdtemp(prefix="work-repo-"))) / name
        self.folder.mkdir()
        test.addCleanup(shutil.rmtree, self.folder.parent, ignore_errors=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args, when=None):
        stamp = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when} if when else {}
        done = subprocess.run(["git", "-C", str(self.folder), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                              env=dict(os.environ, **stamp), capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def amend(self, when, *args, **files):
        """`git commit --amend` at a time of its own: the author's time stays, as git keeps it."""
        for name, text in files.items():
            (self.folder / name).write_text(text)
        self.git("add", "-A")
        done = subprocess.run(["git", "-C", str(self.folder), "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "--amend", "--no-edit", *args],
                              env=dict(os.environ, GIT_COMMITTER_DATE=when), capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return self.git("rev-parse", "HEAD")

    def commit(self, subject, when, **files):
        for name, text in files.items():
            (self.folder / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject, when=when)
        return self.git("rev-parse", "HEAD")


class StoreCase(unittest.TestCase):
    """A board's store with the cards w1 and w2."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="work-board-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.put("streams", "w1", no=1, title="One", state="running")
        self.put("streams", "w2", no=2, title="Two", state="idle")

    def put(self, collection, doc_id, **data):
        self.store.write([{"op": "set", "collection": collection, "doc_id": doc_id, "data": data}])

    def handed(self, card, repo, subject, handed_at):
        """An entry handed over at a chosen time."""
        record = board_work.record_of(self.store, card)
        record["commits"].append(board_work.new_commit(str(repo.folder), subject, handed_at))
        board_work.save(self.store, card, record)

    def commits(self, card):
        return board_work.for_page(self.store)[card]["commits"]


class SyncTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.repo = Repo(self)
        self.repo.commit("feat: start", at(days=2), a="1\n2\n3\n")

    def test_a_handed_commit_gets_its_sha_time_lines_files_and_branch(self):
        self.handed("w1", self.repo, "feat: second", at(hours=3))
        self.assertEqual(board_work.sync(self.store, NOW), {"matched": 0, "notFound": 0, "open": 1, "failed": {}})
        self.repo.git("checkout", "-q", "-b", "side")
        sha = self.repo.commit("feat: second", at(hours=2), a="1\n2\nthree\nfour\n", b="new\n")
        self.repo.git("checkout", "-q", "main")
        self.assertEqual(board_work.sync(self.store, NOW)["matched"], 1)
        entry = self.commits("w1")[0]
        self.assertEqual({key: entry[key] for key in ("sha", "committedAt", "added", "removed", "files", "branch", "notFound")},
                         {"sha": sha, "committedAt": at(hours=2), "added": 3, "removed": 1, "files": 2, "branch": "side", "notFound": False})

    def test_only_the_exact_subject_since_the_hand_over_matches(self):
        self.repo.commit("feat: same", at(hours=5), a="old")
        self.repo.commit("feat: same thing", at(hours=1), a="near")
        self.handed("w1", self.repo, "feat: same", at(hours=2))
        self.assertEqual(board_work.sync(self.store, NOW)["open"], 1)
        sha = self.repo.commit("feat: same", at(minutes=5), a="new")
        board_work.sync(self.store, NOW)
        self.assertEqual(self.commits("w1")[0]["sha"], sha)

    def test_a_commit_goes_to_the_latest_hand_over_before_it_and_the_other_entry_says_so(self):
        for card, hours in (("w1", 4), ("w2", 3)):
            self.handed(card, self.repo, "chore: bump", at(hours=hours))
        first = self.repo.commit("chore: bump", at(hours=2), a="x")
        board_work.sync(self.store, NOW)
        [one], [two] = self.commits("w1"), self.commits("w2")
        self.assertEqual((one["sha"], one["on"], two["sha"], two["on"]), (None, "w2", first, None))
        self.assertIsNone(board_work.for_page(self.store)["w1"]["counts"])
        # A second commit of that subject answers the other entry.
        second = self.repo.commit("chore: bump", at(hours=1), a="y")
        board_work.sync(self.store, NOW)
        [one], [two] = self.commits("w1"), self.commits("w2")
        self.assertEqual((one["sha"], one["on"], two["sha"]), (second, None, first))

    def test_a_command_handed_again_counts_as_the_latest(self):
        self.handed("w1", self.repo, "chore: bump", at(hours=4))
        self.handed("w2", self.repo, "chore: bump", at(hours=3))
        self.assertFalse(board_work.add(self.store, {"card": "w1", "repo": str(self.repo.folder), "subject": "chore: bump"})["added"])
        later = board_work.iso(datetime.now(timezone.utc) + timedelta(seconds=5))
        sha = self.repo.commit("chore: bump", later, a="x")
        board_work.sync(self.store)
        self.assertEqual((self.commits("w1")[0]["sha"], self.commits("w2")[0]["on"]), (sha, "w1"))

    def test_the_other_entry_still_names_the_card_after_14_days(self):
        self.handed("w1", self.repo, "chore: bump", at(days=16))
        self.handed("w2", self.repo, "chore: bump", at(days=15, hours=1))
        self.repo.commit("chore: bump", at(days=15), a="x")
        board_work.sync(self.store, NOW)
        board_work.sync(self.store, NOW)
        self.assertEqual((self.commits("w1")[0]["on"], self.commits("w1")[0]["sha"]), ("w2", None))

    def test_the_record_of_a_deleted_card_is_ignored(self):
        self.handed("w1", self.repo, "feat: kept", at(hours=3))
        self.handed("w2", self.repo, "feat: kept", at(hours=2))
        sha = self.repo.commit("feat: kept", at(hours=1), a="x")
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w2"}])
        board_work.sync(self.store, NOW)
        self.assertEqual(self.commits("w1")[0]["sha"], sha)
        self.assertEqual(list(board_work.for_page(self.store)), ["w1"])

    def test_an_amended_commit_replaces_the_old_numbers_and_counts_once(self):
        for again in (False, True):  # with and without a second work add for the amend
            with self.subTest(handed_again=again):
                card, subject = ("w2", "feat: again") if again else ("w1", "feat: x")
                self.handed(card, self.repo, subject, at(hours=5))
                old = self.repo.commit(subject, at(hours=4), a=subject + "\n" * 100)
                board_work.sync(self.store, NOW)
                self.assertEqual(self.commits(card)[0]["sha"], old)
                if again:
                    self.handed(card, self.repo, subject, at(hours=3))
                    board_work.sync(self.store, NOW)
                    self.assertEqual(board_work.for_page(self.store)[card]["counts"]["commits"], 1)  # the old numbers stay until the amend
                new = self.repo.amend(at(hours=2), **{"new-" + card: "1\n"})
                board_work.sync(self.store, NOW)
                counts = board_work.for_page(self.store)[card]["counts"]
                wanted = [line.split("\t") for line in self.repo.git("show", "--numstat", "--format=", new).splitlines()]
                self.assertEqual([entry["sha"] for entry in self.commits(card) if entry["sha"]], [new])
                self.assertEqual((counts["commits"], counts["added"]), (1, sum(int(line[0]) for line in wanted)))

    def test_a_rebase_keeps_each_commit_on_its_card(self):
        for card, handed, made in (("w1", 9, 8), ("w2", 7, 6)):
            self.handed(card, self.repo, "chore: bump", at(hours=handed))
            self.repo.commit("chore: bump", at(hours=made), **{card: card + "\n" * made})
        board_work.sync(self.store, NOW)
        before = {card: self.commits(card)[0] for card in ("w1", "w2")}
        self.repo.git("checkout", "-q", "-b", "base", "HEAD~2")
        self.repo.commit("feat: base", at(hours=5), base="b")
        self.repo.git("checkout", "-q", "main")
        self.repo.git("rebase", "-q", "base")
        board_work.sync(self.store)
        after = {card: self.commits(card)[0] for card in ("w1", "w2")}
        for card in ("w1", "w2"):
            self.assertNotEqual(after[card]["sha"], before[card]["sha"])
            self.assertEqual(after[card]["added"], before[card]["added"])

    def test_a_commit_that_vanished_keeps_its_numbers_until_something_matches(self):
        self.handed("w1", self.repo, "feat: x", at(hours=5))
        sha = self.repo.commit("feat: x", at(hours=4), a="1\n2\n3\n4\n")
        board_work.sync(self.store, NOW)
        self.repo.git("reset", "-q", "--hard", "HEAD~1")
        board_work.sync(self.store, NOW)
        self.assertEqual((self.commits("w1")[0]["sha"], self.commits("w1")[0]["added"]), (sha, 1))

    def test_only_shas_of_the_last_14_days_are_checked(self):
        self.handed("w1", self.repo, "feat: old", at(days=20))
        self.repo.commit("feat: old", at(days=19), a="x")
        board_work.sync(self.store, NOW)
        with mock.patch.object(board_work, "git", side_effect=AssertionError("git ran")):
            board_work.sync(self.store, NOW)

    def test_work_add_up_to_15_minutes_after_the_commit_still_finds_it(self):
        self.repo.commit("feat: far", at(minutes=36), a="y")
        near = self.repo.commit("feat: near", at(minutes=34), a="x")
        self.handed("w1", self.repo, "feat: near", at(minutes=20))
        self.handed("w2", self.repo, "feat: far", at(minutes=20))
        board_work.sync(self.store, NOW)
        self.assertEqual((self.commits("w1")[0]["sha"], self.commits("w2")[0]["sha"]), (near, None))

    def test_an_odd_subject_stops_nothing(self):
        self.handed("w1", self.repo, "feat: fine", at(hours=3))
        self.repo.commit("odd \x1e subject \x1f with separators", at(hours=2, minutes=30), a="o")
        sha = self.repo.commit("feat: fine", at(hours=2), a="x")
        self.assertEqual(board_work.sync(self.store, NOW)["matched"], 1)
        self.assertEqual(self.commits("w1")[0]["sha"], sha)

    def test_an_entry_without_a_commit_after_14_days_is_not_found(self):
        self.handed("w1", self.repo, "feat: never", at(days=15))
        self.handed("w1", self.repo, "feat: not yet", at(days=13))
        self.assertEqual(board_work.sync(self.store, NOW), {"matched": 0, "notFound": 1, "open": 1, "failed": {}})
        self.assertEqual([entry["notFound"] for entry in self.commits("w1")], [True, False])
        self.assertIsNone(board_work.counts(self.store.get("work", "w1")["data"]))

    def test_an_entry_added_while_git_runs_stays(self):
        self.handed("w1", self.repo, "feat: second", at(hours=3))
        self.repo.commit("feat: second", at(hours=2), a="x")
        real = board_work.commits_since

        def slow(repo, since):
            self.assertFalse(self.store.lock._is_owned())  # git never runs under the store's lock
            self.handed("w1", self.repo, "feat: third", at(hours=1))
            return real(repo, since)
        with mock.patch.object(board_work, "commits_since", slow):
            board_work.sync(self.store, NOW)
        self.assertEqual([(entry["subject"], bool(entry["sha"])) for entry in self.commits("w1")], [("feat: second", True), ("feat: third", False)])

    def test_a_repository_that_is_gone_stops_nothing_else(self):
        gone = Repo(self, "gone")
        self.handed("w1", gone, "feat: lost", at(hours=3))
        self.handed("w2", self.repo, "feat: found", at(hours=3))
        shutil.rmtree(gone.folder)
        self.repo.commit("feat: found", at(hours=2), a="x")
        answer = board_work.sync(self.store, NOW)
        self.assertEqual((answer["matched"], answer["open"], list(answer["failed"])), (1, 1, [str(gone.folder)]))

    def test_no_program_of_the_repository_runs(self):
        """A repository's own diff or text conversion program is not run by the sync."""
        mark = self.repo.folder.parent / "ran"
        self.repo.git("config", "diff.evil.textconv", "touch " + str(mark) + ";cat")
        self.repo.git("config", "diff.external", "touch " + str(mark))
        (self.repo.folder / ".gitattributes").write_text("* diff=evil\n")
        self.repo.commit("feat: second", at(hours=2), a="x\n")
        self.handed("w1", self.repo, "feat: second", at(hours=3))
        self.assertEqual(board_work.sync(self.store, NOW)["matched"], 1)
        self.assertFalse(mark.exists())


class RecordTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.repo = Repo(self)
        self.repo.commit("feat: start", at(days=2), a="1\n")

    def add(self, **body):
        return board_work.add(self.store, dict({"card": "w1", "repo": str(self.repo.folder), "subject": "feat: x"}, **body))

    def test_the_same_open_command_is_recorded_once(self):
        self.assertEqual(self.add(), {"card": "w1", "added": True})
        self.assertEqual(self.add(), {"card": "w1", "added": False})
        self.assertEqual(len(self.commits("w1")), 1)

    def test_a_subfolder_and_a_worktree_name_the_main_repository(self):
        (self.repo.folder / "deep").mkdir()
        tree = self.repo.folder.parent / "tree"
        self.repo.git("worktree", "add", "-q", "-b", "feature", str(tree))
        self.add(repo=str(self.repo.folder / "deep"))
        self.add(repo=str(tree), subject="feat: y")
        self.assertEqual({entry["repo"] for entry in self.commits("w1")}, {str(self.repo.folder)})

    def test_bad_requests_are_refused_and_write_nothing(self):
        for body, status in ((dict(card="nope"), 404), (dict(repo=str(self.board_dir)), 400), (dict(repo="relative"), 400), (dict(repo=None), 400), (dict(subject=" "), 400),
                             (dict(subject="two\nlines"), 400), (dict(subject=None), 400)):
            with self.subTest(body=body):
                with self.assertRaises(board_work.Refused) as refused:
                    self.add(**body)
                self.assertEqual(refused.exception.status, status)
        for body in ({}, {"review": " "}, {"tests": "x" * 301}, {"tests": 5}):
            with self.subTest(body=body), self.assertRaises(board_work.Refused):
                board_work.note(self.store, dict(body, card="w1"))
        self.assertEqual(self.store.listing("work"), [])

    def test_counts_sum_the_commits_found_the_reviews_and_the_last_test_line(self):
        self.repo.commit("feat: x", board_work.iso(datetime.now(timezone.utc) + timedelta(seconds=2)), a="1\n2\n", b="3\n")
        self.add()
        self.add(subject="feat: never")
        board_work.note(self.store, {"card": "w1", "review": "6 findings, 5 fixed", "tests": "918 OK"})
        board_work.note(self.store, {"card": "w1", "tests": "919 OK,\n2 Pythons"})
        board_work.sync(self.store)
        self.assertEqual(board_work.for_page(self.store)["w1"]["counts"], {"commits": 1, "added": 2, "removed": 0, "reviews": 1, "tests": "919 OK, 2 Pythons"})
        # The card's own document did not change with any of it.
        self.assertEqual(self.store.get("streams", "w1")["version"], 1)


class BackfillTest(StoreCase):
    def test_the_commands_are_read_from_shell_text(self):
        read = lambda text: board_work.commit_commands(text, "/home/me/ws")
        home = str(Path.home())
        cases = {'cd ~/dev/api && git add a.py && git commit -m "feat: one"': [(home + "/dev/api", "feat: one")],
                 'cd /x/api\ngit add a\ngit commit -m "feat: one"\ncd ../ui\ngit commit -m \'fix: two\'': [("/x/api", "feat: one"), ("/x/ui", "fix: two")],
                 'cd "/x/my repo" && git commit -m "say \\"hi\\" to \\$x"': [("/x/my repo", 'say "hi" to $x')],
                 'git -C /x/api commit --signoff -am "chore: three"': [("/x/api", "chore: three")],
                 'cd api && git commit -m "feat: one"': [("/home/me/ws/api", "feat: one")],
                 'git commit -m "no folder named"': [], 'cd /x && git commit -m "$(cat msg)"': [], 'cd /x && git commit --amend --no-edit': [],
                 'abcd /x && git commit -m "no cd here"': []}
        for text, wanted in cases.items():
            with self.subTest(text=text):
                self.assertEqual(read(text), wanted)

    def test_the_backfill_finds_the_commits_and_a_second_run_adds_nothing(self):
        repo = Repo(self)
        repo.commit("feat: one", at(days=20), a="1\n")
        repo.commit("feat: two", at(hours=2), a="1\n2\n")
        command = "cd " + str(repo.folder) + " && git commit -m \"{}\""
        self.put("items", "i1", stream="w1", kind="action", status="closed", repliedAt=board_work.iso(NOW - timedelta(days=20) + timedelta(minutes=3)),
                 blocks=[{"t": "p", "v": "Commit it."}, {"t": "code", "v": command.format("feat: one")}])
        # The same command on a second card, later: the first card keeps it.
        self.put("talk", "t1", stream="w2", who="claude", kind="update", at=at(hours=1), text=command.format("feat: one"))
        self.put("talk", "t2", stream="w2", who="claude", kind="update", at=at(hours=3), text=command.format("feat: two") + "\n" + command.format("feat: gone"))
        self.put("talk", "t3", stream="w2", who="claude", kind="update", at=at(hours=3), text='cd /no/such/repo && git commit -m "feat: elsewhere"')
        answer = board_work.backfill(self.store, "/")
        self.assertEqual({key: answer[key] for key in ("found", "added", "noRepo", "matched", "open")}, {"found": 4, "added": 3, "noRepo": 1, "matched": 2, "open": 1})
        self.assertEqual([(entry["subject"], bool(entry["sha"])) for entry in self.commits("w1")], [("feat: one", True)])
        self.assertEqual([(entry["subject"], bool(entry["sha"])) for entry in self.commits("w2")], [("feat: two", True), ("feat: gone", False)])
        before = self.store.listing("work")
        self.assertEqual({key: value for key, value in board_work.backfill(self.store, "/").items() if key in ("added", "matched")}, {"added": 0, "matched": 0})
        self.assertEqual(self.store.listing("work"), before)


class ServerTest(BoardTest):
    def test_the_commands_the_event_and_what_stays_off_the_other_channels(self):
        repo = Repo(self)
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "state": "running"}})
        pages, page = self.open_stream("page")
        waiters, waiter = self.open_stream("waiter", "home")
        self.addCleanup(page.close)
        self.addCleanup(waiter.close)
        added = self.cli("work", "add", "w1", "--repo", str(repo.folder), "--subject", "feat: now")
        self.assertEqual((added.returncode, json.loads(added.stdout)), (0, {"card": "w1", "added": True}), added.stderr)
        self.assertEqual(json.loads(self.cli("work", "note", "w1", "--review", "3 findings, 3 fixed", "--tests", "12 OK").stdout)["noted"], ["review", "tests"])
        repo.commit("feat: now", None, a="1\n2\n")
        self.assertEqual(json.loads(self.cli("work", "sync").stdout)["matched"], 1)
        counts = {"commits": 1, "added": 2, "removed": 0, "reviews": 1, "tests": "12 OK"}
        latest = lambda: ([payload["work"] for name, payload in pages if name == "work"] or [{}])[-1].get("w1", {}).get("counts")
        self.assertTrue(wait_until(lambda: latest() == counts, 5), latest())
        self.assertEqual([name for name, _ in waiters if name == "work"], [])
        # Off the generic channels, and readable by the owner only.
        self.assertEqual(self.call("GET", "/api/docs/work")[0], 404)
        self.assertEqual(self.write({"op": "set", "collection": "work", "doc_id": "w1", "data": {}})[0], 400)
        self.assertEqual((self.project / ".claude/board/data/work/w1.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.cli("snapshot").returncode, 0)
        self.assertNotIn("feat: now", (self.project / ".claude/board/snapshot.json").read_text())
        refused = self.cli("work", "add", "nope", "--repo", str(repo.folder), "--subject", "x")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("no card nope", refused.stderr)


COUNTS = {"commits": 4, "added": 612, "removed": 140, "reviews": 2, "tests": "919 OK"}
RECORD = {"commits": [dict(board_work.new_commit("/secret/path/repo", "feat: a secret subject", at(hours=2)), sha="abc", committedAt=at(hours=1), added=612, removed=140, files=3, branch="hidden-branch")] * 4,
          "notes": [{"kind": "review", "text": "found a problem in payments", "at": at(hours=1)}, {"kind": "review", "text": "ok", "at": at(hours=1)}, {"kind": "tests", "text": "919 OK", "at": at(hours=1)}]}
OLD_FIELDS = ("deadline", "area", "blockedBy")  # what a hub and a board of 0.37.0 to 0.39.0 know


class SharedFormTest(unittest.TestCase):
    CARD = {"no": 1, "title": "One", "state": "running", "updatedAt": "2026-12-22T10:00:00Z"}

    def test_the_form_carries_counts_and_no_subject_path_branch_or_review_text(self):
        form = board_share.shared_form("w1", self.CARD, [], "public", work=board_work.counts(RECORD))
        self.assertEqual(form["work"], {"commits": 4, "added": 2448, "removed": 560, "reviews": 2, "tests": "919 OK"})
        text = json.dumps(form)
        for private in ("secret", "/path", "hidden-branch", "payments", "abc"):
            self.assertNotIn(private, text)

    def test_a_card_without_work_keeps_its_hash(self):
        plain = board_share.shared_form("w1", self.CARD, [], "public")
        self.assertEqual(board_share.shared_form("w1", self.CARD, [], "public", work=board_work.counts({})), plain)
        self.assertNotIn("work", plain)

    def test_a_secret_in_the_test_line_holds_the_card(self):
        work = dict(COUNTS, tests="run with ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3")
        self.assertEqual(board_share.secret_reason(board_share.shared_form("w1", self.CARD, [], "public", work=work)), "looks like a GitHub token in the last test line")

    def test_a_secret_across_the_cut_of_the_test_line_holds_the_card(self):
        line = "x" * 80 + " ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
        counts = board_work.counts({"notes": [{"kind": "tests", "text": line, "at": at(hours=1)}]})
        sent, whole = (board_share.shared_form("w1", self.CARD, [], "public", whole=whole, work=counts) for whole in (False, True))
        self.assertEqual(len(sent["work"]["tests"]), 100)
        self.assertEqual(board_share.verdict({"data": self.CARD}, sent, (), whole)[:2], ("held", "looks like a GitHub token in the last test line"))


class BoardAndHubTest(HubTest):
    """Alice's real team link and store against the real hub, passes run by hand."""

    def setUp(self):
        super().setUp()
        self.mona = self.hub.member("Mona", "manager")[1]
        quiet = contextlib.redirect_stderr(io.StringIO())  # the link's timing lines
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        folder = Path(tempfile.mkdtemp(prefix="work-link-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        team_files(folder, "http://127.0.0.1:" + str(self.hub.port))
        team = json.loads((folder / "team.json").read_text())
        (folder / "team.json").write_text(json.dumps(dict(team, token=self.alice)))
        self.store = board_server.Store(folder / "data", folder / "board.json")
        self.link = board_team.TeamLink(self.store, folder, lambda: 0)
        self.store.write([{"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "One", "state": "running", "updatedAt": at(hours=1), "deadline": "2099-01-01"}}])
        self.store.write([{"op": "set", "collection": "work", "doc_id": "w1", "data": RECORD}])

    def full_sync(self):
        self.link.reconcile_due = True
        self.link.sync_cards(self.link.team())
        return json.loads((self.link.board_dir / "team_shared.json").read_text())["w1"]

    def seen(self, token):
        return self.hub.call("GET", "/api/card?member=alice&id=w1", token=token)[1].get("card")

    def test_the_counts_reach_a_manager_and_no_member(self):
        self.assertEqual(self.full_sync()["status"], "shared")
        self.assertEqual(self.seen(self.mona)["work"], board_work.counts(RECORD))
        self.assertNotIn("work", self.seen(self.bob))
        self.assertEqual(self.seen(self.bob)["deadline"], "2099-01-01")

    def test_a_write_of_the_work_marks_the_card_for_sharing(self):
        self.full_sync()
        self.link.dirty = {}
        board_work.note(self.store, {"card": "w1", "review": "one more"})
        self.assertEqual(list(self.link.dirty), ["w1"])
        with mock.patch.object(self.link, "cards_due", lambda: True):
            self.link.sync_cards(self.link.team())
        self.assertEqual(self.seen(self.mona)["work"]["reviews"], 3)

    def test_a_0_39_0_hub_gets_the_card_without_work(self):
        """The hub of 0.37.0 to 0.39.0 does not list `work` in its hello and refuses a card that has it."""
        with mock.patch.object(river_hub, "CARD_OPTIONAL_KEYS", OLD_FIELDS):
            self.assertEqual(self.refused(self.alice, shared("w1", work=COUNTS)), "unknown fields: work")  # it does refuse
            self.assertEqual(self.hub.call("GET", "/api/hello")[1]["fields"], list(OLD_FIELDS) + ["decisionIds"])
            entry = self.full_sync()
            self.assertEqual((entry["status"], entry["reason"]), ("shared", None))
            self.assertNotIn("work", self.seen(self.mona))
            self.assertEqual(self.seen(self.mona)["deadline"], "2099-01-01")
        # The hub is updated: the board reads its fields at the reconnect and puts the card again, with its work.
        self.full_sync()
        self.assertEqual(self.seen(self.mona)["work"], board_work.counts(RECORD))

    def test_a_backfill_before_the_hubs_update_is_a_baseline(self):
        """The rollout's order: a sharing board backfills while the hub is 0.39.0, then the hub is updated in place."""
        with mock.patch.object(river_hub, "CARD_OPTIONAL_KEYS", OLD_FIELDS):
            self.store.write([{"op": "delete", "collection": "work", "doc_id": "w1"}])
            self.full_sync()
            self.store.write([{"op": "set", "collection": "work", "doc_id": "w1", "data": RECORD}])
            with mock.patch.object(self.link, "cards_due", lambda: True):
                self.link.sync_cards(self.link.team())
        self.server.hub = river_hub.Hub(self.server.data)
        self.full_sync()
        self.assertEqual(self.seen(self.mona)["work"]["commits"], 4)
        self.assertEqual(self.hub.call("GET", "/api/insights", token=self.mona)[1]["team"]["work"]["commits"], 0)

    def test_a_0_39_0_board_works_with_the_new_hub(self):
        """A board that knows neither `work` nor the permissions: its cards are taken, and what it reads is unchanged."""
        with mock.patch.object(board_share, "OPTIONAL_KEYS", OLD_FIELDS), mock.patch.object(board_work, "counts", lambda record: None):
            self.assertEqual(self.full_sync()["status"], "shared")
            self.assertEqual(self.link.hub_fields, set(OLD_FIELDS) | {"decisionIds"})
            self.assertEqual(set(self.seen(self.mona)) - set(board_share.shared_form("w1", {}, [], "public")), {"deadline"})
            self.link.refresh_cache(poll=True, insights=True)
            self.assertTrue(self.link.hub_ok, self.link.hub_error)
            self.assertEqual([m["role"] for m in self.link.cache["members"]], ["member", "member", "member"])
            self.assertEqual(self.link.cache["insights"]["role"], "member")
            self.assertEqual([row["member"] for row in self.link.cache["insights"]["people"]], ["alice"])


class HubWorkTest(HubTest):
    """What the hub accepts, and Insights' sums over the window."""

    def setUp(self):
        super().setUp()
        self.mona = self.hub.member("Mona", "manager")[1]
        for token in (self.alice, self.bob):
            self.put(token)  # the first reconcile: the puts below are no full upload

    def put(self, token, *cards, **extra):
        return super().put(token, *cards, **dict({"reconciled": not cards and not extra}, **extra))

    def work(self, token=None):
        answer = self.hub.call("GET", "/api/insights?weeks=2", token=token or self.mona)[1]
        return answer["team"]["work"], {row["member"]: row["work"] for row in answer["people"] if any(row["work"].values())}

    def test_only_counts_in_the_known_shape_are_taken(self):
        self.assertIsNone(self.refused(self.alice, shared("w1", work=COUNTS)))
        self.assertIsNone(self.refused(self.alice, shared("w2", work=dict(COUNTS, tests=None))))
        for bad in (dict(COUNTS, commits=-1), dict(COUNTS, added="612"), dict(COUNTS, reviews=True), dict(COUNTS, tests="x" * 101), dict(COUNTS, subjects=["feat: x"]),
                    {"commits": 1}, [], None):
            with self.subTest(work=bad):
                self.assertEqual(self.refused(self.alice, shared("w3", work=bad)), "wrong type or length: work")

    def test_insights_sum_what_the_counts_gained(self):
        self.put(self.alice, shared("w1", work=COUNTS))
        self.put(self.alice, shared("w1", work=dict(COUNTS, commits=6, added=700, reviews=3)))
        self.put(self.bob, shared("b1", work=dict(COUNTS, commits=1, added=10, removed=0, reviews=0)))
        total = {"commits": 7, "added": 710, "removed": 140, "reviews": 3}
        self.assertEqual(self.work(), (total, {"alice": {"commits": 6, "added": 700, "removed": 140, "reviews": 3}, "bob": {"commits": 1, "added": 10, "removed": 0, "reviews": 0}}))
        self.assertEqual(self.work(self.bob), (total, {"bob": {"commits": 1, "added": 10, "removed": 0, "reviews": 0}}))  # their own row
        # An archived card's work keeps counting; a private one's counts nowhere.
        self.post(self.alice, {"drop": ["w1"], "archived": ["w1"]})
        self.assertEqual(self.work()[0], total)
        self.put(self.bob, shared("b1", private=True, work=dict(COUNTS, commits=2)))
        self.assertEqual(self.work()[0], {"commits": 6, "added": 700, "removed": 140, "reviews": 3})

    def test_counts_of_a_full_upload_or_of_a_card_shared_again_are_a_start(self):
        self.put(self.alice, shared("w1", work=COUNTS), reconciled=True)
        self.assertEqual(self.work()[0]["commits"], 0)
        self.put(self.alice, shared("w1", work=dict(COUNTS, commits=5)), reconciled=True)  # one more since: it counts
        self.assertEqual(self.work()[0], {"commits": 1, "added": 0, "removed": 0, "reviews": 0})
        self.put(self.alice, drop=["w1"])
        self.put(self.alice, shared("w1", work=dict(COUNTS, commits=5)))
        self.assertEqual(self.work()[0]["commits"], 1)

    def test_a_change_of_the_counts_is_no_change_of_the_card(self):
        card = shared("w1", state="running", work=COUNTS)
        self.put(self.alice, card)
        before = self.hub.call("GET", "/api/insights?weeks=2", token=self.mona)[1]
        moved = [entry["effectiveAt"] for entry in self.server.hub.cards["alice"].values()]
        self.put(self.alice, dict(card, work=dict(COUNTS, commits=9)))  # its counts alone, not the time in it
        after = self.hub.call("GET", "/api/insights?weeks=2", token=self.mona)[1]
        self.assertEqual(after["team"]["perWeek"], before["team"]["perWeek"])
        self.assertEqual([entry["effectiveAt"] for entry in self.server.hub.cards["alice"].values()], moved)
        self.server.hub = river_hub.Hub(self.server.data)  # and the log reads back the same
        self.assertEqual(self.work()[0]["commits"], 9)


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class WorkPageTest(unittest.TestCase):
    """The line on a card's head and its list, and the line of a teammate's card."""

    probe = test_team3_page.PageChromeTest.probe
    team = test_team3_page.PageChromeTest.team

    def test_the_line_opens_the_list(self):
        found = dict(board_work.new_commit("/dev/api", "feat: ship", at(hours=2)), sha="abc123", committedAt=at(hours=1), added=612, removed=140, files=3, branch="main")
        waiting, gone = board_work.new_commit("/dev/ui", "fix: later", at(hours=1)), dict(board_work.new_commit("/dev/ui", "fix: never", at(days=20)), notFound=True)
        elsewhere = dict(board_work.new_commit("/dev/ui", "chore: bump", at(days=2)), on="w3")
        work = {"w1": {"commits": [found, waiting, gone, elsewhere], "notes": [{"kind": "tests", "text": "919 OK, 2 Pythons", "at": at(hours=1)}, {"kind": "review", "text": "6 findings", "at": at(hours=2)}],
                       "counts": {"commits": 1, "added": 612, "removed": 140, "reviews": 1, "tests": "919 OK, 2 Pythons"}},
                "w2": {"commits": [waiting], "notes": [], "counts": None}}
        streams = [{"id": id, "no": n, "title": "Card " + id, "state": "running"} for n, id in enumerate(("w1", "w2", "w3"), 1)]
        result = self.probe({"docs": {"streams": streams}, "work": work}, """
workChanged(fixture.work); await wait(50);
const line = (id) => byId("work-" + id) ? byId("work-" + id).textContent : null;
const rows = (id) => [...byId(id).querySelectorAll("tr")].slice(1).map(r => [...r.children].slice(1).map(c => c.textContent));
const result = { lines: ["w1", "w2", "w3"].map(line), closed: !!byId("worklist-w1") };
byId("work-w1").click(); await wait(50);
Object.assign(result, { open: byId("head-w1").getAttribute("aria-expanded"), commits: rows("workCommits-w1"), notes: rows("workNotes-w1") });
byId("work-w1").click(); await wait(50);
Object.assign(result, { again: !!byId("worklist-w1"), stillOpen: byId("head-w1").getAttribute("aria-expanded") });
finish(result);
""")
        self.assertEqual(result["lines"], ["1 commit, +612 -140, 1 review, tests 919 OK, 2 Pythons", "1 commit handed over", None])
        self.assertEqual((result["closed"], result["open"], result["again"], result["stillOpen"]), (False, "true", False, "true"))
        self.assertEqual(result["commits"], [["api", "feat: ship", "+612 -140 in 3 files", "main"], ["ui", "fix: later", "not committed yet", ""], ["ui", "chore: bump", "counted on W3", ""], ["ui", "fix: never", "not found", ""]])
        self.assertEqual(result["notes"], [["Review", "6 findings"], ["Tests", "919 OK, 2 Pythons"]])

    def test_a_teammates_card_shows_the_counts_only_when_the_hub_sent_them(self):
        script = """
byId("info-t:team").click(); await wait(100);
document.querySelector('#cardsTable tr[data-card="alice/a12"]').click(); await wait(100);
finish({ panel: byId("teamPanel").textContent });
"""
        for work, shown in ((COUNTS, True), (None, False)):
            with self.subTest(shown=shown):
                card = dict({"id": "a12", "label": "W12", "title": "Ship", "state": "running"}, **({"work": work} if work else {}))
                panel = self.probe({"team": self.team(), "cards": {"alice": [card]}, "card": {"alice/a12": {"card": card}}}, script)["panel"]
                self.assertEqual("Work: 4 commits, +612 -140, 2 reviews, tests 919 OK" in panel, shown)
                self.assertEqual("Work:" in panel, shown)


if __name__ == "__main__":
    unittest.main()
