"""The button Sign in, of an agent that is signed out: it opens a terminal window with the sign-in command running, and waits.

Such a program opens the browser by itself and can ask for a code that only its own window takes, so it needs a window, which no
program of the board has. The board writes a small file into its own folder (window_file) and has the system open it in a terminal
(board_platform.open_terminal). What runs there is the adapter's SIGN_IN_COMMAND alone, by its full path. A press names an agent of
agent.AGENTS and nothing else, and no code and no password goes through the board.

What became of a press is one word for each agent, for the page (view):
- "waiting": the window is open. The board asks the agent every ASK_SECONDS (signed_in), for WAIT_SECONDS at most, and goes on once it says yes.
- "opened":  the window is open, and the agent cannot say when the person is signed in (Bob), or said so before: the person goes on.
- "in":      the agent says that the person is signed in. No window opened: they can ask for one all the same.
- "stopped": nobody signed in for WAIT_SECONDS.
- "none":    there is no terminal the board could open.

Signed out, Antigravity opens a login page by itself when it is started without a window (its OPENS_LOGIN_PAGE). So the board asks it before each start
whether someone is signed in (signed_out). Someone who uses it with a key and no sign-in hears "not signed in" too: a turn that ran all the
same, after Try again, shows that, and is kept for this machine in NOT_NEEDED (learn, needed).

The board's server (board_driver.py) and the start page's (board_start.py) each have their own SignIns."""

import json
import os
import secrets
import shlex
import threading
import time

import agent
import board_platform
import board_updates
from board_cards import Refused

ASK_SECONDS = 3
WAIT_SECONDS = 600
WINDOW_PAUSE = 10   # seconds between two windows for one agent
WATCHED = ""        # a wait after the server started anew: the page is not told of it
WAITING, OPENED, SIGNED_IN, STOPPED, NONE = "waiting", "opened", "in", "stopped", "none"
FILES = "sign-in-*"
NOT_NEEDED = "sign-in-not-needed.json"   # [agent name]


def files():
    """The files of the windows and NOT_NEEDED, for the uninstaller."""
    return list(board_updates.folder().glob(FILES))


def works_without():
    """The names of the agents that work on this machine although they say that nobody is signed in."""
    kept = board_updates.read_json(board_updates.folder() / NOT_NEEDED)
    return {name for name in kept if name in agent.AGENTS} if isinstance(kept, list) else set()


def keep_works_without(names):
    """Where the file cannot be written, the turn or the ask it is about goes on all the same: then the board asks as before."""
    path = board_updates.folder() / NOT_NEEDED
    new = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(sorted(names)), encoding="utf-8")
        board_platform.replace(new, path)
    except OSError:
        new.unlink(missing_ok=True)


def signed_out(adapter):
    """Whether the board must not start the agent now, since it would open a login page. One that does not say (None) is started."""
    return getattr(adapter, "OPENS_LOGIN_PAGE", False) and adapter.NAME not in works_without() and adapter.signed_in() is False


def learn(adapter):
    """A turn that was started without the question ran to its end: when the agent still says that nobody is signed in, it needs nobody here."""
    if getattr(adapter, "OPENS_LOGIN_PAGE", False) and adapter.signed_in() is False:
        keep_works_without(works_without() | {adapter.NAME})


def needed(adapter):
    """The agent's own error said that it is signed out: the board asks it again from now on."""
    if adapter.NAME in works_without():
        keep_works_without(works_without() - {adapter.NAME})


def environment_of(adapter):
    """The environment of the window: this program's, without what belongs to a session or to a board."""
    hidden = ("RIVER_BOARD_", *getattr(adapter, "DRIVE_HIDES", ()))
    return {name: value for name, value in os.environ.items() if not name.startswith(hidden)}


def lines_of(adapter):
    """What the window says before the command and after it."""
    return "This window is for signing in to " + adapter.SHORT_NAME + ". River Board opened it.", "You can close this window."


def shell_text(adapter, command):
    """The file for macOS and Linux. A terminal there can start with an environment of its own, so the file names the adapter's folders and
    where its program lies, beside which the program it needs itself can lie, such as node."""
    first, last = map(shlex.quote, lines_of(adapter))
    lines = ["#!/bin/sh", 'cd "$HOME"', 'PATH="$PATH":' + shlex.quote(os.path.dirname(command[0])), "export PATH"]
    for name in adapter.SHELL_NAMES:
        if os.environ.get(name):
            lines += [name + "=" + shlex.quote(os.environ[name]), "export " + name]
    lines += ["echo " + first, "echo", shlex.join(command), "echo", "echo " + last]
    if not board_platform.keeps_the_window():
        lines.append("read -r line")
    return "\n".join(lines) + "\n"


def batch_text(adapter, command):
    """The same for Windows, where the window gets the environment from the board."""
    first, last = lines_of(adapter)
    words = " ".join('"' + word.replace("%", "%%%%") + '"' for word in command)   # `call` reads the line a second time
    return "\r\n".join(["@echo off", "chcp 65001 >nul", 'cd /d "%USERPROFILE%"', "echo " + first, "echo.", "call " + words, "echo.", "echo " + last, "pause >nul", ""])


def window_file(adapter):
    """Writes the file that the window runs, which only the person can read and change, and gives its path. A new file takes the place
    of the one before, which a shell may still read."""
    command = [os.path.abspath(adapter.cli_executable()), *shlex.split(adapter.SIGN_IN_COMMAND)[1:]]
    text, ending = (batch_text(adapter, command), ".cmd") if board_platform.windows() else (shell_text(adapter, command), ".command")
    path = board_updates.folder() / ("sign-in-" + adapter.NAME + ending)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
            file.write(text)
        board_platform.replace(new, path)
    except OSError:
        new.unlink(missing_ok=True)
        raise
    return path


class SignIns:
    """The presses on Sign in of one server. `changed` is called when what the page shows changed, `signed_in` with the adapter once
    the person signed in after a press."""

    def __init__(self, changed=lambda: None, signed_in=lambda adapter: None):
        self.changed, self.signed_in = changed, signed_in
        self.pressing = threading.Lock()   # one press, or one end of a wait, at a time
        self.states = {}                   # agent name -> [the word, time.monotonic() when it was noted]
        self.opened = {}                   # agent name -> time.monotonic() of its last window

    def view(self):
        """{agent name: its word}, for the page. What is over is told for as long as a wait takes."""
        now = time.monotonic()
        return {name: word for name, (word, at) in list(self.states.items()) if word != WATCHED and (word == WAITING or now - at < WAIT_SECONDS)}

    def waits(self):
        return WAITING in self.view().values()

    def note(self, name, word):
        self.states[name] = noted = [word, time.monotonic()]
        self.changed()
        return noted

    def forget(self, name):
        """A new ask to sign in begins without what became of an earlier press. A wait goes on."""
        if self.states.get(name, [WAITING])[0] != WAITING:
            self.states.pop(name, None)
            self.changed()

    def press(self, name, again=False):
        """The person pressed Sign in, or with `again` asks for another window. Gives {"state": the word}."""
        adapter = agent.AGENTS.get(name) if isinstance(name, str) else None
        if adapter is None:
            raise Refused(400, "River Board does not know this agent.")
        if not adapter.cli_executable():
            raise Refused(409, adapter.SHORT_NAME + " is not on this machine.")
        with self.pressing:
            waits = self.states.get(name, [""])[0] == WAITING
            if waits and not again:
                return {"state": WAITING}
            if time.monotonic() - self.opened.get(name, float("-inf")) < WINDOW_PAUSE:
                raise Refused(429, "A window for " + adapter.SHORT_NAME + " opened a moment ago. Press again in a few seconds for another one.")
            before = adapter.signed_in()
            if before and waits:
                return {"state": WAITING}  # its end is noticed in a moment
            if before and not again:
                return {"state": self.note(name, SIGNED_IN)[0]}
            if not self.open_window(adapter):
                return {"state": WAITING if waits else self.note(name, NONE)[0]}  # the window before can still be there
            if before is not False and not waits:
                return {"state": self.note(name, OPENED)[0]}
            self.begin(adapter, self.note(name, WAITING))
            return {"state": WAITING}

    def open_window(self, adapter):
        try:
            there = board_platform.open_terminal(window_file(adapter), environment_of(adapter))
        except OSError:  # the board may not write its file, for one: the page shows the command
            there = False
        if there:
            self.opened[adapter.NAME] = time.monotonic()
        return there

    def begin(self, adapter, noted):
        threading.Thread(target=self.wait, args=(adapter, noted), daemon=True).start()

    def watch(self, adapter):
        """The server started anew while an ask to sign in was open: its window can still be there. The page shows the ask as it was."""
        with self.pressing:
            if adapter.NAME not in self.states:
                noted = self.states[adapter.NAME] = [WATCHED, time.monotonic()]
                self.begin(adapter, noted)

    def wait(self, adapter, mine):
        """Asks until the agent says yes or the time is over. A later press has a wait of its own, which ends this one."""
        said = False
        while not said and time.monotonic() - mine[1] < WAIT_SECONDS:
            time.sleep(ASK_SECONDS)
            if self.states.get(adapter.NAME) is not mine:
                return
            said = adapter.signed_in() is True
        with self.pressing:
            if self.states.get(adapter.NAME) is not mine:
                return
            if not said and mine[0] == WAITING:
                self.note(adapter.NAME, STOPPED)
                return
            self.states.pop(adapter.NAME)
        if not said:
            return
        self.signed_in(adapter)
        self.changed()
