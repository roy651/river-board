"""The person marks a card done themselves, with "Mark this card done" in its Actions menu.

Whatever is open on the card closes with it, so `close` first says what that is, and writes nothing until the person has said
yes to those very things. The card keeps `doneBy` "you" and `doneAt` while it is done (board_server.Store.plan). By them board.py
status tells its session, since no session wakes for it, and a session cannot open the card again by itself (`check_writes`). A
turn the board runs on the card (board_driver.py) is ended. "Open again..." brings the card back, Resume a recurring one, and a
session may take it up when the person writes on it again.

Not every card has the button: a finished one has Read, a teammate's note "Done...", which asks what to tell them, and a card
that follows a teammate's Stop tracking or Got it, one that waits for the answers to a note Stop waiting or Got it."""

import board_doctor
import board_hooks
import board_items
import board_notes
import board_passed
import board_waits
from board_cards import Refused, is_on_ice, recurring

YOU = "you"
CLOSED = "Closed with the card."
PARKED = ("state", "waitingOn", "due", "atDue", "dueHandled", "parkedBy")  # what the end of a run writes to park its card
MADE_BY_THE_BOARD = ("moved", board_waits.UNBLOCKED)  # items that only tell a session something


def close(store, body):
    """{card, sure} -> {card, stay}, or {card, asks, sure, pause} with nothing written. `asks` are the lines the person has to say yes
    to, and `sure` names what they are about: the page sends it back with the yes, and when something changed since, it asks
    again. `stay`: the names of the open cards under it."""
    with store.lock:
        card = board_waits.card_named(store.docs["streams"], body.get("card"))
        problem = why_not(store, card)
        if problem:
            raise Refused(409, board_waits.name_of(card) + " " + problem)
        (lines, about), repeat = what_ends(store, card), recurring(card)
        if lines and body.get("sure") != about:
            return {"card": card["id"], "asks": lines, "sure": about, "pause": bool(repeat) and not repeat.get("paused")}

        data, at = card["data"], board_waits.now_text()
        said = "Marked done."
        if data.get("state") == "parked" and data.get("waitingOn"):
            said += " It was parked until " + str(data.get("due"))[:16].replace("T", " ") + " UTC, waiting on " + str(data["waitingOn"]) + "."
        fields = dict(board_waits.wait_ended(data), state="done", running=None, doneBy=YOU, doneAt=at, readAt=at, **board_waits.touched(at))
        if isinstance(data.get("blockedBy"), dict) and data["blockedBy"].get("member"):
            del fields["blockedBy"]  # board_team.release_blocked takes it off, and ends the hub's track with it
        if repeat:
            fields["repeat"] = {"paused": True, "running": False, "runStartedAt": None}
        # A card that leaves parking says so with a line of kind resume (board.py check).
        kind = "resume" if data.get("state") == "parked" and not repeat else "done"
        writes = [{"op": "update", "collection": "items", "doc_id": item["id"], "data": dict({"status": "closed", "seenAt": at}, **({} if item["data"].get("answer") else {"answer": CLOSED}))}
                  for item in unsettled(store, card) if not held_elsewhere(store, item)]
        writes += [write for item in unsettled(store, card) for write in moved_hold(store, item, at)]
        tell_driven(store, card)
        store.write(writes + [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields}, board_waits.line(card["id"], "you", kind, said, at)])
        return {"card": card["id"], "stay": children(store, card)}


def why_not(store, card):
    """Why this card has no such button, after its name, or "". The page offers it by the same rule."""
    data, role = card["data"], board_waits.role_of(card)
    if data.get("state") == "done":
        return "is done already"
    if data.get("archived"):
        return "is in your backlog" if is_on_ice(data) else "is archived"
    if role == "recipient" or data.get("state") == "incoming":
        return "is a teammate's note: its own Done asks what to tell them"
    if role == "sender" and board_notes.still_waits(data):
        return "follows a note you sent: it ends with Stop waiting or Got it"
    if role not in ("", "sender", "asked"):
        return "follows a teammate's card or note: it ends with Stop tracking or Got it"
    if any(board_items.is_read_ask(item["data"]) and item["data"].get("status") == "open" for item in unsettled(store, card)):
        return "waits for your Read, which closes it"
    return ""


def unsettled(store, card):
    return [item for item in store.docs["items"].values() if item["data"].get("stream") == card["id"] and not board_waits.is_settled(item)]


def what_ends(store, card):
    """(what the person should know before the card closes, a sentence each, and what the sentences are about: they count, so the
    ids of the asks, the replies and the turn stand beside them), or ([], ...)."""
    items, lines = unsettled(store, card), []
    holds = [item for item in items if held_elsewhere(store, item)]
    asks = [item for item in items if item["data"].get("status") == "open" and item["data"].get("askedBy") != "you" and item not in holds]
    if asks:
        lines.append("1 question is open on it, and it closes with it." if len(asks) == 1 else str(len(asks)) + " questions are open on it, and they close with it.")

    for hold in holds:
        others = sorted({board_waits.name_of(other) for other, _ in held_elsewhere(store, hold)})
        lines.append("\u201c" + str(hold["data"].get("title")) + "\u201d also holds back what you wrote on " + and_words(others) + ", so that question moves there.")
    late = [item for item in items if item["data"].get("status") == "answered" and item["data"].get("drive") and item not in holds]
    if late:
        name = agent_name(store, card)
        lines.append("Your answer to a question on it has not reached " + name + " yet, and never does when the card closes.")

    waits = board_items.waits_on(dict(card["data"], id=card["id"]), [item["data"] for item in store.docs["items"].values()])
    if waits:
        lines.append("It waits on " + waits + " for an answer. That answer then comes as a card of its own.")

    turn, name = turn_on(store, card["id"])
    replies = [] if turn else [item for item in items if is_unread(item["data"])]
    if replies:
        lines.append("1 reply of yours was not read yet, and it closes with it." if len(replies) == 1 else str(len(replies)) + " replies of yours were not read yet, and they close with it.")
    if turn:
        lines.append(name + " works on it now: this ends its turn.")
    elif card["data"].get("state") == "running" and not board_waits.is_driven(store, card):
        lines.append("Its session may be at work on it. That turn is not ended: it reads of this later.")
    elif card["data"].get("state") == "running" and at_work_elsewhere(store, card):
        lines.append(agent_name(store, card) + " may be at work on it, in a turn for another card. That turn is not ended.")

    on_their_own, ask_first = waiters(store, card)
    if on_their_own:
        lines.append(and_words(on_their_own) + (" waits on this and goes on." if len(on_their_own) == 1 else " wait on this and go on."))
    if ask_first:
        lines.append(and_words(ask_first) + (" waits on this and asks you" if len(ask_first) == 1 else " wait on this and ask you") + " whether to go on.")
    if recurring(card):
        lines.append("It stops running.")
    under = children(store, card)
    if lines and under:
        lines.append(and_words(under) + (" stays" if len(under) == 1 else " stay") + " on the board.")
    about = [board_hooks.reply_key(dict(item["data"], id=item["id"])) for item in asks + holds + late + replies]
    return lines, lines + sorted(about) + (["turn " + turn.sid + " " + turn.start] if turn else [])


# A hold: an ask of the board's that stops the agent until the person says how to go on (board_driver.Session.hold).

def held_elsewhere(store, item):
    """The (card, reply) pairs on other cards that this hold keeps back, oldest first, or [] when it is none or for this card alone."""
    drive = item["data"].get("drive")
    about = drive.get("about") or [] if isinstance(drive, dict) and drive.get("hold") else []
    found = []
    for reply in store.docs["items"].values() if about else []:
        card = store.docs["streams"].get(reply["data"].get("stream"))
        if card and card["id"] != item["data"].get("stream") and reply["data"].get("status") == "answered" and board_hooks.reply_key(dict(reply["data"], id=reply["id"])) in about:
            found.append((card, reply))
    return sorted(found, key=lambda pair: str(pair[1]["data"].get("repliedAt") or ""))


def moved_hold(store, item, at):
    """The writes that put a hold on the next card it is about, where it stands as before: nothing starts before the person's
    answer."""
    others = held_elsewhere(store, item)
    if not others:
        return []
    card = others[0][0]
    drive = {"about": [board_hooks.reply_key(dict(reply["data"], id=reply["id"])) for _, reply in others], "state": card["data"].get("state")}
    said = board_waits.line(card["id"], "claude", "ask", str(item["data"].get("title")), at)
    said["data"]["item"] = item["id"]
    return [{"op": "update", "collection": "items", "doc_id": item["id"], "data": {"stream": card["id"], "drive": drive}}, said,
            {"op": "update", "collection": "streams", "doc_id": card["id"], "data": dict(board_waits.touched(at), **({} if recurring(card) else {"state": "you"}))}]


# What a session writes on such a card.

def is_marked(data):
    return data.get("state") == "done" and data.get("doneBy") == YOU


def wrote_since(store, card):
    """Whether the person wrote on the card after they marked it done, and nobody has dealt with it yet. The close settled all that
    was there before, so a note of the same millisecond came after it."""
    since = board_doctor.parse_time(card["data"].get("doneAt"))
    for item in unsettled(store, card):
        written = board_doctor.parse_time(item["data"].get("repliedAt"))
        if item["data"].get("status") == "answered" and item["data"].get("kind") not in MADE_BY_THE_BOARD and written and since and written >= since:
            return True
    return False


def check_writes(store, writes):
    """A session's batch, before anything is written: it does not open a card the person marked done, unless they wrote on it
    again. The end of a recurring card's run keeps its results and leaves that card done, with a line for the session. Gives
    those lines. The caller holds the store's lock."""
    said = []
    for write in writes:
        data, card = write.get("data"), store.docs["streams"].get(str(write.get("doc_id", "")))
        if write.get("collection") != "streams" or write.get("op") not in ("set", "update") or not isinstance(data, dict) or card is None or not is_marked(card["data"]):
            continue
        shown = board_passed.View(store.docs).see("streams", card["id"], card["data"])  # the session reads this
        whole, name = write["op"] == "set", " ".join(part for part in (board_waits.label_of(shown), str(shown.get("title") or "")) if part)
        opens = data.get("state") != "done" if whole or "state" in data else False
        if opens and wrote_since(store, card):
            continue
        if opens and recurring(card):
            said.append(name + " stays done: the person marked it done. The rest of what you wrote is there.")
            for key in PARKED:
                data.pop(key, None)
            data.update(state="done")
        elif opens:
            raise Refused(403, "the person marked " + name + " done, so it stays done, and nothing of this was written. Leave out its state. Only when they say so: board.py reopen")
        for key in ("doneBy", "doneAt"):
            data.pop(key, None)
            if whole:
                data[key] = card["data"].get(key)
    return said


def is_unread(item):
    import board  # board.py imports the server, which imports this file
    return board.unseen(item) and item.get("kind") not in MADE_BY_THE_BOARD and not item.get("drive")


def waiters(store, card):
    """The names of the open cards blocked by this one or by an ask on it: (those that go on by themselves, those that ask the
    person first). See board_waits.go_on and board_team.wake_blocked_by."""
    on_their_own, ask_first = [], []
    for other in store.docs["streams"].values():
        blocked_by = other["data"].get("blockedBy")
        if other["data"].get("state") != "blocked" or other["data"].get("archived") or not isinstance(blocked_by, dict):
            continue
        if blocked_by.get("card") == card["id"] and not blocked_by.get("member"):
            alone = blocked_by.get("by") == board_waits.SESSION and not board_waits.is_driven(store, other)
            (on_their_own if alone else ask_first).append(board_waits.name_of(other))
    return sorted(on_their_own), sorted(ask_first)


def children(store, card):
    return sorted(board_waits.name_of(other) for other in store.docs["streams"].values()
                  if other["data"].get("parent") == card["id"] and not other["data"].get("archived") and other["data"].get("state") != "done")


def and_words(names):
    """"W5", "W5 and W6", or with more than three "W5, W6 and 4 more"."""
    if len(names) > 3:
        return ", ".join(names[:2]) + " and " + str(len(names) - 2) + " more"
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


# The turns the board runs.

def cards_of(turn):
    return {turn.card} | {card_id for card_id, _ in turn.replies} | {card["id"] for card, _ in turn.waiting}


def agent_name(store, card):
    """The name of the agent the board runs for the card's session."""
    adapter = store.driver.adapter_of(session_of(store, card)) if store.driver else None
    return adapter.SHORT_NAME if adapter else "the agent"


def session_of(store, card):
    return card["data"].get("owner") or store.home_session()


def at_work_elsewhere(store, card):
    """Whether the board runs a turn of the card's session. The card is none of those it was started for (turn_on)."""
    session = store.driver.sessions.get(session_of(store, card)) if store.driver else None
    turn = session.now if session else None
    return bool(turn and not turn.over)


def turn_on(store, card_id):
    """(the turn the board runs that is about this card, the agent's name), or (None, "")."""
    for session in list(store.driver.sessions.values()) if store.driver else []:
        turn = session.now
        if turn and not turn.over and card_id in cards_of(turn):
            return turn, session.adapter.SHORT_NAME
    return None, ""


def tell_driven(store, card):
    """An agent the board runs hears of it in its next prompt (`told`)."""
    if board_waits.is_driven(store, card):
        kept = store.driver.kept["done"].setdefault(session_of(store, card), [])
        kept += [] if card["id"] in kept else [card["id"]]
        store.driver.save()


def told(session, turn):
    """The sentences for this turn's prompt, one for each card that is still done as the person left it. A card that is open again,
    or on which they wrote since, needs none."""
    with session.store.lock:
        turn.told_done = list(session.driver.kept["done"].get(session.name) or [])
        cards = [session.store.get("streams", card_id) for card_id in turn.told_done]
        return ["The person marked " + board_waits.name_of(card) + " done, so leave that card." for card in cards
                if card and is_marked(card["data"]) and not wrote_since(session.store, card)]


def heard(session, turn):
    """The agent works, so it has read them. The caller holds the store's lock, and saves drive.json with the turn."""
    left = [card_id for card_id in session.driver.kept["done"].pop(session.name, []) if card_id not in turn.told_done]
    if left:
        session.driver.kept["done"][session.name] = left


def still_wanted(session, turn):
    """Before the prompt goes out: leaves out what was closed since the turn was chosen. False when nothing is left."""
    left = [(card, item) for card, item in turn.waiting if (session.store.get("items", item["id"]) or {"data": {}})["data"].get("status") == "answered"]
    if left:
        turn.waiting, turn.card = left, left[0][0]["id"]
    return bool(left)


def is_closed(session, turn):
    """Whether the person marked a card of this turn done since it began. Not by its state, which the agent may have written since."""
    started = board_doctor.parse_time(turn.start)
    for card_id in cards_of(turn):
        at = board_doctor.parse_time((session.store.get("streams", card_id) or {"data": {}})["data"].get("doneAt"))
        if at is not None and at >= started:
            return True
    return False


def not_closed(store, waiting):
    """These (card, reply) pairs without the replies that closed with their card."""
    left = []
    for card, item in waiting:
        at = board_doctor.parse_time((store.get("streams", card["id"]) or {"data": {}})["data"].get("doneAt"))
        written = board_doctor.parse_time(item.get("repliedAt"))
        if at is None or (written is not None and written > at):
            left.append((card, item))
    return left


def end_turn(session, turn, call):
    """Ends the turn, with a line on the closed card that says what it cost and ran. What it took from other cards waits again."""
    import board_aside
    import board_driver
    driver, store, name = session.driver, session.store, session.adapter.SHORT_NAME
    with store.lock:
        for item_id in turn.asks:
            if (store.get("items", item_id) or {"data": {}})["data"].get("status") in ("open", "answered"):
                session.close_ask(item_id, name + "'s turn was ended.")
        others = [(card_id, item_id) for card_id, item_id in turn.replies if (store.get("items", item_id) or {"data": {}})["data"].get("status") == "answered"]
        store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": {"seenAt": None}} for _, item_id in others])
        if others:
            board_aside.tell(session, "Your last turn was ended, since the person marked its card done, and what they wrote on the other cards comes again. What you did of it already, do not do again: say what came of it.")
        driver.end_turn(session.name)
    driver.allow_again(turn.waiting)
    turn.over = True
    board_aside.stop_prompt(session, turn, call)

    cost = turn.cost - session.spent + turn.cost_before if turn.cost is not None and session.spent is not None else None
    driver.note_cost(session.adapter, turn.sid, cost and cost - turn.cost_before)
    session.spent, session.ended = turn.cost if turn.cost is not None else session.spent, board_waits.now_text()
    at = board_waits.now_text()
    ran = [board_driver.board_alone.shown(command) for command in turn.ran()]
    said = board_waits.line(closed_card(store, turn), "claude", "update", name + "'s turn was ended, since you marked this card done.", at)
    said["data"].update(board_aside.line_fields({"cost": cost, "tokens": turn.tokens, "ran": turn.ran_before + ran}))
    # The person's own act is no news to them.
    store.write([said, {"op": "update", "collection": "streams", "doc_id": said["data"]["stream"], "data": {"readAt": at}}])
    session.show("waiting")


def closed_card(store, turn):
    return next((card_id for card_id in [turn.card] + sorted(cards_of(turn)) if (store.get("streams", card_id) or {"data": {}})["data"].get("state") == "done"), turn.card)
