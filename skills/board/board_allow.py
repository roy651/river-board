"""The board's own Allow, for an agent that works without asking but has no way of its own to do so (the adapter's
DRIVE_ALONE_BOARD_ALLOWS: Antigravity, whose switch is meta/settings antigravityWithoutAsking).

Such an agent stays in the mode that asks. In a turn that runs without asking (board_driver.Driver.share) the board answers
each of its permission requests with the option that allows it once, at once. So every request passes through here, and what
was allowed stands in the turn's `ran` and in the window of board_watch.py, as the board's answer.

The person is asked as without the switch (allow gives False):
- when the switch, or the one that lets the board run the agent, was turned off since the turn began;
- when a card of the turn has a teammate's text by now (board_alone.py), also one that came during the turn;
- for the rest of the turn once the person said no in it: the agent could try the same thing in another way;
- when the request offers not exactly one option of the kind allow_once, or holds anything not known here.
A question of the agent (elicitation/create) never comes here."""

import board_close
import board_driver

REQUEST_KEYS = {"sessionId", "toolCall", "options"}
CALL_KEYS = {"sessionUpdate", "toolCallId", "name", "args", "title", "kind", "status", "content", "locations", "rawInput", "rawOutput"}
CALL_KINDS = ("execute", "edit", "delete", "move", "read", "search", "fetch")   # not "other" or "switch_mode": it could be anything
OPTION_KINDS = ("allow_once", "allow_always", "reject_once", "reject_always")


def why_it_asks(session, turn):
    """(the teammate's text because of which a permission is asked for, or "", whether the turn runs without asking now)."""
    texts = session.driver.teammates_texts()
    since = texts.get(turn.card, "")
    if not session.adapter.DRIVE_ALONE_BOARD_ALLOWS:
        return since, session.alone  # set at the agent's start, so it holds for the whole turn
    if not since and any(card_id in texts for card_id in board_close.cards_of(turn)):
        since = "another card of this turn has a text from a teammate"
    settings = session.driver.settings()
    return since, session.alone and not since and session.driver.switched_on(session.adapter) and settings.get(session.adapter.DRIVE_ALONE_SETTING) is True


def allow(session, turn, request, params, call):
    """Allows the permission request, `params` about the tool call `call`, once. False when the person has to be asked."""
    if not session.adapter.DRIVE_ALONE_BOARD_ALLOWS or said_no(turn):
        return False
    option_id = option_to_allow(turn, params, call)
    if option_id is None:
        return False

    with session.store.lock:
        _, alone = why_it_asks(session, turn)
        if not alone or board_close.is_closed(session, turn) or session.store.get("streams", turn.card) is None:
            return False
        call_id = call["toolCallId"]
        turn.tools.setdefault(call_id, {}).update(call, ran=True)
        turn.asked.discard(call_id)
        session.tool_started(turn, call)  # before the Allow goes out, so that a restarted server knows that it may have run
    session.client.answer(request, {"outcome": {"outcome": "selected", "optionId": option_id}}, by_board=True)
    return True


def said_no(turn):
    """Whether the person said no to something in this turn, or the turn goes on with their no to an earlier question."""
    return bool(turn.refused) or any(str(given["option"].get("kind")).startswith("reject") for given in turn.given)


def option_to_allow(turn, params, call):
    """The id of the option that allows this request once, or None for a request that holds anything the board does not know."""
    given, options = params.get("toolCall"), params.get("options")
    if set(params) - REQUEST_KEYS or params.get("sessionId") != turn.sid:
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
