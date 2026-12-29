"""The published river-board version, for the page's update dot, and the changelog, for its What's new.

Once a day the board's server reads river-board's plugin.json and CHANGELOG.md as the marketplace it was installed
from publishes them on GitHub: the repository, ref and folder the agent adapter finds for that marketplace
(agent_claude.published_source). That is the only address asked, with a plain GET that sends nothing about the board or the person, and a short
timeout. An entry with a repository of its own, as cc-plugins has since 0.50.0, is asked there. A marketplace in a local folder publishes
nothing, so there is no check. An agent that runs river-board from a git clone
(the adapter's RUNS_FROM_CLONE: Codex and IBM Bob) has no marketplace: there the clone's own GitHub repository is asked, the
same way. Nothing is ever pulled: the page shows the two commands, or install.sh's one line for the folder it keeps. The answer is kept in
published.json in the river-board folder (agent.shared_folder, or $RIVER_BOARD_HOME), one entry per address, so
boards installed from different marketplaces keep their own. A failure keeps what was kept and says nothing. It is
tried again after an hour, or after a day when GitHub answered 4xx (a wrong path or a private repository).

The plugin option `check_updates` turns the check off. The agent gives the option to the plugin's hooks, not to the
board's server, so the SessionStart hook records an off choice as the file check_updates_off in the same folder.
"""

import functools
import json
import os
import re
import shlex
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_platform

OPTION = "check_updates"
OFF_FILE = "check_updates_off"
CACHE_FILE = "published.json"
RAW_HOST = "https://raw.githubusercontent.com"
TIMEOUT_SECONDS = 5
CHECK_EVERY = timedelta(days=1)
RETRY_AFTER = timedelta(hours=1)        # after a network failure
RETRY_AFTER_REFUSAL = timedelta(days=1)  # after an HTTP 4xx answer
MANIFEST_MAX = 64 * 1024
CHANGELOG_MAX = 256 * 1024
GIT_SECONDS = 5
SOURCE = "https://github.com/roy651/river-board"
INSTALL_LINE = "curl -fsSL " + RAW_HOST + "/roy651/river-board/main/install.sh | sh"
# On Windows, in Git Bash, the person downloads the script, looks at it and runs it: three lines, one after the other.
# The shell writes the file: the curl of Git Bash writes none (-o) in a home folder whose name has letters that the machine's old code page has not.
SCRIPT_KEPT = "~/river-board-install.sh"
INSTALL_STEPS = ["curl -fsSL " + RAW_HOST + "/roy651/river-board/main/install.sh > " + SCRIPT_KEPT, "less " + SCRIPT_KEPT, "sh " + SCRIPT_KEPT]
ON_WINDOWS = "https://github.com/roy651/river-board/blob/main/docs/reference.md#on-windows"
INSTALL_RECORD = ".river-board-install.json"   # in the folder install.sh keeps: its source, commit and files (board_install.py)
VERSION = re.compile(r"\d+(\.\d+)*")

refreshing = threading.Lock()  # one check at a time


def folder():
    base = os.environ.get("RIVER_BOARD_HOME")
    return Path(base) if base else agent.shared_folder()


def option_off():
    """The option as the agent gives it to the hook. Left out counts as on, the option's default."""
    return agent.current().plugin_option(OPTION).strip().lower() in ("false", "0", "no")


def record_choice():
    """The SessionStart hook's part: writes check_updates_off when the option is off, removes it when the option is
    on. With no option given (an older Claude Code, say) the choice stays as it was, as it does with a folder that
    cannot be written."""
    path = folder() / OFF_FILE
    given = agent.current().plugin_option(OPTION).strip().lower()
    try:
        if option_off():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("off\n", encoding="utf-8")
        elif given in ("true", "1", "yes"):
            path.unlink(missing_ok=True)
    except OSError:
        pass


def checks_on():
    return not option_off() and not (folder() / OFF_FILE).exists()


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def published_base(marketplace):
    """The raw.githubusercontent.com address of river-board's folder in the marketplace's GitHub repository, ending in
    "/", or None when the marketplace is not on GitHub or its files do not say where river-board is."""
    source = agent.current().published_source(marketplace)
    if source is None:
        return None
    repo, ref, path = source
    return "/".join(part for part in [RAW_HOST, repo, ref, path] if part) + "/"


def install_record(plugin_root):
    """What install.sh noted in the folder it keeps, when `plugin_root` is in one, else {}."""
    record = read_json(Path(plugin_root).resolve().parent.parent / INSTALL_RECORD)
    return record if isinstance(record, dict) else {}


def install_lines(options, before=""):
    """What the person types to install or update with these options, `before` in front of what runs: one line, on Windows three."""
    if board_platform.windows():
        return [*INSTALL_STEPS[:2], before + INSTALL_STEPS[2] + " " + options]
    return [before + INSTALL_LINE + " -s -- " + options]


def how_to_install():
    """The same in a sentence that has no room for three lines."""
    return "in Git Bash, as " + ON_WINDOWS + " says." if board_platform.windows() else INSTALL_LINE


def update_lines(folder, project, agent_name):
    """What updates the folder install.sh keeps, and moves this project's board to the new version. It names the
    board's agent, so that an update connects no other one."""
    place = "" if folder == Path.home() / ".river-board" / "app" else " --app " + shlex.quote(str(folder))
    return install_lines("--agent " + agent_name + place, "cd " + shlex.quote(str(project)) + " && ")


@functools.lru_cache(maxsize=None)
def clone_of(plugin_root):
    """(the git clone's folder, the address of river-board's folder in its GitHub repository as published_base gives it) for
    a plugin folder that is part of a clone of its marketplace, or None. A folder install.sh made where git is missing has
    its repository in its record. Read once per process: a clone does not move."""
    def git(*arguments):
        done = subprocess.run(["git", "-C", str(plugin_root), *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=GIT_SECONDS)
        return done.stdout.strip() if done.returncode == 0 else ""
    source = install_record(plugin_root).get("source")
    try:
        if isinstance(source, str):
            clone, origin = str(Path(plugin_root).resolve().parent.parent), agent.GITHUB_URL.fullmatch(source)
            return (clone, "/".join([RAW_HOST, origin.group(1), "HEAD", ""])) if origin else None  # the repository is the plugin itself
        clone, origin = git("rev-parse", "--show-toplevel"), agent.GITHUB_URL.fullmatch(git("config", "--get", "remote.origin.url"))
    except (OSError, subprocess.SubprocessError):
        return None
    if not clone or not origin or not (Path(clone) / ".claude-plugin" / "marketplace.json").is_file():
        return None
    path = Path(plugin_root).resolve().relative_to(Path(clone).resolve()).as_posix()
    return clone, "/".join(part for part in [RAW_HOST, origin.group(1), "HEAD", path if path != "." else ""] if part) + "/"


def fetch(url, most):
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
            return response.read(most).decode("utf-8")
    except urllib.error.HTTPError as error:
        error.close()  # it holds the answer's connection
        raise


def now():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def older_than(text, age):
    try:
        return now() - datetime.fromisoformat(str(text).replace("Z", "+00:00")) > age
    except ValueError:
        return True


def kept_entry(base):
    """What published.json keeps for this address: {checkedAt, version, changelog}, with retryAt after a failure."""
    kept = read_json(folder() / CACHE_FILE)
    entry = kept.get(base) if isinstance(kept, dict) else None
    return entry if isinstance(entry, dict) else None


def keep(base, entry):
    """Writes this address's entry into published.json, keeping the others. Each writer has a temporary file of its
    own, so two servers that check at once never move a half-written file into place."""
    kept = read_json(folder() / CACHE_FILE)
    kept = {address: other for address, other in kept.items() if isinstance(other, dict)} if isinstance(kept, dict) else {}
    kept[base] = entry
    temporary = None
    try:
        folder().mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=folder(), prefix=CACHE_FILE + ".", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(kept, file)
        board_platform.replace(temporary, folder() / CACHE_FILE)
    except OSError:
        if temporary:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def refresh(base):
    """Asks GitHub for the published plugin.json and CHANGELOG.md and keeps the answer. Any failure (no answer, an
    answer that is not HTTP, an HTTP error, a plugin.json without a version) keeps the last answer for this address
    and sets when to try again: in a day after a 4xx, else in an hour."""
    try:
        try:
            manifest = json.loads(fetch(base + ".claude-plugin/plugin.json", MANIFEST_MAX))
            version = manifest.get("version") if isinstance(manifest, dict) else None
            if not isinstance(version, str) or not VERSION.fullmatch(version):
                raise ValueError("no version")
            try:
                changelog = fetch(base + "CHANGELOG.md", CHANGELOG_MAX)
            except Exception:
                changelog = None
            entry = {"checkedAt": stamp(now()), "version": version, "changelog": changelog}
        except Exception as failure:
            refused = isinstance(failure, urllib.error.HTTPError) and 400 <= failure.code < 500
            entry = dict(kept_entry(base) or {"version": None, "changelog": None},
                         retryAt=stamp(now() + (RETRY_AFTER_REFUSAL if refused else RETRY_AFTER)))
        keep(base, entry)
    finally:
        refreshing.release()


def published(marketplace, wait=False):
    """What was kept for this marketplace, {version, changelog}, or None when the check is off, the marketplace is not
    on GitHub, or nothing was kept yet. When the kept answer is a day old, and any retry time has passed, a new check
    starts on a thread of its own, so the ping that asked does not wait for GitHub; its answer shows at the next ping.
    `wait` waits for it, for the tests."""
    return published_at(published_base(marketplace), wait) if checks_on() and marketplace else None


def published_at(base, wait=False):
    """published() for an address, None for no address or with the check off."""
    if base is None or not checks_on():
        return None
    kept = kept_entry(base)
    stale = kept is None or older_than(kept.get("checkedAt"), CHECK_EVERY)
    due = kept is None or not kept.get("retryAt") or older_than(kept["retryAt"], timedelta(0))
    if stale and due and refreshing.acquire(blocking=False):
        thread = threading.Thread(target=refresh, args=(base,), daemon=True)
        thread.start()
        if wait:
            thread.join()
            return published_at(base)
    return {"version": kept.get("version"), "changelog": kept.get("changelog")} if kept else None


# The changelog: "## <version> (<date>)", or "## <first> to <last> (<date>)" for a run of patch versions that fixed
# one thing, or "## Unreleased", each followed by "- " lines. Anything else is left out.
HEADING = re.compile(r"## (?:(Unreleased)|(\d+(?:\.\d+)*)(?: to (\d+(?:\.\d+)*))? \((\d{4}-\d{2}-\d{2})\))\s*")


def changelog_entries(text):
    """The released versions of a changelog, in the file's order (newest first): {title, version, date, lines}, with
    `version` the last version of a run. Unreleased lines are left out: no version carries them yet."""
    entries, current = [], None
    for line in (text or "").splitlines():
        heading = HEADING.fullmatch(line)
        if heading:
            current = None if heading.group(1) else {"title": heading.group(2) + (" to " + heading.group(3) if heading.group(3) else ""),
                                                     "version": heading.group(3) or heading.group(2), "date": heading.group(4), "lines": []}
            if current:
                entries.append(current)
        elif line.startswith("## "):
            current = None
        elif current is not None and line.startswith("- "):
            current["lines"].append(line[2:].strip())
        elif current is not None and current["lines"] and line.startswith("  ") and line.strip():
            current["lines"][-1] += " " + line.strip()
    return entries
