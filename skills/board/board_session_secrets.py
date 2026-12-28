"""What the Chat tab's position Session leaves out as a secret, beside the rules for shared cards (board_share.secrets_in).

These rules hold in Session alone. A shared card with a secret is held back whole, so its rules must not stop at a line such as "pass: 141, fail: 36".
In Session one line gives way to a word, so in doubt it is left out. No list of forms is complete.
"""

import re

import board_alone
import mirror

LEFT_OUT = mirror.LEFT_OUT
COMMAND_LEFT_OUT = "left out, may hold a secret"

NAMED = r"(?:password|passphrase|passcode|passwd|passwort|pwd|pw)"
GIVEN = re.compile(r"(?i)(?<![A-Za-z0-9])" + NAMED + r"[\"'`*]{0,3}\s?(?:[:=]|\s+is\b:?)[\s\"'`*]{0,6}([^\s\"'`]{1,200})")
PASS = re.compile(r"(?i)(?<![A-Za-z0-9])pass[\"'`*]{0,3}\s?(?:[:=]|\s+is\b:?)[\s\"'`*]{0,6}([^\s\"'`]{1,200})")   # it is also a word for a test that passed
LOGIN = re.compile(r"(?i)(?<![A-Za-z0-9])(?:login|user(?:name)?|account|credentials?)[\"'`*]{0,3}\s?[:=]\s{0,3}[^\s/]{1,200}(?:\s{1,3}[/|]\s{1,3}([^\s]{1,200})|/([^\s/]{1,200}))")
NETRC = re.compile(r"(?i)(?<![A-Za-z0-9])(?:login|user)\s+\S{1,200}\s+password\s+\S{1,200}")
CELL = re.compile(r"(?i)\b(?:" + NAMED + r"|pass|secret|token|api[ _-]?key|recovery code)\b")
STATUS = re.compile(r"(?i)^(?:ok|yes|no|none|null|nil|true|false|empty|unset|set|missing|wrong|right|required|optional|changed|unchanged|expired|valid|invalid|here|str(?:ing)?|text|bool(?:ean)?|x+|\*+|\.+|-+|<.*>|\$\{?\w+\}?)$")
COUNT = re.compile(r"^[\d.,/%:+-]+[a-z]{0,3}$")      # 141, 12/14, 98%, 3s
KEY_LINE = re.compile(r"[A-Za-z0-9+/]{44,}={0,2}")
KEY_END = re.compile(r"[A-Za-z0-9+/]{2,}={1,2}|[A-Za-z0-9+/]{16,}")
AROUND = " \t\"'`>,|+\\n"


def bare(value):
    return value.strip("\"'`*,;()[]").rstrip(".!?:")


def is_a_value(value):
    """Whether what stands behind the word password is one, and no state of it. A plain word in small letters counts too."""
    value = bare(value)
    return len(value) >= 3 and not STATUS.match(value)


def looks_made(value):
    """Whether a value reads as a password and not as a word or a count: letters with a digit, a sign or a capital among them."""
    value = bare(value)
    return len(value) >= 3 and not STATUS.match(value) and not COUNT.match(value) and bool(re.search(r"[A-Za-z]", value)) and bool(re.search(r"[^a-z]", value))


def is_key_line(text):
    return bool(KEY_LINE.fullmatch(text)) and all(re.search(kind, text) for kind in ("[a-z]", "[A-Z]", "[0-9]"))


def given_in(line):
    """Whether one line gives a password, a passphrase or a login."""
    for match in GIVEN.finditer(line):
        said_is = re.search(r"(?i)\bis\b", match.group(0)[:-len(match.group(1))]) is not None
        if looks_made(match.group(1)) if said_is else is_a_value(match.group(1)):  # "the password is stored there" is prose
            return True
    if any(looks_made(match.group(1)) for match in PASS.finditer(line)):
        return True
    return any(is_a_value(match.group(1)) if match.group(1) else looks_made(match.group(2)) for match in LOGIN.finditer(line)) or bool(NETRC.search(line))


def cells_of(line):
    line = line.strip()
    return [cell.strip() for cell in line.strip("|").split("|")] if line.startswith("|") and line.count("|") > 1 else []


def table_lines(lines):
    """The numbers of the table rows with a password: beside its name in the row, or under its name in the first row."""
    found, columns = set(), None
    for number, line in enumerate(lines):
        cells = cells_of(line)
        if not cells:
            columns = None
            continue
        if columns is None:
            columns = [place for place, cell in enumerate(cells) if CELL.search(cell)]
        elif any(place < len(cells) and looks_made(cells[place]) for place in columns):
            found.add(number)
        if any(CELL.search(cell) and looks_made(after) for cell, after in zip(cells, cells[1:]) if not CELL.search(after)):
            found.add(number)
    return found


def key_lines(lines):
    """The numbers of the lines of a key's body, which can stand there without its first line."""
    found = set()
    for number, line in enumerate(lines):
        text = line.strip(AROUND)
        if is_key_line(text) or (number - 1 in found and KEY_END.fullmatch(text)):
            found.add(number)
    return found


def without_secrets(text, tokens):
    """The text with a word in place of each line that looks like a secret. Half a character, which JSON can hold, becomes a question mark."""
    text = text.encode("utf-8", "replace").decode("utf-8")
    lines = text.split("\n")
    hidden = {number for number, line in enumerate(lines) if given_in(line)} | table_lines(lines) | key_lines(lines)
    if NETRC.search(text):  # such an entry can also run over some lines
        for match in NETRC.finditer(text):
            first = text.count("\n", 0, match.start())
            hidden |= set(range(first, first + match.group(0).count("\n") + 1))
    for number in range(1, len(lines)):  # a name with a colon, and the value under it
        if number not in hidden and re.search(r"(?i)(?<![A-Za-z0-9])(?:pass|" + NAMED + r")[\"'`*]{0,3}\s?[:=]\s*$", lines[number - 1][-60:]) and looks_made((lines[number].split() or [""])[0]) and re.search(r"\d", lines[number]):
            hidden.add(number)
    kept = text if not hidden else "\n".join(LEFT_OUT if number in hidden else line for number, line in enumerate(lines))
    # The whole text is looked at, since a secret can stand in what was left out here and go on below it.
    if "a private key" in mirror.without_secret_lines(text, tokens)[1]:
        return LEFT_OUT
    return mirror.without_secret_lines(kept, tokens)[0]


def holds_back(command):
    """Whether a command is not shown: the rule for the commands on a card's line, which hides in doubt."""
    return board_alone.may_hold_a_secret(command)
