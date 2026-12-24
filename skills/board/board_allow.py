"""The board's own Allow, for an agent that works without asking but has no way of its own to do so (the adapter's
DRIVE_ALONE_BOARD_ALLOWS: Antigravity and Codex, whose switches are meta/settings antigravityWithoutAsking and codexWithoutAsking).

Such an agent stays in the mode that asks. In a turn that runs without asking (board_driver.Driver.share) the board answers
each of its permission requests with the option that allows it once, at once. So every request passes through here. What was
allowed stands on the turn's line on the card (board_alone.ran): a command as it is, anything else as what it did to which file. The
window of board_watch.py shows it as the board's answer.

The person is asked as without the switch (allow gives False):
- when the switch was turned off since the turn began;
- when a card of the turn has a teammate's text by now (board_alone.py), also one that came during the turn;
- for the rest of the turn once the person said no in it: the agent could try the same thing in another way. When such a turn is cut off,
  set aside or put back, this holds for its cards until a turn on them came to its end (`careful` in drive.json);
- when it is about the same as a question that is still open, or as one the person said no to, or took their answer to back, until
  they allow it (`refused` in drive.json);
- when the request offers not exactly one option of the kind allow_once, or holds anything not known here.
A question of the agent (elicitation/create) never comes here."""

import hashlib
import ipaddress
import json
import os
import re

import board_aside
import board_close
import board_driver

REQUEST_KEYS = {"sessionId", "toolCall", "options"}   # and what the adapter's DRIVE_REQUEST_KEYS adds
CALL_KEYS = {"sessionUpdate", "toolCallId", "name", "args", "title", "kind", "status", "content", "locations", "rawInput", "rawOutput"}
CALL_KINDS = ("execute", "edit", "delete", "move", "read", "search", "fetch")   # not "other" or "switch_mode": it could be anything
OPTION_KINDS = ("allow_once", "allow_always", "reject_once", "reject_always")
REFUSED_KEPT = 1000   # how many things the person said no to are kept, the newest
DONE_TO_A_FILE = {"edit": "changed", "delete": "deleted", "move": "moved", "read": "read", "search": "searched", "fetch": "fetched"}


def why_it_asks(session, turn):
    """(the teammate's text because of which a permission is asked for, or "", whether the turn runs without asking now)."""
    texts = session.driver.teammates_texts()
    since = texts.get(turn.card, "")
    if not session.adapter.DRIVE_ALONE_BOARD_ALLOWS:
        return since, session.alone  # set at the agent's start, so it holds for the whole turn
    if not since and any(card_id in texts for card_id in board_close.cards_of(turn)):
        since = "another card of this turn has a text from a teammate"
    settings = session.driver.settings()
    return since, session.alone and not since and settings.get(session.adapter.DRIVE_ALONE_SETTING) is True


def allow(session, turn, request, params, call):
    """Allows the permission request, `params` about the tool call `call`, once. False when the person has to be asked."""
    if not session.adapter.DRIVE_ALONE_BOARD_ALLOWS:
        return False
    option_id = option_to_allow(turn, params, call, getattr(session.adapter, "DRIVE_REQUEST_KEYS", set()))
    if option_id is None:
        return False

    with session.store.lock:
        _, alone = why_it_asks(session, turn)
        if not alone or board_close.is_closed(session, turn) or session.store.get("streams", turn.card) is None:
            return False
        if is_careful(session, turn) or is_the_persons(session, turn, call):
            return False
        call_id = call["toolCallId"]
        turn.tools.setdefault(call_id, {}).update(call, ran=True)
        turn.asked.discard(call_id)
        turn.allowed.add(call_id)
        turn.given = [given for given in turn.given if not given["call"] or not keys_of(session, given["call"]) & keys_of(session, call)]  # an answer that is used now
        session.tool_started(turn, call)  # before the Allow goes out, so that a restarted server knows that it may have run
    session.client.answer(request, {"outcome": {"outcome": "selected", "optionId": option_id}}, by_board=True)
    return True


def option_to_allow(turn, params, call, more=frozenset()):
    """The id of the option that allows this request once, or None for a request that holds anything the board does not know."""
    given, options = params.get("toolCall"), params.get("options")
    if set(params) - REQUEST_KEYS - more or params.get("sessionId") != turn.sid:
        return None
    if not isinstance(given, dict) or set(given) - CALL_KEYS or not isinstance(given.get("toolCallId"), str):
        return None
    if not says_what(call):
        return None
    if not isinstance(options, list) or not all(isinstance(option, dict) and option.get("kind") in OPTION_KINDS for option in options):
        return None
    once = [option.get("optionId") for option in options if option["kind"] == "allow_once"]
    return once[0] if len(once) == 1 and isinstance(once[0], str) else None


def says_what(call):
    """Whether the tool call is of a known kind and says what it would run or touch."""
    if call.get("kind") == "execute":
        return bool(board_driver.command_of(call))
    return call.get("kind") in CALL_KINDS and bool(call.get("rawInput") or call.get("locations"))


def paths_of(call):
    return [str(place["path"]) for place in call.get("locations") or [] if isinstance(place, dict) and place.get("path")]


def changed_a_file(call):
    """Whether the tool call changed files that it names. Not one that failed, nor what an agent only read."""
    return call.get("kind") in ("edit", "delete", "move") and call.get("status") == "completed" and bool(paths_of(call))


def in_folder(path, folder):
    """The path without the folder, whose name the agent may have with a link in it and the board without, or the other way round."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    for one, base in ((path, folder), (real, os.path.realpath(folder))):
        inside = base.rstrip(os.sep) + os.sep
        if one.startswith(inside):
            return one[len(inside):]
    return path


def done(call, folder):
    """What a tool call that runs no command did, for the turn's line: "changed notes/a.txt". A file in `folder` without that part."""
    if host_of(call):
        return "reached " + host_of(call)
    paths = [in_folder(path, str(folder)) for path in paths_of(call)]
    return DONE_TO_A_FILE.get(call.get("kind"), "did") + " " + (", ".join(paths) or str(call.get("title") or "something it did not name"))


# What the person said no to. It holds until they say otherwise, also over a turn that was cut and a restart, so it is in drive.json.

ITS_OWN_WORDS = ("toolSummary", "WaitMsBeforeAsync")   # what the agent writes beside a request, in other words each time


HOST = re.compile(r"[\w-]+(?:\.[\w-]+)*")
ADDRESS = re.compile(r"[0-9a-fA-F:]*:[0-9a-fA-F:.]*")   # an IPv6 one, in brackets or not


def hashed(about):
    return hashlib.sha256(json.dumps(about, sort_keys=True).encode("utf-8")).hexdigest()


def subject(call):
    """What a request is about, as one key: the command, or what it does to which files. Not the agent's own words beside it, which differ
    each time it asks for the same thing. A hash, since a command can hold a password."""
    command, paths = board_driver.command_of(call), sorted(str(place.get("path")) for place in call.get("locations") or [] if isinstance(place, dict))
    given = call.get("rawInput")
    if isinstance(given, dict):
        given = {key: value for key, value in given.items() if key not in ITS_OWN_WORDS}
    return hashed([command.split()] if command else [call.get("kind"), paths or given or call.get("title")])


def host_of(call):
    """The host of a request for the network, or ""."""
    given = call.get("rawInput")
    return plain_host(str(given.get("host") or "")) if call.get("kind") == "fetch" and isinstance(given, dict) else ""


def plain_host(name):
    """One way to write a host: this machine and an address have several."""
    name = name.strip().strip("[]").rstrip(".").lower()
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return name
    return "localhost" if address.is_loopback else str(address)


def hosts_in(command):
    """Every word of the command that could name a host. Most name none, and then no no was ever kept for them."""
    return {plain_host(word) for word in HOST.findall(command) + ADDRESS.findall(command)}


def folder_of(session, call):
    """Where a command would run."""
    given = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
    return os.path.realpath(os.path.join(session.driver.conversation(session.name)[1], str(given.get("cwd") or given.get("Cwd") or "")))


def keys_of(session, call):
    """What a no to this request is kept as, and what a yes takes back: "<what>:<how>". A command with its folder, a host alone, and each file
    by itself, with what is done to it."""
    folder = folder_of(session, call)
    if host_of(call):
        return {hashed(["host", host_of(call)])}
    if board_driver.command_of(call):
        return {subject(call) + ":" + hashed(folder)}
    paths = [str(place["path"]) for place in call.get("locations") or [] if isinstance(place, dict) and place.get("path")]
    return {hashed(["file", os.path.realpath(os.path.join(folder, path)).casefold()]) + ":" + str(call.get("kind")) for path in paths} or {subject(call)}


def touches(session, call):
    """The "<what>" of all this request comes near, which a no to any of them holds for: the same command in any folder, any change to the
    same file, a command that names the host, the network for a command. And the key a no had until 0.50.0."""
    given = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
    command = board_driver.command_of(call) or str(given.get("for the command") or "")
    found = {key.split(":")[0] for key in keys_of(session, call)} | {subject(call)}
    if command:
        found |= {hashed([command.split()])} | {hashed(["host", host]) for host in hosts_in(command)}
    return found


def is_careful(session, turn):
    """Whether the person said no in this turn, or in one it goes on with."""
    return bool(board_close.cards_of(turn) & set(session.driver.kept["careful"].get(session.name) or []))


def be_careful(session, turn):
    """The rest of this turn asks, and what goes on with it when it is cut. The caller holds the store's lock and saves drive.json."""
    careful = session.driver.kept["careful"]
    if session.adapter.DRIVE_ALONE_BOARD_ALLOWS:
        careful[session.name] = sorted(board_close.cards_of(turn) | set(careful.get(session.name) or []))


def is_the_persons(session, turn, call):
    """Whether the request is about something the person was asked and did not allow: the question is open, they said no, or they took
    their Allow back with a note."""
    about = touches(session, call)
    asked = [kept["call"] for kept in board_aside.of(session).values() if kept["request"]["method"] == board_aside.PERMISSION]
    asked += [ask.call for ask in turn.asks.values() if ask.request["method"] == board_aside.PERMISSION]
    taken_back = [given["call"] for given in turn.given if given["call"] and board_aside.noted_after(session, turn.card, given["at"])]
    kept = set(session.driver.kept["refused"].get(session.name) or []).union(*[keys_of(session, other) for other in asked + taken_back])
    return any(key.split(":")[0] in about for key in kept)


def note_no(session, call, turn=None):
    """Keeps that the person did not allow this tool call: they said no, took their Allow back, or the question is gone. With `turn`, that
    they did so in that turn."""
    if not session.adapter.DRIVE_ALONE_BOARD_ALLOWS:
        return
    driver, about = session.driver, keys_of(session, call)
    with session.store.lock:
        refused = [one for one in driver.kept["refused"].get(session.name) or [] if one not in about]
        driver.kept["refused"][session.name] = (refused + sorted(about))[-REFUSED_KEPT:]
        if turn:
            be_careful(session, turn)
        driver.save()


def note_yes(session, call):
    """The person allowed this tool call, so an earlier no to the same thing is over."""
    driver, about = session.driver, keys_of(session, call) | {subject(call)}
    with session.store.lock:
        refused = driver.kept["refused"].get(session.name) or []
        if about & set(refused):
            driver.kept["refused"][session.name] = [one for one in refused if one not in about]
            driver.save()


def turn_is_over(session, turn, whole):
    """Before the turn is forgotten: an Allow they took back that it did not come to counts as a no. A turn that came to its end (`whole`)
    ends the care for its cards, but for one with a question that is still set aside."""
    for given in turn.given:
        if given["call"] and board_aside.noted_after(session, turn.card, given["at"]):
            note_no(session, given["call"])
    driver = session.driver
    with session.store.lock:
        careful = driver.kept["careful"].get(session.name) or []
        waiting = {kept["card"] for kept in board_aside.of(session).values()}
        left = [card_id for card_id in careful if card_id not in board_close.cards_of(turn) or card_id in waiting]
        if whole and left != careful:
            driver.kept["careful"][session.name] = left
            driver.save()
