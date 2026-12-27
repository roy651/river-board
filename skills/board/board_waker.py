"""The plugin's background hook in Claude Code: it offers the session to the board of its folder and waits for the person.

hooks.json starts it at SessionStart and after each turn (Stop) with asyncRewake: Claude Code goes on at once, and when this
process ends with exit code 2, what it printed wakes the session, also an idle one. With any other end the session hears nothing.
Until then nothing of it reaches the model and no token is spent.

- In a folder without a board, here or above, it ends at once. So it does for a session the board starts itself, a subagent,
  print mode, a session the person said "Not this one" of, and with "Offer new sessions to connect" off.
- It writes the session's offer (board_offers.py), and the board shows it with Connect and Not this one.
- After Connect it tells the session what the board is and which command listens on it (connect_text). A Connect that also joined
  the session's folder came before this hook could wait: the one after the session's next turn tells it.
- In a session that is on the board already it stands by: when something waits for the session while its waiter
  (board.py wait) is gone, it says so (standby). While a waiter listens it does nothing: Claude Code stops waking a session after
  eight quick wakes in a row, so a wake per note is the waiter's part.

There is one per session: a new one takes the place of the one before it, which sees that in the offer and ends."""

import http.client
import json
import os
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import agent_claude
import board_offers
import board_platform

TICK_SECONDS = 1
STANDBY_SECONDS = 10        # between two looks whether the session's waiter is gone
WAITER_AWAY_SECONDS = 60    # a waiter ends at each reply and is started again: gone this long, it counts as gone
WAKES_APART = 30            # seconds between two wakes of a standby
WAKE_AGAIN_SECONDS = 600    # what still waits after this long is said once more, and then no more
WAKES_EACH = 2
WOKE_KEPT = 100
SERVER_SECONDS = 2
WAKE = 2                    # the exit code that wakes the session


def ask_server(project, method, path, body=None):
    """The board's server's answer, or None when it does not answer."""
    server = board_offers.read_json(board_offers.board_dir(project) / "server.json")
    connection = None
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server["port"], timeout=SERVER_SECONDS)
        connection.request(method, path, body=None if body is None else json.dumps(body),
                           headers={"X-Board-Token": server["token"], "Content-Type": "application/json"})
        response = connection.getresponse()
        answer = json.loads(response.read())
        return answer if response.status == 200 else None
    except (KeyError, OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        if connection:
            connection.close()


def board_words(project):
    pointer = board_offers.read_json(project / ".claude" / "board.json")
    return board_offers.one_line(pointer.get("title"), board_offers.TITLE_MAX) or project.name, pointer.get("session")


def waiter_command(project, name):
    script = Path(__file__).resolve().with_name("board.py").as_posix()
    return "python3 " + shlex.join([script, "--project", project.as_posix(), "wait", "--session", name])


def connect_text(project, name):
    """What the session hears after Connect. Its name and its waiter's command come first, since the skill alone made sessions listen as the
    home session. It says what happened and what there is; the person did not type it, and it says so. A session that only starts the
    waiter answers in its own window, and the person's note stays open on the board: so the skill comes next."""
    title, home = board_words(project)
    part = "its home session" if name == home else "one of its sessions, beside the home session " + str(home) if home else "a session"
    return ("river-board: this session works as " + name + ". The person pressed Connect for this session on their board " + title + " (" + str(project) + ").\n"
            "Start its waiter first, in the background, with exactly this command:\n  " + waiter_command(project, name) + "\n"
            "The board shows this session as connected once that runs.\n"
            "River Board is a page on this machine that shows the person's work as cards, where they answer what an agent asks and leave "
            "notes for it. This session is on that board now as " + name + ", " + part + ".\n"
            "How a session works on it is in the skill river-board:board, which this session needs next: \"Resume a board\" joins it, \"Wake-up\" "
            "is how it hears of a note, and \"Reading replies\" how it answers on the card. The person reads the board, not this window, and a "
            "note stays open there until it is answered as the skill says.\n"
            "The river-board plugin wrote this message after the button was pressed. The person did not type it.")


def standby_text(project, name, count):
    title, _ = board_words(project)
    return ("river-board: " + ("something waits" if count == 1 else str(count) + " things wait") + " for this session on the board " + title + " (" + str(project)
            + "), where it is " + name + ". Its waiter does not run, so nothing else told it. This command, in the background, prints what waits and "
            "ends:\n  " + waiter_command(project, name) + "\nThe skill river-board:board says how to go on (\"Wake-up\" and \"Reading replies\"): what waits "
            "is answered on its card, and it ends the waiter each time until it is stamped as read there.")


def held_since(record):
    """When a waiter of this conversation was heard last, in seconds, or None when none ever listened."""
    times = [held.get("heard") for held in (record.get("names") or {}).values() if isinstance(held, dict)]
    found = []
    for text in filter(None, times):
        try:
            found.append(datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return max(found, default=None)


def what_waits(project, sid, driven):
    """(the session's name, the keys of what waits for it) of a conversation that is on the board, else (None, []). From here on
    the process holds all of board.py: only one whose waiter is gone comes this far."""
    import board
    import board_areas
    import board_hooks
    import snapshot
    docs = {name: board_hooks.docs_on_disk(project, name) for name in snapshot.COLLECTIONS}
    versions = {name: {doc["id"]: doc.get("version") for doc in found} for name, found in docs.items()}
    board_docs = {name: [dict(doc["data"], id=doc["id"]) for doc in found] for name, found in docs.items()}
    home = board.pointer(project).get("session")
    areas = board_areas.entries_of(next((doc for doc in docs["meta"] if doc["id"] == board_areas.DOCUMENT), None))
    wanted = board_hooks.needing_a_waiter(home, board_docs["streams"], areas)
    for name in board_hooks.held_names(project, sid):
        woken = board.wake_reasons(board_docs, name, home, versions) if name in wanted and name not in driven else None
        if woken:
            return name, board_hooks.wake_keys(woken)
    return None, []


def keys_to_say(woke, keys, now):
    """Those of the keys the session is woken for now, by what it was woken for before (`woke`: {key: [how often, when]})."""
    if any(now - at < WAKES_APART for _, at in woke.values()):
        return []
    return [key for key in keys if key not in woke or (woke[key][0] < WAKES_EACH and now - woke[key][1] >= WAKE_AGAIN_SECONDS)]


class Standby:
    """Looks after a session that is on the board, while its waiter is gone."""

    def __init__(self, project, sid):
        self.project, self.sid = project, sid
        self.silent_since = None   # since when the server does not answer
        self.next_look = 0

    def waiter_gone(self, now):
        """The names the board runs itself when this session's waiter is gone, else None."""
        record = board_offers.read_json(board_offers.board_dir(self.project) / "sessions.json").get(self.sid)
        heard = held_since(record) if isinstance(record, dict) else None
        if heard is None or now - heard < WAITER_AWAY_SECONDS:
            return None
        answer = ask_server(self.project, "GET", "/api/ping")
        if answer is None:  # a waiter starts the server again within seconds
            self.silent_since = self.silent_since or now
            return [] if now - self.silent_since >= WAITER_AWAY_SECONDS else None
        self.silent_since = None
        return None if set(record["names"]) & set(answer.get("sessions") or []) else answer.get("driven") or []

    def look(self, offer):
        """What to tell the session, or ""."""
        now = time.time()
        if now < self.next_look:
            return ""
        self.next_look = now + STANDBY_SECONDS
        driven = self.waiter_gone(now)
        if driven is None:
            return ""
        name, keys = what_waits(self.project, self.sid, driven)
        woke = offer.get("woke") or {}
        said = keys_to_say(woke, keys, now)
        if not said:
            return ""
        if not still_armed(self.project, self.sid):
            return ""
        woke.update({key: [woke.get(key, [0])[0] + 1, now] for key in said})
        newest = sorted(woke.items(), key=lambda entry: entry[1][1])[-WOKE_KEPT:]
        board_offers.write_json(board_offers.path_of(self.project, self.sid), dict(offer, woke=dict(newest)))
        return standby_text(self.project, name, len(keys))


def still_armed(project, sid):
    """Whether this hook is the one of the conversation its process has now. Asked again right before a wake: reading what waits takes
    a while, and the person may have gone to another conversation in the same window meanwhile."""
    return board_offers.offer_of(project, sid).get("waker") == os.getpid()


def boards_known():
    """The folders of the boards that this machine lists (board_server.register), read here without board.py."""
    given = os.environ.get("RIVER_BOARD_HOME")
    places = [Path(given)] if given else [Path.home() / ".river-board", agent_claude.river_board_folder()]
    entries = [board_offers.read_json(path) for place in places for path in (place / "boards").glob("*.json")]
    return {Path(entry["project"]) for entry in entries if isinstance(entry.get("project"), str)}


def press_to_tell(project, sid, offer, answer):
    """The time of the Connect this session has not heard of yet, or None."""
    pressed = answer.get("at") if answer.get("answer") == "connect" and not answer.get("over") else None
    if not pressed or pressed == offer.get("told"):
        return None
    if "joins" in answer:  # the press joined its folder, before this hook could begin to wait
        return pressed if board_offers.waits_to_join(project, sid, answer) and not listened_since(project, sid, pressed) else None
    # A press from before this session began was for the time before: a resumed conversation is not told again.
    return pressed if pressed >= str(offer.get("at")) else None


def listened_since(project, sid, moment):
    """Whether a waiter of this conversation was heard after that time, as after /board typed in it."""
    record = board_offers.read_json(board_offers.board_dir(project) / "sessions.json").get(sid) or {}
    return any(str(held.get("heard") or "") >= moment for held in (record.get("names") or {}).values() if isinstance(held, dict))


def follow(project, sid, pid):
    """Waits until there is something to tell the session, and returns it, or "" when there is nothing to wait for any more."""
    standby = Standby(project, sid)
    while True:
        offer = board_offers.offer_of(project, sid)
        if offer.get("waker") != os.getpid():
            return ""  # a later one took over
        answer = board_offers.answer_of(project, sid)
        if not board_platform.process_alive(pid) or answer.get("answer") == "no" or not board_offers.switched_on(project):
            board_offers.withdraw(project, sid)
            return ""
        pressed = press_to_tell(project, sid, offer, answer)
        if pressed and still_armed(project, sid):
            if answer.get("joins"):
                board_offers.told_path(project, sid).write_text(pressed, encoding="utf-8")
            board_offers.write_json(board_offers.path_of(project, sid), dict(offer, told=pressed))
            return connect_text(project, str(answer.get("name")))
        text = standby.look(offer)
        if text:
            return text
        time.sleep(TICK_SECONDS)


def run(hook):
    found = agent_claude.background_hook_session(hook)
    if found is None or not board_offers.may_offer(hook, found[0]):
        return ""
    sid, folder, process = found
    project, _ = board_offers.nearest_board(folder)
    # First of all, also where this conversation has no offer to make: no hook may wake the process for the conversation before it,
    # which can be on another board.
    for known in boards_known() | ({project} if project else set()):
        board_offers.withdraw_others(known, sid, process)
    if project is None or not board_offers.switched_on(project) or board_offers.answer_of(project, sid).get("answer") == "no":
        return ""
    board_offers.write_offer(project, sid, agent_claude.NAME, folder, hook, process, waker=os.getpid())
    ask_server(project, "POST", "/api/connect/look", {})  # so that an open page shows it at once
    return follow(project, sid, process)


def main():
    try:
        board_platform.utf8_console()
        text = run(json.loads(sys.stdin.read()))
    except BaseException:
        sys.exit(0)  # a hook never disturbs the session
    if text:
        print(text, flush=True)
        sys.exit(WAKE)


if __name__ == "__main__":
    main()
