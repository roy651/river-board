"""The person marks a card done themselves, with "Mark this card done" in its Actions menu.

Whatever is open on the card closes with it, so `close` first says what that is, and writes nothing until the person has said
yes to those very lines. The card keeps `doneBy` "you" and `doneAt`, by which board.py status tells its session, since no session
wakes for it. A turn the board runs on the card (board_driver.py) is ended. "Open again..." brings the card back, Resume a
recurring one.

Not every card has the button: a finished one has Read, a teammate's note "Done...", which asks what to tell them, and a card
that follows a teammate's Stop tracking or Got it."""

import board_doctor
import board_items
import board_waits
from board_cards import Refused, is_on_ice, recurring

YOU = "you"
CLOSED = "Closed with the card."
MADE_BY_THE_BOARD = ("moved", board_waits.UNBLOCKED)  # items that only tell a session something


def close(store, body):
    """{card, sure} -> {card, stay}, or {card, asks, pause} with nothing written. `asks` are the lines the person has to say yes to,
    and `sure` those the page showed: when something changed since, it asks again. `stay`: the names of the open cards under it."""
    with store.lock:
        card = board_waits.card_named(store.docs["streams"], body.get("card"))
        problem = why_not(store, card)
        if problem:
            raise Refused(409, board_waits.name_of(card) + " " + problem)
        lines, repeat = what_ends(store, card), recurring(card)
        if lines and body.get("sure") != lines:
            return {"card": card["id"], "asks": lines, "pause": bool(repeat) and not repeat.get("paused")}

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
                  for item in unsettled(store, card)]
        tell_driven(store, card)
        store.write(writes + [{"op": "update", "collection": "streams", "doc_id": card["id"], "data": fields}, board_waits.line(card["id"], "you", kind, said, at)])
        return {"card": card["id"], "stay": children(store, card)}


def why_not(store, card):
    """Why this card has no such button, after its name, or "". The page offers it by the same rule."""
    data, role = card["data"], board_waits.role_of(card)
    if data.get("state") == "done":
        return "is done already"
    if data.get("archived"):
        return "is on ice" if is_on_ice(data) else "is archived"
    if role == "recipient" or data.get("state") == "incoming":
        return "is a teammate's note: its own Done asks what to tell them"
    if role:
        return "follows a teammate's card or note: it ends with Stop tracking or Got it"
    if any(board_items.is_read_ask(item["data"]) and item["data"].get("status") == "open" for item in unsettled(store, card)):
        return "waits for your Read, which closes it"
    return ""


def unsettled(store, card):
    return [item for item in store.docs["items"].values() if item["data"].get("stream") == card["id"] and not board_waits.is_settled(item)]


def what_ends(store, card):
    """What the person should know before the card closes, a sentence each, or []."""
    items, lines = unsettled(store, card), []
    asks = [item for item in items if item["data"].get("status") == "open" and item["data"].get("askedBy") != "you"]
    if asks:
        lines.append("1 question is open on it, and it closes with it." if len(asks) == 1 else str(len(asks)) + " questions are open on it, and they close with it.")

    turn, name = turn_on(store, card["id"])
    replies = [] if turn else [item for item in items if is_unread(item["data"])]
    if replies:
        lines.append("1 reply of yours was not read yet, and it closes with it." if len(replies) == 1 else str(len(replies)) + " replies of yours were not read yet, and they close with it.")
    if turn:
        lines.append(name + " works on it now: this ends its turn.")
    elif card["data"].get("state") == "running" and not board_waits.is_driven(store, card):
        lines.append("Its session may be at work on it. That turn is not ended: it reads of this later.")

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
    return lines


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


def turn_on(store, card_id):
    """(the turn the board runs that is about this card, the agent's name), or (None, "")."""
    for session in list(store.driver.sessions.values()) if store.driver else []:
        turn = session.now
        if turn and not turn.over and card_id in cards_of(turn):
            return turn, session.adapter.SHORT_NAME
    return None, ""


def tell_driven(store, card):
    """An agent the board runs hears of it in its next prompt."""
    if board_waits.is_driven(store, card):
        session = card["data"].get("owner") or store.home_session()
        store.driver.kept["tell"].setdefault(session, []).append("The person marked " + board_waits.name_of(card) + " done, so leave that card.")
        store.driver.save()


def still_wanted(session, turn):
    """Before the prompt goes out: leaves out what was closed since the turn was chosen. False when nothing is left."""
    left = [(card, item) for card, item in turn.waiting if (session.store.get("items", item["id"]) or {"data": {}})["data"].get("status") == "answered"]
    if left:
        turn.waiting, turn.card = left, left[0][0]["id"]
    return bool(left)


def is_closed(session, turn):
    """Whether the person marked a card of this turn done since it began."""
    started = board_doctor.parse_time(turn.start)
    for card_id in cards_of(turn):
        data = (session.store.get("streams", card_id) or {"data": {}})["data"]
        at = board_doctor.parse_time(data.get("doneAt")) if data.get("state") == "done" and data.get("doneBy") == YOU else None
        if at is not None and at >= started:
            return True
    return False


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
    session.spent, session.ended = turn.cost if turn.cost is not None else session.spent, board_waits.now_text()
    at = board_waits.now_text()
    ran = [board_driver.board_alone.shown(command) for command in turn.ran()]
    said = board_waits.line(closed_card(store, turn), "claude", "update", name + "'s turn was ended, since you marked this card done.", at)
    said["data"].update(board_aside.line_fields({"cost": cost, "ran": turn.ran_before + ran}))
    # The person's own act is no news to them.
    store.write([said, {"op": "update", "collection": "streams", "doc_id": said["data"]["stream"], "data": {"readAt": at}}])
    session.show("waiting")


def closed_card(store, turn):
    return next((card_id for card_id in [turn.card] + sorted(cards_of(turn)) if (store.get("streams", card_id) or {"data": {}})["data"].get("state") == "done"), turn.card)
