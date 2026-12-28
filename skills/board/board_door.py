"""Who gets the board's page.

The page holds what reads and writes the whole board, and every user of this computer can reach its address. So the address alone gives
door.html, which holds nothing of the board. Its script shows the page's key and gets the page for it (POST /api/page).

The page's key follows from the board's token (page_key). So it stays the same when the server starts again or is updated, and a new token
ends it: `board.py start --new-key`. The page works with this key and never has the token itself. The browser keeps the key in localStorage,
which belongs to the address with its port. A cookie would go to the server of any other port of this computer too, so it is none.

How a browser gets the page's key:
- `board.py start` opens the board with another key, which works once and for KEY_SECONDS. It is no argument of the command that opens the
  browser, since every user of the computer can read those. The browser gets a file that only the person can read, which sends the key to
  /open, so that it stands in no address and in no history. The file is taken away once the key was used.
- The start page and `board.py start --link` give an address with such a key behind the #. A browser sends that part to no server, and door.html
  takes it out of the address at once. The history of a browser may keep it, when it is worth nothing any more.
- A page from before 0.60.0 works with the board's token, and loads again by itself when it hears of the new version. Nothing on that page
  takes a key. So the answers to its event stream and to its pings, every 30 seconds, set a cookie with a key that works once and for
  KEY_SECONDS (Door.cookie). It goes to /api/page alone, and not from another site.
- Safari copies cookies alone into an app of its own (File, Add to Dock). So the address that such an app starts at has the page's key.

What this does not do: who takes the port while the board's server is down gets what the browser sends there.
"""

import contextlib
import hashlib
import hmac
import os
import secrets
import threading
import time

KEY_SECONDS = 120
OPENERS = "board-open-*.html"   # the files that bring a browser and its key to the board
OF_THE_TOKEN = ("/api/key", "/api/new-key")   # what the page's key does not open


def page_key(token):
    return hmac.new(token.encode("utf-8"), b"river-board page key", hashlib.sha256).hexdigest()


def manifest_mark(token):
    """What the manifest asks for, since it says the board's title. A browser may keep its address, so it is not the page's key."""
    return hmac.new(token.encode("utf-8"), b"river-board manifest", hashlib.sha256).hexdigest()


def same(given, wanted):
    return isinstance(given, str) and hmac.compare_digest(given.encode("utf-8", "replace"), wanted.encode("utf-8"))


def is_safari(headers):
    agent = headers.get("User-Agent") or ""
    return "Safari/" in agent and "Version/" in agent and "Chrome" not in agent


def cookie_name(port):
    return "river-board-" + str(port)   # a browser keeps one jar for all ports of an address


def is_older_page(headers):
    """Whether a request that brought the board's token comes from a page: only a browser says one of these."""
    return "Sec-Fetch-Site" in headers or "Referer" in headers


class Door:
    """The lock is held over every look at the token, so that a request with an old one gets nothing of the new one (BoardHTTPServer.new_token)."""

    def __init__(self, server):
        self.server = server
        self.folder = None                 # for the files that bring a browser and its key to the board
        self.keys, self.lock = {}, threading.RLock()   # the keys that work once: key -> (time.monotonic() until which it works, its file or None)
        self.was_shut = False              # a browser got no page since the last key was made

    def address(self):
        return "http://127.0.0.1:" + str(self.server.server_port) + "/"

    def opens(self, given, path=""):
        """Whether a request with this token or key is answered."""
        with self.lock:
            return same(given, self.server.token) or path not in OF_THE_TOKEN and same(given, page_key(self.server.token))

    def new_key(self, given, with_file=False):
        """{key, file}: a key that works once, for who gives the board's token, else None. `file` brings a browser to the board with the key."""
        with self.lock:
            if not same(given, self.server.token):
                return None
            key, file = secrets.token_urlsafe(24), None
            if with_file:
                file = self.folder / OPENERS.replace("*", secrets.token_hex(8))
                write_opener(file, self.address() + "open", key)
            self.keys[key] = time.monotonic() + KEY_SECONDS, file
        late = threading.Timer(KEY_SECONDS, self.takes, [key])
        late.daemon = True
        late.start()
        return {"key": key, "file": str(file) if file else None}

    def cookie(self, given):
        """The header with a key for a page from before 0.60.0, or None."""
        way = self.new_key(given)
        return way and cookie_name(self.server.server_port) + "=" + way["key"] + "; Path=/api/page; Max-Age=" + str(KEY_SECONDS) + "; HttpOnly; SameSite=Strict"

    def cookie_key(self, headers):
        """The key that such a cookie brings, or ""."""
        pairs = [part.strip().partition("=") for part in (headers.get("Cookie") or "").split(";")]
        return next((value for name, _, value in pairs if name == cookie_name(self.server.server_port)), "")

    def takes(self, key):
        """Whether this key is good, which it is once."""
        with self.lock:
            until, file = self.keys.pop(key, (0, None)) if isinstance(key, str) else (0, None)
        if file:
            file.unlink(missing_ok=True)
        return until > time.monotonic()

    def lets_in(self, keys):
        """The page's key for a browser that shows a good one, else "". A key that works once is used up by that."""
        with self.lock:
            mine = page_key(self.server.token)
            good = any([self.takes(key) or same(key, mine) for key in keys if key])
            self.was_shut = self.was_shut or not good
        return mine if good else ""

    def forget_keys(self):
        for key in list(self.keys):
            self.takes(key)

    def clear_files(self):
        """At the server's start: the files that a server left when it ended. The folder can hold those of other boards, so only old ones go."""
        for file in self.folder.glob(OPENERS):
            with contextlib.suppress(OSError):
                if time.time() - file.stat().st_mtime > KEY_SECONDS:
                    file.unlink()


def write_opener(file, address, key):
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as opener:
        opener.write('<!doctype html><meta charset="utf-8"><title>River Board</title><form method="post" action="' + address + '"><input type="hidden" name="key" value="' + key + '">'
                     '<noscript><button>Open the board</button></noscript></form><script>document.forms[0].submit()</script>\n')


def welcome(key, once):
    """What /open gives for a good key: the browser keeps the page's key and goes to the board. One that keeps nothing goes there with `once`,
    another key that works once."""
    return ('<!doctype html><meta charset="utf-8"><title>River Board</title><script>let way = "/"; try { localStorage.setItem("river-board-key", "' + key + '"); } '
            'catch (e) { way = "/#key=' + once + '"; } location.replace(way);</script>\n')
