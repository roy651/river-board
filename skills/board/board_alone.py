"""Bob works without asking (meta/settings bobWithoutAsking, board_driver.py), and Antigravity (antigravityWithoutAsking,
board_allow.py): which cards hold a teammate's text, so that a turn on them asks all the same, and what the card says ran without
a question.

It is a guard among teammates who trust each other, against a command in a note that runs with no one looking. It is not a
wall: what the agent remembers from an earlier turn, what it copied to another card and what it reads by itself are not
looked at. There the rule in the skill's "Team" holds."""

import re

import board_share

COMMAND_MAX = 200    # characters of a command on the card
COMMANDS_MAX = 100   # commands listed of one turn


def fields_of(value):
    return value if isinstance(value, dict) else {}


def name_of(member):
    return str(fields_of(member).get("name") or "a teammate")


def reached(thing):
    """Whether an agent can have read this text of a teammate's: the person passed it on (`passedOn`, board_passed.py), or it is from before
    0.55.0, when each agent saw it."""
    return "passedOn" not in thing or bool(thing["passedOn"])


def teammates_texts(streams, items, talk):
    """{card id: why the agent asks on it, after "since"} of the cards with a teammate's note, reply or line in the chat that reached an agent, and the cards under
    such a card. What the person has not passed on is not there for an agent, and holds up nothing. The arguments are documents with their id beside their fields."""
    cards, writers = {card["id"]: card for card in streams}, {}
    for card in streams:
        if card.get("team") is not None and reached(fields_of(card["team"])):
            writers[card["id"]] = name_of(fields_of(card.get("team")).get("from"))
        came = fields_of(card.get("fromTeam"))  # moved from the team's backlog (board_backlog.py)
        if came.get("titleBy") or came.get("passedOn") and came.get("theirs") and came.get("text"):
            writers[card["id"]] = str(came.get("titleBy") or name_of(came.get("by")))
        disc = fields_of(card.get("fromDisc"))  # made from a discussion, or its agent may read one (board_links.py)
        theirs = [one.get("by") for one in (disc.get("said") or []) + (disc.get("links") or []) if not one.get("mine")]
        if disc.get("titleBy") or theirs or fields_of(card.get("teamCard")).get("reads") is True:
            writers[card["id"]] = str(disc.get("titleBy") or (theirs or ["the team"])[0])
    for item in items:
        if item.get("askedBy") == "team" and item.get("by") and any(reached(reply) for reply in item.get("replies") or [item]):
            writers[item.get("stream")] = name_of(item["by"])
        # What the person handed over with words of their own, such as the text of a backlog card (board_backlog.py).
        handed = [one for one in item.get("passed") or [] if isinstance(one, dict) and not one.get("mine")]
        if handed:
            writers.setdefault(item.get("stream"), str(handed[0].get("by") or "a teammate"))
        elif item.get("titleBy"):  # of a board before 0.59.2
            writers.setdefault(item.get("stream"), str(item["titleBy"]))
    for line in talk:
        if line.get("who") == "team" and reached(line):
            writers[line.get("stream")] = name_of(line.get("by"))

    found = {}
    for card_id in cards:
        above, seen = card_id, set()
        while above in cards and above not in writers and above not in seen:
            seen.add(above)
            above = cards[above].get("parent")
        if above in cards and above in writers:
            found[card_id] = ("this card" if above == card_id else "the card above it") + " has a text from " + writers[above]
    return found


# What ran without a question.

# What looks like a secret or a sign-in anywhere in a command. No list of forms is complete, so such a command is not shown at
# all but for its first words. Every search is linear: it runs in the board's server, and a command can be very long.
SECRET = re.compile(r"pass|pwd|pw\b|_pw|token|secret|key|credential|cookie|bearer|auth|log-?in|signature|\bsig\b|webhook|\bhooks?\.|netrc|unlock|<<|sudo\s+-\w*S", re.IGNORECASE)
# A value given to a program: -e NAME=x, --set name=x, any header (-H), any -p but that of mkdir, and the query of an address.
GIVEN = re.compile(r"\s(?:-e|--env|--set\S{0,40})[\s=]+\S{0,200}=|\s-H|\s-p|\?\S{0,200}=")
MAKES_FOLDERS = re.compile(r"\bmkdir\s+-p\b")
JUST_PWD = re.compile(r"(?:^|[;&|(]\s*)pwd\s*(?=$|[;&|)])")   # the command that prints the folder
CLIENT = re.compile(r"\b(?:mongo\w*|maria\w*|mysql\w*|psql|pg_\w+|sqlcmd|redis-cli|ldap\w+|curl|wget|https?|xh|twine|un?zip|zip|7z\w*|openssl|gpg|sshpass|htpasswd|s?ftp|smbclient|docker|podman|oc|ibmcloud|rclone)\b")
CLIENTS_FLAG = re.compile(r"\s(?:-[pPuUwWabkK]|--\S*user)")
NOT_SHOWN = "(not shown, it may hold a secret)"
SCANNED_MAX = 1000   # characters the token shapes of board_share are looked for in


def may_hold_a_secret(command):
    plain = MAKES_FOLDERS.sub("mkdir", JUST_PWD.sub("", command))
    return bool(SECRET.search(plain) or GIVEN.search(plain) or CLIENT.search(plain) and CLIENTS_FLAG.search(plain)
                or any("/" in word[:word.rfind("@") + 1] for word in plain.split()) or board_share.secrets_in(plain[:SCANNED_MAX]))


def shown(command):
    """The command in one line, cut, or its first two words when it may hold a secret: the program, and a second word only when
    it reads as a subcommand, since in `echo x` or `TOKEN=x` the words are the secret. Before a pipe the program alone. What was done to a
    file, {"did": words}, stays as it is but for its length: a file's name is no secret, unless it has the shape of a token."""
    if isinstance(command, dict):
        words = " ".join(command["did"].split())
        return {"did": words.split(" ")[0] + " " + NOT_SHOWN if board_share.secrets_in(words) else words if len(words) <= COMMAND_MAX else words[:COMMAND_MAX - 1] + "…"}
    if not may_hold_a_secret(command):
        text = " ".join(command.split())
        return text if len(text) <= COMMAND_MAX else text[:COMMAND_MAX - 1] + "…"
    words = command.split(None, 2)[:2]
    first = words[0] if words and re.fullmatch(r"[\w./-]{1,80}", words[0]) else ""
    second = words[1] if first and len(words) > 1 and "|" not in command and first.rsplit("/", 1)[-1] not in ("echo", "printf", "yes") and re.fullmatch(r"[a-z][a-z-]{0,30}", words[1]) else ""
    return " ".join(part for part in (first, second, NOT_SHOWN) if part)


def ran(commands):
    """The field `ran` of a turn's line on the card, {n, commands}, or {} when nothing ran. With `others`, how many of them are no commands but
    something done to a file, when there are any."""
    if not commands:
        return {}
    others = sum(isinstance(command, dict) for command in commands)
    listed = [one["did"] if isinstance(one, dict) else one for one in map(shown, commands[:COMMANDS_MAX])]
    return {"ran": dict({"n": len(commands), "commands": listed}, **({"others": others} if others else {}))}
