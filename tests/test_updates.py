"""Tests for the update check (board_updates.py), the ping's published version, the changelog route and the changelog
itself. Standard library only. No test reaches the network: a local server stands in for GitHub.

Run from the plugin folder:
  python3 -m unittest discover -s tests
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from test_board import CLI, PLUGIN_VERSION, SKILL, BoardTest

sys.path.insert(0, str(SKILL))
import agent_claude  # noqa: E402
import board_server  # noqa: E402
import board_updates  # noqa: E402

OPTION = "CLAUDE_PLUGIN_OPTION_CHECK_UPDATES"

PLUGIN = SKILL.parent.parent
CHANGELOG = PLUGIN / "CHANGELOG.md"
PUBLISHED_CHANGELOG = """# Changelog

## Unreleased

- Not out yet.

## 0.99.0 (2026-12-30)

- A thing from the future.

## 0.98.1 to 0.98.3 (2026-12-29)

- A fix in three steps,
  told on two lines.
- Another line.
"""


class FakeGitHub:
    """A local server that answers raw.githubusercontent.com's paths from `files`, after `delay` seconds."""

    def __init__(self):
        self.files, self.asked, self.delay = {}, [], 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.asked.append(self.path)
                time.sleep(fake.delay)
                body = fake.files.get(self.path)
                try:
                    self.send_response(200 if body is not None else 404)
                    self.end_headers()
                    self.wfile.write((body or "Not Found").encode())
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.host = "http://127.0.0.1:" + str(self.server.server_port)

    def publish(self, version, changelog=PUBLISHED_CHANGELOG, root="/owner/repo/HEAD/plugins/river-board/"):
        self.files[root + ".claude-plugin/plugin.json"] = json.dumps({"name": "river-board", "version": version})
        self.files[root + "CHANGELOG.md"] = changelog

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class UpdateCheckTest(BoardTest):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp(prefix="board-home-"))
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(OPTION, None)  # the check is on, as by default
        (self.board_home / board_updates.OFF_FILE).unlink()
        self.github = FakeGitHub()
        self.addCleanup(self.github.stop)
        # One check at a time runs in this process. Its thread gives the lock back a moment after its answer is kept, and the next test needs it.
        self.addCleanup(lambda: self.assertTrue(wait_for(lambda: not board_updates.refreshing.locked(), 10)))
        host = mock.patch.object(board_updates, "RAW_HOST", self.github.host)
        host.start()
        self.addCleanup(host.stop)

    def marketplace(self, source, plugin_source="./plugins/river-board", name="mk"):
        """Claude Code's record of a marketplace and its clone, and river-board installed from it at user scope."""
        plugins = self.home / ".claude" / "plugins"
        clone = plugins / "marketplaces" / name
        (clone / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (clone / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": name, "plugins": [
            {"name": "bearings", "source": "./plugins/bearings"}, {"name": "river-board", "source": plugin_source}]}))
        (plugins / "known_marketplaces.json").write_text(json.dumps({name: {"source": source, "installLocation": str(clone)}}))
        (plugins / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"river-board@" + name: [
            {"scope": "user", "version": PLUGIN_VERSION, "installPath": str(PLUGIN)}]}}))

    def cache(self, base=None):
        """The entry published.json keeps for an address, the fake GitHub's river-board folder by default."""
        return json.loads((self.board_home / board_updates.CACHE_FILE).read_text())[base or self.github.host + "/owner/repo/HEAD/plugins/river-board/"]

    def set_cache(self, entry, base=None):
        path = self.board_home / board_updates.CACHE_FILE
        kept = json.loads(path.read_text()) if path.exists() else {}
        kept[base or self.github.host + "/owner/repo/HEAD/plugins/river-board/"] = entry
        path.write_text(json.dumps(kept))

    def ago(self, **delta):
        return board_updates.stamp(datetime.now(timezone.utc) - timedelta(**delta))

    def clone(self, origin, listed=True):
        """A git clone of the marketplace with river-board in it. Gives river-board's folder."""
        clone = Path(tempfile.mkdtemp(prefix="board clone-")).resolve()
        plugin = clone / "plugins" / "river-board"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.44.0"}))
        if listed:
            (clone / ".claude-plugin").mkdir()
            (clone / ".claude-plugin" / "marketplace.json").write_text("{}")
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "config", "remote.origin.url", origin], check=True)
        return plugin

    def test_a_clone_asks_its_own_repository_and_the_page_gets_the_two_commands(self):
        for origin in ("https://github.com/owner/repo.git", "https://name" + ":not-a-token@github.com/owner/repo", "git@github.com:owner/repo.git"):
            plugin = self.clone(origin)
            self.assertEqual(board_updates.clone_of(plugin), (str(plugin.parents[1]), self.github.host + "/owner/repo/HEAD/plugins/river-board/"))
        self.github.publish("0.99.0")
        with mock.patch.object(board_server, "PLUGIN_ROOT", plugin):
            for name in ("bob", "codex"):
                with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": name}):
                    board_updates.published_at(board_updates.clone_of(plugin)[1], wait=True)
                    published, found = board_server.published_and_clone(self.project)
                    self.assertEqual((published["version"], found["version"], found["folder"]), ("0.99.0", "0.44.0", str(plugin.parents[1])))
                    self.assertEqual(found["commands"], ["git -C '" + str(plugin.parents[1]) + "' pull",
                                                         "python3 '" + str(plugin / "skills" / "board" / "board.py") + "' init --agent " + name + " --yes"])
            self.assertEqual(len(self.github.asked), 2)  # plugin.json and the changelog, once a day for both agents
            # Claude Code has its own list of installs: a checkout of the plugin it runs from is not asked about.
            with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "claude"}):
                self.assertEqual(board_server.published_and_clone(self.project), (None, None))
            (self.board_home / board_updates.OFF_FILE).write_text("off\n")
            with mock.patch.dict(os.environ, {"RIVER_BOARD_AGENT": "bob"}):
                self.assertIsNone(board_server.published_and_clone(self.project)[0])

    def test_a_folder_that_is_no_clone_of_a_marketplace_on_github_is_not_asked_about(self):
        loose = Path(tempfile.mkdtemp(prefix="board-loose-")) / "plugins" / "river-board"
        loose.mkdir(parents=True)
        for plugin in (self.clone("https://gitlab.com/owner/repo.git"), self.clone("https://github.com/owner/repo.git", listed=False), loose):
            self.assertIsNone(board_updates.clone_of(plugin))
        plugin = self.clone("https://github.com/owner/other.git")
        with mock.patch.dict(os.environ, {"PATH": "/nowhere"}):  # no git
            self.assertIsNone(board_updates.clone_of(plugin))

    def test_the_address_comes_from_the_marketplace_as_claude_code_knows_it(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.assertEqual(board_updates.published_base("mk"), self.github.host + "/owner/repo/HEAD/plugins/river-board/")
        self.marketplace({"source": "github", "repo": "owner/repo", "ref": "stable"}, plugin_source="./plugins/river-board/")
        self.assertEqual(board_updates.published_base("mk"), self.github.host + "/owner/repo/stable/plugins/river-board/")
        self.marketplace({"source": "git", "url": "https://github.com/owner/repo.git"}, plugin_source="./")
        self.assertEqual(board_updates.published_base("mk"), self.github.host + "/owner/repo/HEAD/")
        for url in ["git@github.com:owner/repo.git", "ssh://git@github.com/owner/repo.git", "http://github.com/owner/repo", "git://github.com/owner/repo.git"]:
            self.marketplace({"source": "url", "url": url})
            self.assertEqual(board_updates.published_base("mk"), self.github.host + "/owner/repo/HEAD/plugins/river-board/", url)
        # A bare name resolves under metadata.pluginRoot; a "./" path ignores it.
        self.marketplace({"source": "github", "repo": "owner/repo"}, plugin_source="river-board")
        self.assertIsNone(board_updates.published_base("mk"))
        listing = self.home / ".claude" / "plugins" / "marketplaces" / "mk" / ".claude-plugin" / "marketplace.json"
        listing.write_text(json.dumps(dict(json.loads(listing.read_text()), metadata={"pluginRoot": "./plugins"})))
        self.assertEqual(board_updates.published_base("mk"), self.github.host + "/owner/repo/HEAD/plugins/river-board/")
        self.assertEqual(agent_claude.plugin_folder("./other/river-board", "./plugins"), "other/river-board")
        self.assertEqual(agent_claude.plugin_folder(".", None), "")
        # An entry with a repository of its own, as cc-plugins has since 0.50.0: that one is asked, also from a marketplace in a local folder.
        for own, asked in [({"source": "github", "repo": "owner/river-board"}, "/owner/river-board/HEAD/"),
                           ({"source": "url", "url": "https://github.com/owner/river-board.git", "ref": "stable"}, "/owner/river-board/stable/")]:
            for source in ({"source": "github", "repo": "owner/repo"}, {"source": "directory", "path": "/somewhere"}):
                self.marketplace(source, own)
                self.assertEqual(board_updates.published_base("mk"), self.github.host + asked)
        # No published version: a local folder, another git host, river-board from a source of its own there, an unknown name.
        for source, plugin_source in [({"source": "directory", "path": "/somewhere"}, "./plugins/river-board"),
                                      ({"source": "git", "url": "https://gitlab.example.com/owner/repo.git"}, "./plugins/river-board"),
                                      ({"source": "git", "url": "https://github.com/owner/repo/tree/main"}, "./plugins/river-board"),
                                      ({"source": "github", "repo": "owner/repo"}, {"source": "url", "url": "https://gitlab.example.com/owner/river-board.git"}),
                                      ({"source": "github", "repo": "owner/repo"}, "../outside")]:
            self.marketplace(source, plugin_source)
            self.assertIsNone(board_updates.published_base("mk"), source)
        self.assertIsNone(board_updates.published_base("other"))

    def test_a_newer_published_version_is_kept_for_a_day(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.github.publish("0.99.0")
        self.assertEqual(board_updates.published("mk", wait=True), {"version": "0.99.0", "changelog": PUBLISHED_CHANGELOG})
        self.assertEqual(len(self.github.asked), 2)  # plugin.json, then CHANGELOG.md
        # Asked again within the day: what was kept, no request.
        self.github.publish("1.0.0")
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.assertEqual(len(self.github.asked), 2)
        # A day later: asked again.
        self.set_cache(dict(self.cache(), checkedAt=self.ago(hours=25)))
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "1.0.0")
        self.assertEqual(len(self.github.asked), 4)

    def test_the_ping_does_not_wait_for_github(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.github.publish("0.99.0")
        self.github.delay = 1
        started = time.monotonic()
        self.assertIsNone(board_updates.published("mk"))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertTrue(wait_for(lambda: board_updates.published("mk") is not None, 10))
        self.assertEqual(board_updates.published("mk")["version"], "0.99.0")

    def test_the_same_version_is_kept_as_it_is(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.github.publish(PLUGIN_VERSION)
        self.assertEqual(board_updates.published("mk", wait=True)["version"], PLUGIN_VERSION)

    def test_a_refusal_is_tried_again_after_a_day_a_network_failure_after_an_hour(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        # A 404 (a wrong path, a private repository) waits a day.
        self.assertEqual(board_updates.published("mk", wait=True), {"version": None, "changelog": None})
        self.assertEqual(len(self.github.asked), 1)
        self.assertAlmostEqual(seconds_until(self.cache()["retryAt"]), 24 * 3600, delta=60)
        self.github.publish("0.99.0")
        self.assertIsNone(board_updates.published("mk", wait=True)["version"])
        self.set_cache(dict(self.cache(), retryAt=self.ago(minutes=1)))
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.assertNotIn("retryAt", self.cache())
        # A failure after a success keeps the version it had. A plugin.json without a version waits an hour.
        self.set_cache(dict(self.cache(), checkedAt=self.ago(days=2)))
        self.github.files["/owner/repo/HEAD/plugins/river-board/.claude-plugin/plugin.json"] = json.dumps({"name": "river-board"})
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.assertAlmostEqual(seconds_until(self.cache()["retryAt"]), 3600, delta=60)

    def test_an_answer_that_is_not_http_says_nothing_and_waits_an_hour(self):
        # A captive portal or a broken connection: http.client raises its own errors, not OSError.
        garbage = socket.socket()
        garbage.bind(("127.0.0.1", 0))
        garbage.listen(5)
        threading.Thread(target=lambda: [answer_garbage(garbage) for _ in range(5)], daemon=True).start()
        self.addCleanup(garbage.close)
        self.marketplace({"source": "github", "repo": "owner/repo"})
        with mock.patch.object(board_updates, "RAW_HOST", "http://127.0.0.1:%d" % garbage.getsockname()[1]):
            self.assertEqual(board_updates.published("mk", wait=True), {"version": None, "changelog": None})
            entry = self.cache("http://127.0.0.1:%d/owner/repo/HEAD/plugins/river-board/" % garbage.getsockname()[1])
        self.assertIn("retryAt", entry)
        self.assertFalse(board_updates.refreshing.locked())

    def test_boards_from_two_marketplaces_keep_their_own_answers(self):
        self.github.publish("0.99.0")
        self.github.publish("0.98.0", root="/other/place/HEAD/plugins/river-board/")
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.marketplace({"source": "github", "repo": "other/place"}, name="mk2")
        self.assertEqual(board_updates.published("mk2", wait=True)["version"], "0.98.0")
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.assertEqual(len(self.github.asked), 4)  # each address once, plugin.json and CHANGELOG.md
        # A published.json from before, one answer at its top level, is read as nothing kept and replaced.
        (self.board_home / board_updates.CACHE_FILE).write_text(json.dumps({"url": "x", "checkedAt": self.ago(minutes=1), "version": "9.9.9"}))
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")
        self.assertNotIn("url", json.loads((self.board_home / board_updates.CACHE_FILE).read_text()))

    def test_writers_at_once_never_leave_a_broken_file(self):
        bases = ["https://example.invalid/%d/" % n for n in range(40)]
        threads = [threading.Thread(target=board_updates.keep, args=(base, {"checkedAt": "x", "version": "1.0.0", "changelog": "x" * 20000})) for base in bases]
        reads = []
        reader = threading.Thread(target=lambda: [reads.append(board_updates.read_json(self.board_home / board_updates.CACHE_FILE)) for _ in range(200)])
        for thread in threads + [reader]:
            thread.start()
        for thread in threads + [reader]:
            thread.join()
        kept = json.loads((self.board_home / board_updates.CACHE_FILE).read_text())
        self.assertTrue(kept and all(entry["version"] == "1.0.0" for entry in kept.values()))
        # A reader may find no file yet, never a half-written one; no temporary file is left behind.
        self.assertTrue(all(read is None or isinstance(read, dict) for read in reads))
        self.assertTrue(any(isinstance(read, dict) for read in reads + [kept]))
        self.assertEqual([p.name for p in self.board_home.iterdir() if p.name.endswith(".tmp")], [])

    def test_a_timeout_says_nothing(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.github.publish("0.99.0")
        self.github.delay = 1
        with mock.patch.object(board_updates, "TIMEOUT_SECONDS", 0.2):
            started = time.monotonic()
            self.assertEqual(board_updates.published("mk", wait=True), {"version": None, "changelog": None})
        self.assertLess(time.monotonic() - started, 1)

    def test_the_option_off_or_a_local_marketplace_asks_nothing(self):
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.github.publish("0.99.0")
        with mock.patch.dict(os.environ, {OPTION: "false"}):
            self.assertIsNone(board_updates.published("mk", wait=True))
        # The hook records the option for the server, which is not started with it.
        hook = lambda option: subprocess.run([sys.executable, str(CLI), "meters-setup", "--hook"], input="{}", capture_output=True, text=True, timeout=30,
                                             env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project), PYTHONDONTWRITEBYTECODE="1", **{OPTION: option}))
        self.assertEqual(hook("false").returncode, 0)
        self.assertTrue((self.board_home / board_updates.OFF_FILE).exists())
        self.assertIsNone(board_updates.published("mk", wait=True))
        # No option given (an older Claude Code): the choice stays.
        environment = {key: value for key, value in os.environ.items() if key != OPTION}
        result = subprocess.run([sys.executable, str(CLI), "meters-setup", "--hook"], input="{}", capture_output=True, text=True, timeout=30,
                                env=dict(environment, CLAUDE_PROJECT_DIR=str(self.project), PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(result.returncode, 0)
        self.assertTrue((self.board_home / board_updates.OFF_FILE).exists())
        self.assertEqual(hook("true").returncode, 0)
        self.assertFalse((self.board_home / board_updates.OFF_FILE).exists())
        self.marketplace({"source": "directory", "path": str(self.home)})
        self.assertIsNone(board_updates.published("mk", wait=True))
        self.assertEqual(self.github.asked, [])
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.assertEqual(board_updates.published("mk", wait=True)["version"], "0.99.0")

    def test_the_ping_and_the_changelog_route_carry_the_published_version(self):
        # A kept answer from today: the server reads it and asks nothing. A dead proxy fails any request it would make.
        self.marketplace({"source": "github", "repo": "owner/repo"})
        self.set_cache({"checkedAt": board_updates.stamp(datetime.now(timezone.utc)), "version": "0.99.0", "changelog": PUBLISHED_CHANGELOG},
                       base="https://raw.githubusercontent.com/owner/repo/HEAD/plugins/river-board/")
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}):
            self.start_server()
        answer = self.call("GET", "/api/ping")[1]
        self.assertEqual((answer["installed"], answer["published"]), (PLUGIN_VERSION, "0.99.0"))
        # The newest changelog it can read is the published one; Unreleased is left out.
        entries = self.call("GET", "/api/changelog")[1]["entries"]
        self.assertEqual(entries, [
            {"title": "0.99.0", "version": "0.99.0", "date": "2026-12-30", "lines": ["A thing from the future."]},
            {"title": "0.98.1 to 0.98.3", "version": "0.98.3", "date": "2026-12-29", "lines": ["A fix in three steps, told on two lines.", "Another line."]}])
        self.assertEqual(self.call("GET", "/api/changelog", token="")[0], 403)
        # The page knows the version of the server that served it.
        page = self.call("GET", "/", token="")[1].decode()
        self.assertIn("version: " + json.dumps(PLUGIN_VERSION) + ",", page)

    def test_without_a_published_version_the_changelog_is_the_servers_own(self):
        self.marketplace({"source": "directory", "path": str(self.home)})
        self.start_server()
        self.assertIsNone(self.call("GET", "/api/ping")[1]["published"])
        entries = self.call("GET", "/api/changelog")[1]["entries"]
        self.assertEqual(entries, board_updates.changelog_entries(CHANGELOG.read_text()))
        self.assertEqual(self.github.asked, [])


def seconds_until(text):
    return (datetime.fromisoformat(text.replace("Z", "+00:00")) - datetime.now(timezone.utc)).total_seconds()


def answer_garbage(listener):
    """Answers one request with bytes that are not HTTP, as a captive portal or a broken proxy can."""
    try:
        connection, _ = listener.accept()
        connection.recv(4096)
        connection.sendall(b"hello, this is not http\r\n\r\n")
        connection.close()
    except OSError:
        pass


def wait_for(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def heading_covers(entries, version):
    """True when a heading names the version, or a run "<first> to <last>" holds it, read as the parser reads runs."""
    key = lambda text: tuple(int(part) for part in text.split("."))
    return any(key(entry["title"].split(" to ")[0]) <= key(version) <= key(entry["version"]) for entry in entries)


class ChangelogTest(unittest.TestCase):
    def test_the_version_in_plugin_json_has_a_heading(self):
        # A pull request adds its lines under "## Unreleased"; whoever merges and bumps the version renames that heading
        # to "## <version> (<date>)". Unreleased, or a version not bumped yet, may sit above it.
        text = CHANGELOG.read_text()
        self.assertTrue(heading_covers(board_updates.changelog_entries(text), PLUGIN_VERSION), "CHANGELOG.md has no heading '## " + PLUGIN_VERSION + " (<date>)'")
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual([h for h in headings if not board_updates.HEADING.fullmatch(h)], [])
        self.assertNotIn("## Unreleased", headings[1:])

    def test_a_run_of_versions_covers_each_of_them(self):
        entries = board_updates.changelog_entries("## 0.29.4 (2026-12-20)\n- A.\n\n## 0.29.1 to 0.29.3 (2026-12-19)\n- B.\n\n## 0.29.0 (2026-12-17)\n- C.\n")
        for version in ["0.29.0", "0.29.1", "0.29.2", "0.29.3", "0.29.4"]:
            self.assertTrue(heading_covers(entries, version), version)
        for version in ["0.28.9", "0.29.5", "0.30.2"]:
            self.assertFalse(heading_covers(entries, version), version)
        self.assertFalse(heading_covers([], "0.29.0"))

    def test_the_changelog_goes_back_to_the_first_version_newest_first(self):
        entries = board_updates.changelog_entries(CHANGELOG.read_text())
        self.assertEqual(entries[-1]["version"], "0.1.0")
        versions = [tuple(int(p) for p in e["version"].split(".")) for e in entries]
        self.assertEqual(versions, sorted(versions, reverse=True))
        self.assertEqual(len(set(versions)), len(versions))
        self.assertTrue(all(entry["lines"] for entry in entries))


if __name__ == "__main__":
    unittest.main()
