"""The published river-board version, for the page's update dot, and the changelog, for its What's new.

Once a day the board's server reads river-board's plugin.json and CHANGELOG.md as the marketplace it was installed
from publishes them on GitHub: the marketplace's source as Claude Code keeps it in
~/.claude/plugins/known_marketplaces.json (a `github` repo, or a `git` or `url` source on github.com), at the source's
ref or else the default branch, under the path river-board's entry gives in the marketplace's own marketplace.json.
That is the only address asked, with a plain GET that sends nothing about the board or the person, and a short
timeout. A marketplace in a local folder publishes nothing, so there is no check. The answer is kept in
published.json in the river-board folder (~/.claude/river-board, or $RIVER_BOARD_HOME), one entry per address, so
boards installed from different marketplaces keep their own. A failure keeps what was kept and says nothing. It is
tried again after an hour, or after a day when GitHub answered 4xx (a wrong path or a private repository).

The plugin option `check_updates` turns the check off. Claude Code gives the option to the plugin's hooks, not to the
board's server, so the SessionStart hook records an off choice as the file check_updates_off in the same folder.
"""

import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

OPTION_VARIABLE = "CLAUDE_PLUGIN_OPTION_CHECK_UPDATES"
OFF_FILE = "check_updates_off"
CACHE_FILE = "published.json"
RAW_HOST = "https://raw.githubusercontent.com"
TIMEOUT_SECONDS = 5
CHECK_EVERY = timedelta(days=1)
RETRY_AFTER = timedelta(hours=1)        # after a network failure
RETRY_AFTER_REFUSAL = timedelta(days=1)  # after an HTTP 4xx answer
MANIFEST_MAX = 64 * 1024
CHANGELOG_MAX = 256 * 1024
VERSION = re.compile(r"\d+(\.\d+)*")
# A GitHub repository as a git URL: https:// or http://, ssh:// or git:// (with a user or not), or git@github.com:.
GITHUB_URL = re.compile(r"(?:(?:https?|ssh|git)://(?:[^@/]+@)?github\.com(?::\d+)?/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?")

refreshing = threading.Lock()  # one check at a time


def folder():
    base = os.environ.get("RIVER_BOARD_HOME")
    return Path(base) if base else Path.home() / ".claude" / "river-board"


def option_off():
    """The option as Claude Code gives it to the hook. Left out counts as on, the option's default."""
    return os.environ.get(OPTION_VARIABLE, "").strip().lower() in ("false", "0", "no")


def record_choice():
    """The SessionStart hook's part: writes check_updates_off when the option is off, removes it when the option is
    on. With no option given (an older Claude Code, say) the choice stays as it was, as it does with a folder that
    cannot be written."""
    path = folder() / OFF_FILE
    given = os.environ.get(OPTION_VARIABLE, "").strip().lower()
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
    known = read_json(Path.home() / ".claude" / "plugins" / "known_marketplaces.json")
    entry = known.get(marketplace) if isinstance(known, dict) else None
    source = entry.get("source") if isinstance(entry, dict) else None
    if not isinstance(source, dict):
        return None
    if source.get("source") == "github" and isinstance(source.get("repo"), str):
        repo = source["repo"]
    elif source.get("source") in ("git", "url") and isinstance(source.get("url"), str) and GITHUB_URL.fullmatch(source["url"].strip()):
        repo = GITHUB_URL.fullmatch(source["url"].strip()).group(1)
    else:
        return None
    listing = read_json(Path(str(entry.get("installLocation"))) / ".claude-plugin" / "marketplace.json")
    plugins = listing.get("plugins") if isinstance(listing, dict) else None
    ours = next((p for p in plugins if isinstance(p, dict) and p.get("name") == "river-board"), None) if isinstance(plugins, list) else None
    metadata = listing.get("metadata") if isinstance(listing, dict) else None
    path = plugin_folder(ours.get("source") if ours else None, metadata.get("pluginRoot") if isinstance(metadata, dict) else None)
    if path is None:
        return None  # river-board from a source of its own, or not listed
    ref = source.get("ref") if isinstance(source.get("ref"), str) and source.get("ref") else "HEAD"
    return "/".join(part for part in [RAW_HOST, repo, ref, path] if part) + "/"


def plugin_folder(source, plugin_root):
    """The folder of a plugin entry's relative source in the marketplace's repository, without slashes at either end
    ("" for the root), as Claude Code resolves it: "./<path>", "." for the root, or a bare name (no "/") under
    metadata.pluginRoot, which has no effect on a "./" path. None for any other source."""
    if not isinstance(source, str):
        return None
    source = source.strip()
    if source == ".":
        path = ""
    elif source.startswith("./"):
        path = source[2:]
    elif source and "/" not in source and isinstance(plugin_root, str) and plugin_root.strip():
        root = plugin_root.strip()
        path = (root[2:] if root.startswith("./") else root).rstrip("/") + "/" + source
    else:
        return None
    if ".." in path.split("/"):
        return None
    return path.strip("/")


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
        os.replace(temporary, folder() / CACHE_FILE)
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
    if not checks_on() or not marketplace:
        return None
    base = published_base(marketplace)
    if base is None:
        return None
    kept = kept_entry(base)
    stale = kept is None or older_than(kept.get("checkedAt"), CHECK_EVERY)
    due = kept is None or not kept.get("retryAt") or older_than(kept["retryAt"], timedelta(0))
    if stale and due and refreshing.acquire(blocking=False):
        thread = threading.Thread(target=refresh, args=(base,), daemon=True)
        thread.start()
        if wait:
            thread.join()
            return published(marketplace)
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
