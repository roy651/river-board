"""Open and Show in Finder: a file that a card names, opened from the board's page.

What may be opened: a regular file whose real path (links followed) lies in the real path of the board's project folder, or in the folder of
a session of this board. Nothing under .git, nothing of the board's own folder but its attachments, no file of another user, and no file
whose name says that it may hold a secret (`judge`). A path outside these folders is refused by its text alone: nothing outside is touched.
Every request looks the path up again, and the file is opened one folder at a time without following a link, so a link that
appears after the look leads nowhere.

Only a press on the page asks for a file (POST with the page's Origin, checked by board_server). The answer is an address, /file/<ticket>,
for that one file and for TICKET_SECONDS, kept in this server's memory only. It is the only thing the address holds. Behind it are:
- the page around the file (file.html): its name, path and last change, Copy path and Show in Finder. It has the board's address, so of the file it
  shows a picture at most, and its own policy lets it load and ask for nothing but this ticket's addresses;
- /content, the file's text (file_text.html) in a sandbox without the board's address: plain text without any script, Markdown through the page's
  own renderer, taken from board.html, the only script that runs there;
- /raw, the bytes of a picture or a PDF, whose first bytes say that it is one.

The page also asks which of a card's paths are there (`look`). That reads names and sizes, never a file's contents.
"""

import errno
import fnmatch
import html
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import board_platform
import board_watch
from board_cards import Refused

PREFIX = "/file/"
TICKET_SECONDS = 3600
TICKETS_KEPT = 200
TEXT_MAX = 2 * 1024 * 1024
PICTURE_MAX = 25 * 1024 * 1024   # of a PDF too
LOOK_MAX = 1000                  # paths of one request
PATH_MAX = 4096
SNIFFED = 8192                   # bytes that tell a text from other data
SHOW_SECONDS = 3

# By its name a file is one of these, and by its first bytes it is that kind or is not shown (`Files.content`). Any other: Show in Finder.
MARKDOWN = {"md", "markdown"}
TEXTS = set("py html jsonl json txt sh toml yaml yml log js mjs ts tsx jsx css scss csv tsv sql ini cfg conf xml ipynb patch diff svg".split())
PICTURES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
FIRST_BYTES = {"image/png": rb"\x89PNG\r\n\x1a\n", "image/jpeg": rb"\xff\xd8\xff", "image/gif": rb"GIF8[79]a", "image/webp": rb"RIFF....WEBP", "application/pdf": rb"%PDF-"}

BOARD_FOLDER = Path(".claude/board").parts
# Names of files and folders that hold keys and sign-ins.
SECRET_NAMES = (".env*", "*.env", "*.pem", "*.key", "id_*", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk", ".netrc", "_netrc", ".npmrc", ".pypirc", ".pgpass",
                ".htpasswd", ".git-credentials", "auth.json", ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".river-board")
# The words before which board_share.SECRET_RULES looks for a value, at the end of a part of the name: api_key.txt, but not key_findings.md or monkey.md.
SECRET_WORD = re.compile(r"(?:^|[^a-z0-9])(?:key|token|secret|password|passwd|pwd|credential)s?$")

OUTSIDE = "It is outside the project's folder, so River Board does not open it."
SECRET = "Its name says that it may hold a secret, so River Board does not open it."
CHANGED = "The file changed while it was opened. Open it again from the board."
OLD_ADDRESS = "This address is not used any more. Open the file again from its card on the board."

COPIED_CODE = ("function copyButton(text)", "// The person's reply to an item")  # where board.html's renderer of texts starts and ends


class Gone(Refused):
    """No file is there."""

    def __init__(self):
        super().__init__(404, "The file is not there any more.")


class Found:
    """A file that may be opened: its real path, the folder it lies in with the way from there, what the system says of it, and its kind."""

    def __init__(self, root, real, info):
        self.root, self.real, self.info = root, real, info
        self.parts = real.relative_to(root).parts
        self.type = real.suffix[1:].lower()
        self.kind = self.kind_of(info.st_size)

    def kind_of(self, size):
        if self.type in MARKDOWN:
            return "markdown"
        if self.type in TEXTS:
            return "text"
        if size <= PICTURE_MAX and self.type in PICTURES:
            return "picture"
        return "pdf" if size <= PICTURE_MAX and self.type == "pdf" else "other"


def judge(parts):
    """Why a file with these folder and file names below its root is not opened, or "". In any letter case, since the disk may not tell them apart."""
    names = [part.casefold() for part in parts]
    if ".git" in names:
        return "It is git's own, so River Board does not open it."
    for at in range(len(names)):
        if tuple(names[at:at + 2]) == BOARD_FOLDER and names[at + 2:at + 3] != ["attachments"]:
            return "It is the board's own, so River Board does not open it."
    return SECRET if any(is_secret(part) for part in parts) else ""


def is_secret(name):
    apart = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name)  # apiKey reads as api-Key
    return any(fnmatch.fnmatchcase(name.casefold(), pattern) for pattern in SECRET_NAMES) or any(SECRET_WORD.search(piece.casefold()) for piece in apart.split("."))


def below(path, folder):
    """The parts of `path` under `folder`, both absolute and without "..", or None when it is not under it. It only compares the texts."""
    path, folder = Path(path).parts, Path(folder).parts
    same = [os.path.normcase(part) for part in path[:len(folder)]] == [os.path.normcase(part) for part in folder]
    return path[len(folder):] if same and len(path) > len(folder) else None


def is_too_wide(folder):
    """A session that works in the home folder, or above it, opens nothing by that."""
    home = Path.home().resolve()
    return folder == home or folder in home.parents or folder == Path(folder.anchor)


class Files:
    def __init__(self, store, project):
        self.store, self.written, self.project = store, str(project), true_folder(Path(project))
        self.tickets, self.lock = {}, threading.Lock()   # ticket -> (the file's real path, when it was given)

    # Which file a path names, and whether it may be opened.

    def roots(self):
        """[(the folder as it was written, its real path)]: the project's, then those of the sessions in the board's record."""
        with self.store.lock:
            entries = [entry for entry in self.store.records.values() if isinstance(entry, dict)]
            written = [entry.get("folder") for entry in entries] + [held.get("folder") for entry in entries for held in (entry.get("names") or {}).values() if isinstance(held, dict)]
        roots = [(self.written, self.project)]
        for folder in dict.fromkeys(folder for folder in written if isinstance(folder, str) and os.path.isabs(folder)):
            try:
                real = true_folder(Path(folder))
            except (OSError, RuntimeError, ValueError):
                continue
            if real == self.project or (not is_too_wide(real) and not judge(real.parts)):
                roots.append((os.path.normpath(folder), real))
        return roots

    def find(self, written, roots=None, folders=None):
        """The file that this path names, as Found, or Refused with the reason, or Gone. An absolute path, one from the home folder ("~/"), or one from the project's.
        `folders`: see real_path."""
        if not isinstance(written, str) or not written or len(written) > PATH_MAX or not written.isprintable():
            raise Refused(400, "Its name has characters that River Board does not open.")
        roots = roots or self.roots()
        full = os.path.normpath(os.path.join(str(self.project), str(Path.home()) + written[1:] if written.startswith("~/") else written))
        inside = [(real, parts) for folder, real in roots for parts in (below(full, folder) or below(full, real),) if parts]
        if not inside or (os.name == "nt" and any(":" in part for part in inside[0][1])):  # a colon there names a stream of a file, not a file
            raise Refused(403, OUTSIDE)
        folder, parts = inside[0]
        self.refuse_by_name(parts)
        try:
            real = real_path(folder, parts, set() if folders is None else folders)
            root = next((real_root for _, real_root in roots if below(real, real_root)), None)
            if root is None:
                raise Refused(403, OUTSIDE)
            self.refuse_by_name(below(real, root))
            info = os.stat(real, follow_symlinks=False)
        except (FileNotFoundError, NotADirectoryError):
            raise Gone()
        except (OSError, RuntimeError, ValueError):  # RuntimeError: links in a ring, before Python 3.13
            raise Refused(403, "It cannot be read.")
        self.refuse_by_kind(info)
        return Found(root, real, info)

    @staticmethod
    def refuse_by_name(parts):
        why = judge(parts)
        if why:
            raise Refused(403, why)

    @staticmethod
    def refuse_by_kind(info):
        if not stat.S_ISREG(info.st_mode):
            raise Refused(403, "It is not a file.")
        if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
            raise Refused(403, "It belongs to another user of this computer, so River Board does not open it.")

    def open(self, found):
        """The file as a descriptor for reading. What was opened is judged again, by the path the system has for it."""
        try:
            handle = walk_open(found.root, found.parts) if os.open in os.supports_dir_fd else os.open(found.real, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        except FileNotFoundError:
            raise Gone()
        except PermissionError:
            raise Refused(403, "It cannot be read.")
        except OSError:
            raise Refused(409, CHANGED)
        try:
            info = os.fstat(handle)
            self.refuse_by_kind(info)
            real = real_path_of(handle, found.real)
            parts = below(real, found.root)
            if not parts or not os.path.samestat(info, os.stat(real)):
                raise Refused(409, CHANGED)
            self.refuse_by_name(parts)
        except OSError:
            os.close(handle)
            raise Refused(409, CHANGED)
        except BaseException:
            os.close(handle)
            raise
        return handle

    def read(self, found, most):
        """(at most `most` bytes of the file, whether there are more). A file that grows meanwhile is read no further."""
        pieces, left = [], most + 1
        with open(self.open(found), "rb") as file:
            while left:
                piece = file.read(min(left, 1 << 20))
                if not piece:
                    break
                pieces.append(piece)
                left -= len(piece)
        data = b"".join(pieces)
        return data[:most], len(data) > most

    # What the page asks for.

    def act(self, action, body):
        if action == "look":
            return self.look(body.get("paths"))
        if action == "open":
            found = self.find(body.get("path"))
            if found.kind == "other":
                raise Refused(409, "River Board does not show this kind of file, or one this large.")
            return {"address": PREFIX + self.ticket_for(found)}
        if action == "show":
            return show(self.find(body.get("path")))
        raise Refused(404, "no such address")

    def look(self, paths):
        """{files: {path: {path: the real one, kind} or {why}}, show: the words of the button}. A path with no file is left out."""
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise Refused(400, "paths must be a list of texts")
        files, roots, folders = {}, self.roots(), set()
        for path in paths[:LOOK_MAX]:
            try:
                found = self.find(path, roots, folders)
                files[path] = {"path": str(found.real), "kind": found.kind}
            except Gone:
                continue
            except Refused as refusal:
                files[path] = {"why": str(refusal)}
        return {"files": files, "show": show_words()}

    def ticket_for(self, found):
        ticket = secrets.token_urlsafe(32)
        with self.lock:
            self.tickets[ticket] = (str(found.real), time.monotonic())
            for old in list(self.tickets)[:-TICKETS_KEPT]:
                del self.tickets[old]
        return ticket

    def of_ticket(self, ticket):
        """The file of an address, looked up again: the same real path, which may still be opened."""
        with self.lock:
            path, at = self.tickets.get(ticket, (None, 0))
        if path is None or time.monotonic() - at > TICKET_SECONDS:
            raise Refused(404, OLD_ADDRESS)
        found = self.find(path)
        if str(found.real) != path:
            raise Refused(409, CHANGED)
        return found

    def post(self, address):
        """Show in Finder on a file's page: POST /file/<ticket>/show."""
        ticket, _, action = address[len(PREFIX):].partition("/")
        if action != "show":
            raise Refused(404, "no such address")
        return show(self.of_ticket(ticket))

    def get(self, address, look, origin):
        """(headers, body) of an address under /file/. `look`: the person's colours and size, "theme.palette.size". `origin`: this server's own address."""
        ticket, _, part = address[len(PREFIX):].partition("/")
        found = self.of_ticket(ticket)
        here = origin + PREFIX + ticket
        if part == "":
            return self.page(found, here)
        if part == "content" and found.kind in ("text", "markdown"):
            return self.content(found, look, origin)
        if part == "raw" and found.kind in ("picture", "pdf"):
            return self.raw(found, origin)
        raise Refused(404, "no such address")

    def page(self, found, here):
        """The page around the file."""
        nonce = secrets.token_urlsafe(16)
        facts = {"path": str(found.real), "kind": found.kind if self.is_its_kind(found) else "other", "changed": int(found.info.st_mtime * 1000), "show": show_words()}
        text = fill("file.html", NAME=html.escape(found.real.name), PATH=html.escape(str(found.real)), NONCE=nonce, FACTS=in_script(facts))
        policy = ["default-src 'none'", "script-src 'nonce-" + nonce + "'", "style-src 'nonce-" + nonce + "'", "img-src " + here + "/raw", "frame-src " + here + "/content " + here + "/raw",
                  "connect-src " + here + "/show", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'"]
        return headers_of("text/html; charset=utf-8", policy), text

    def is_its_kind(self, found):
        """Whether the file's first bytes are those of its kind."""
        if found.kind == "other":
            return False
        start = self.read(found, SNIFFED)[0]
        if found.kind in ("text", "markdown"):
            return start.startswith(UTF_16) or b"\0" not in start
        return re.match(FIRST_BYTES[type_of(found)], start, re.DOTALL) is not None

    def content(self, found, look, origin):
        """The file's text as a page in a sandbox: without any script, or for Markdown with the page's own renderer."""
        data, is_cut = self.read(found, TEXT_MAX)
        text, nonce, (theme, palette, zoom) = text_of(data), secrets.token_urlsafe(16), look_of(look)
        cut = '<p class="cut">The file is longer: only its first ' + str(TEXT_MAX // (1024 * 1024)) + " MB are shown.</p>" if is_cut else ""
        sandbox, scripts, body, script = "sandbox", [], "<pre>" + html.escape(text) + "</pre>", ""
        if found.kind == "markdown":
            sandbox, scripts = "sandbox " + MARKDOWN_MAY, ["script-src 'nonce-" + nonce + "'"]
            body = '<div id="text"></div>'
            script = '<script nonce="' + nonce + '">\n' + renderer() + '\ndocument.getElementById("text").append(structured(' + in_script(text) + "));\n</script>"
        page = fill("file_text.html", NONCE=nonce, THEME=theme, PALETTE=palette, ZOOM=zoom, CUT=cut, BODY=body, SCRIPT=script)
        policy = [sandbox, "default-src 'none'", "style-src 'nonce-" + nonce + "'"] + scripts + ["base-uri 'none'", "form-action 'none'", "frame-ancestors " + origin]
        return headers_of("text/html; charset=utf-8", policy), page

    def raw(self, found, origin):
        """The bytes of a picture or a PDF. A browser shows no PDF in a sandbox, so a PDF has none: its own viewer has no access to the board's page."""
        data, is_larger = self.read(found, PICTURE_MAX)
        kind = type_of(found)
        if is_larger or not re.match(FIRST_BYTES[kind], data, re.DOTALL):
            raise Refused(409, CHANGED)
        headers = headers_of(kind, ([] if found.kind == "pdf" else ["sandbox"]) + ["default-src 'none'", "frame-ancestors " + origin])
        return dict(headers, **{"Content-Disposition": "inline; filename*=UTF-8''" + quote(found.real.name, safe="")}), data  # the name when it is saved


# The pages.

UTF_16 = (b"\xff\xfe", b"\xfe\xff")
MARKDOWN_MAY = "allow-scripts allow-popups allow-popups-to-escape-sandbox"  # a link in the text opens a tab of its own
PALETTES = ("slate", "paper", "ocean", "contrast")


def type_of(found):
    return "application/pdf" if found.kind == "pdf" else PICTURES[found.type]


def text_of(data):
    if data.startswith(UTF_16):
        return data.decode("utf-16", "replace")
    return data.decode("utf-8-sig", "replace")


def look_of(look):
    """(theme, palette, zoom) from "dark.paper.125", each only when it is one that the settings menu has."""
    theme, palette, size = (str(look).split(".") + ["", "", ""])[:3]
    zoom = int(size) if re.fullmatch(r"1[0-4]\d|150", size) else 100
    return theme if theme in ("light", "dark") else "system", palette if palette in PALETTES else PALETTES[0], str(zoom / 100)


def fill(name, **values):
    """A page of this folder with the board's colours and these values, each put in once: what a value holds is never read as a mark."""
    folder = Path(__file__).resolve().parent
    board = (folder / "board.html").read_text(encoding="utf-8")
    start, end = board_watch.PALETTES
    values["COLOURS"] = board[board.index(start):board.index(end)]
    return re.sub(r"__([A-Z]+)__", lambda mark: values[mark.group(1)], (folder / name).read_text(encoding="utf-8")).encode("utf-8", "replace")


def renderer():
    """The code with which board.html draws a text with its structure (`structured`). It makes elements and text only, never markup."""
    board = Path(__file__).resolve().with_name("board.html").read_text(encoding="utf-8")
    start, end = COPIED_CODE
    return RENDERER_NEEDS + board[board.index(start):board.index(end)] + RENDERER_CHANGES


# What the renderer takes from the rest of the board's page.
RENDERER_NEEDS = """const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; };
const zoneTimes = (text) => text;
"""
# A path in a file is no path of the project for sure, so it stays text, and a code box has no Copy: the sandbox has no clipboard.
RENDERER_CHANGES = """
pathChip = (path) => document.createTextNode(path);
copyButton = () => "";
"""


def in_script(value):
    """A value as JSON inside a script element, which no text in it can end."""
    return json.dumps(value).replace("<", "\\u003c")


def headers_of(kind, policy):
    return {"Content-Type": kind, "Content-Security-Policy": "; ".join(policy), "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def trouble(text):
    """The page in place of a file that is not shown."""
    return headers_of("text/html; charset=utf-8", ["sandbox", "default-src 'none'"]), ("<!doctype html><meta charset=\"utf-8\"><title>Not opened</title><p>" + html.escape(text) + "</p>").encode("utf-8")


# Opening a file one folder at a time.

def walk_open(root, parts):
    """Opens root/parts[0]/parts[1]/... for reading. No step follows a link, and a pipe or a device does not make it wait."""
    folder_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    folder = os.open(root, folder_flags)
    try:
        for part in parts[:-1]:
            below_it = os.open(part, folder_flags, dir_fd=folder)
            os.close(folder)
            folder = below_it
        return os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=folder)
    finally:
        os.close(folder)


def real_path(root, parts, folders):
    """The real path of root/parts[0]/..., of which `root` is real already. Without a link on the way that is the path itself, which a look at each
    part tells: resolving 200 paths from the top asked the disk 1,800 times. `folders` keeps the folders that one request has looked at."""
    path = root.joinpath(*parts)
    if os.name == "nt":  # a file has other names there, such as GIT~1
        return path.resolve(strict=True)
    at = root
    for part in parts:
        at = at / part
        if at in folders:
            continue
        mode = os.lstat(at).st_mode
        if stat.S_ISLNK(mode):
            return path.resolve(strict=True)
        if stat.S_ISDIR(mode):
            folders.add(at)
    return path


def true_folder(folder):
    """The real path of a folder, in the letter case that the disk has."""
    real = folder.resolve(strict=True)
    if not real.is_dir():
        raise NotADirectoryError(errno.ENOTDIR, "not a folder", str(folder))
    if sys.platform != "darwin":
        return real
    handle = os.open(real, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return real_path_of(handle, real)
    finally:
        os.close(handle)


def real_path_of(handle, path):
    """The path of what is open, as the system knows it: with its letter case, and where it is by now."""
    if sys.platform == "darwin":
        import fcntl
        return Path(os.fsdecode(fcntl.fcntl(handle, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0")[0]))
    if sys.platform.startswith("linux"):
        return Path(os.readlink("/proc/self/fd/" + str(handle)))
    return path.resolve(strict=True)


# Show in Finder. The path is one argument, and no shell reads it.

def show_words():
    return "Show in Finder" if sys.platform == "darwin" else "Show in Explorer" if board_platform.windows() else "Show its folder"


def show_command(path):
    """The program that shows this file in its folder, and never opens the file, or None when the computer has none."""
    if str(path).startswith("-") or not path.is_absolute():
        return None
    if board_platform.windows():
        explorer = Path(os.environ.get("SystemRoot") or "C:\\Windows") / "explorer.exe"
        return '"' + str(explorer) + '" /select,"' + str(path) + '"'  # explorer reads its own line: a comma ends an unquoted path. No name on Windows has a quote
    program = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
    if not program:
        return None
    return [program, "-R", str(path)] if sys.platform == "darwin" else [program, str(path.parent)]


def show(found):
    command = show_command(found.real)
    if command is None:
        raise Refused(409, "This computer has no program that shows a file in its folder.")
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        failed = process.wait(SHOW_SECONDS) != 0 and not board_platform.windows()  # explorer answers 1 also when all went well
    except subprocess.TimeoutExpired:
        threading.Thread(target=process.wait, daemon=True).start()  # some keep running as long as the window is open
        failed = False
    except OSError:
        failed = True
    if failed:
        raise Refused(500, "The folder could not be shown.")
    return {"shown": True}
