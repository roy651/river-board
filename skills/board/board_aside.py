"""A question of an agent the board runs does not hold up the rest (board_driver.py). The agent has one conversation and one
turn at a time, so a turn that waits for the person's answer would keep every other card waiting. When the person wrote
something else meanwhile, the board ends that turn (`session/cancel`), which the conversation survives:

- A note on the ask's own card withdraws the question, also one written after an answer that Bob did not get yet: the ask closes, and
  the note starts the next turn, which is told so.
- Something on another card, or the answer to an earlier question set aside, puts the question aside: its ask stays open, and the
  answer starts a turn of its own later, "Your request was allowed: ... Go on where you stopped". When that turn asks for the
  very same thing, it gets the person's answer once, without a second ask. Anything else asks as before. The replies on other
  cards that the ended turn had taken wait again.

A turn that works is never ended, only one that waits. Two things are kept in drive.json: `aside`, by the ask's item id
{session, card, state, replies, request, call, cost, tokens, ran, form, said}, and `tell`, by session, sentences for the agent's next turn. What
the person said no to or took back is kept beside them (board_allow.note_no). The replies
on the question's card stay read and open until its answer came. The questions of one form (`form`) are set aside together, and gone
on with in one turn once the last one is answered."""

import json
import time
from datetime import datetime, timezone

import board_allow
import board_alone
import board_close
import board_doctor
import board_driver
import board_hooks

CANCEL_SECONDS = 10   # how long the agent may take to end a cancelled turn
WITHDRAWN = "Withdrawn, you wrote a note."
PERMISSION = "session/request_permission"


def of(session):
    """{item id: what is kept} of this session's questions set aside."""
    with session.store.lock:
        return {item_id: kept for item_id, kept in session.driver.kept["aside"].items() if kept.get("session") == session.name}


def made_again(session, kept):
    """The ask as it was made, to read the person's answer with."""
    request = kept["request"]
    if request["method"] == PERMISSION:
        return board_driver.permission_ask(request["params"], kept["call"], session.adapter)
    return board_driver.form_ask(request["params"], session.adapter.SHORT_NAME)


def words_of(data):
    return (data.get("reply") or "").strip()


def subject(kept):
    """What the question was about, in a few words: the command, the tool's title or the message."""
    text = board_driver.command_of(kept["call"]) or kept["call"].get("title") or kept["request"]["params"].get("message")
    return board_driver.one_line(text or "your request", 600)


def is_answer(session, kept, data):
    """Whether the item holds an answer the question takes, and the person wrote no note on the card after it: a note takes it
    back."""
    return (data.get("status") == "answered" and made_again(session, kept).answer(data.get("choice"), words_of(data)) is not None
            and not noted_after(session, kept["card"], data.get("repliedAt")))


def noted_after(session, card_id, at=None):
    """Whether a note of the person waits on the card, written after this time. An answer to another ask there is no note."""
    since = board_doctor.parse_time(at)
    for card, item in session.waiting():
        written = board_doctor.parse_time(item.get("repliedAt"))
        if card["id"] == card_id and item.get("askedBy") == "you" and (since is None or written is None or written > since):
            return True
    return False


def answered(session, old=False):
    """The oldest question set aside that the person answered, as [(card, item)], or []. With `old` also one answered before the
    person let the board run the agent, which starts no turn by itself."""
    found = []
    for item_id, kept in of(session).items():
        doc, card = session.store.get("items", item_id), session.store.get("streams", kept["card"])
        if doc and card and (old or session.driver.starts_a_turn(doc["data"], session.adapter)) and is_answer(session, kept, doc["data"]) and with_it(session, item_id, kept) is not None:
            found.append((dict(card["data"], id=card["id"]), dict(doc["data"], id=item_id)))
    return sorted(found, key=lambda pair: str(pair[1].get("repliedAt") or ""))[:1]


def with_it(session, item_id, kept):
    """The other questions of the same form that are set aside, each (item id, what is kept, the item), or None while one of them
    has no answer yet."""
    others = [(other, held) for other, held in of(session).items() if kept.get("form") and held.get("form") == kept["form"] and other != item_id]
    found = [(other, held, (session.store.get("items", other) or {"data": {}})["data"]) for other, held in others]
    return found if all(is_answer(session, held, data) for _, held, data in found) else None


def settle(session):
    """Before each turn: a question set aside whose card got a note is withdrawn, one whose ask is gone is forgotten, and an answer
    that is none opens it again."""
    for item_id, kept in of(session).items():
        with session.store.lock:
            doc = session.store.get("items", item_id)
            data = doc["data"] if doc else {}
            if data.get("status") not in ("open", "answered") or session.store.get("streams", kept["card"]) is None:
                forget(session, item_id, kept)
            elif noted_after(session, kept["card"], data.get("repliedAt") if data["status"] == "answered" else None):
                withdraw(session, item_id, kept)
            elif data["status"] == "answered" and not is_answer(session, kept, data):
                session.open_again(item_id, data)


def forget(session, item_id, kept):
    """The question will not be gone on with: the replies on its card close, and the card gets the state it had. The caller holds the
    store's lock."""
    card_id = kept["card"]
    session.store.write([{"op": "update", "collection": "items", "doc_id": reply, "data": {"status": "closed"}} for reply in open_replies(session, kept)])
    card = session.store.get("streams", card_id)
    if card and card["data"].get("state") == "you" and not session.open_asks(card_id):
        session.set_state(card_id, kept["state"])
    session.driver.kept["aside"].pop(item_id, None)
    if kept["request"]["method"] == PERMISSION:
        board_allow.note_no(session, kept["call"])
    session.driver.save()


def open_replies(session, kept):
    docs = [session.store.get("items", item_id) for item_id in kept["replies"]]
    return [doc["id"] for doc in docs if doc and doc["data"].get("status") == "answered" and not board_driver.unseen(doc["data"])]


def withdraw(session, item_id, kept):
    """The person wrote a note on the card in place of an answer, or after it. The caller holds the store's lock."""
    session.close_ask(item_id, WITHDRAWN)
    session.say(kept["card"], WITHDRAWN, item=item_id, **line_fields(kept))
    tell(session, "The person withdrew your earlier request, so leave it: " + subject(kept))
    forget(session, item_id, kept)


def tell(session, sentence):
    session.driver.kept["tell"].setdefault(session.name, []).append(sentence)


def line_fields(kept):
    """What the turn cost and ran before it was ended."""
    spent = {"cost": round(kept["cost"], 4)} if kept.get("cost") is not None else {"tokens": kept["tokens"]} if kept.get("tokens") else {}
    return dict(spent, **board_alone.ran(kept.get("ran") or []))


# In a turn that waits for the person.

def works(turn):
    """Whether a tool runs beside the open question. A question to the person is a tool of the agent's too, of the kind "other" and
    without a command, and runs nothing."""
    running = [call for call in turn.tools.values() if call.get("status") == "in_progress"]
    plain = [call for call in running if not board_driver.command_of(call) and call.get("kind") in (None, "other")]
    questions = [ask for ask in turn.asks.values() if ask.request["method"] != PERMISSION]
    return len(plain) < len(running) or len(plain) > len(questions)


def wanted_elsewhere(session, turn):
    """Whether something of another card has to wait for this question: what the person wrote there, an answer to a question set
    aside, or a reply this very turn took and did not answer yet. Not while no other turn may start in this hour."""
    driver = session.driver
    if len(driver.recent_turns()) >= driver.turns_an_hour():
        return False
    return bool(others_taken(session, turn) or answered(session) or any(card["id"] != turn.card for card, _ in session.waiting()))


def others_taken(session, turn):
    docs = [session.store.get("items", item_id) for card_id, item_id in turn.replies if card_id != turn.card]
    return [doc["id"] for doc in docs if doc and doc["data"].get("status") == "answered" and not board_driver.unseen(doc["data"])]


def make_room(session, turn, call):
    """Ends the turn when it waits for an answer and the person wants something else first. True when it did."""
    if not turn.asks or works(turn):
        return False
    if not noted_after(session, turn.card) and not wanted_elsewhere(session, turn):
        return False

    with session.store.lock:
        docs = [session.store.get("items", item_id) for item_id in turn.asks]
        if not all(doc and doc["data"].get("status") == "open" for doc in docs):
            return False  # answered this moment: the agent gets the answer first
        questions = keep_questions(session, turn)
    end_aside(session, turn, call, questions)
    return True


def set_aside(session, turn, call):
    """Ends the turn and keeps its questions, whose answers start a turn of their own later."""
    end_aside(session, turn, call, keep_questions(session, turn))


def keep_questions(session, turn):
    """Writes down the questions of a turn that is about to end, and gives them, by item. What it took from other cards waits again."""
    driver, ran = session.driver, [board_alone.shown(command) for command in turn.ran()]
    with session.store.lock:
        docs = {item_id: session.store.get("items", item_id) for item_id in turn.asks}
        docs = {item_id: doc for item_id, doc in docs.items() if doc}
        questions, others = {}, others_taken(session, turn)
        for item_id, ask in turn.asks.items():
            if item_id not in docs:
                continue
            params = {key: value for key, value in (ask.request.get("params") or {}).items() if key != "sessionId"}
            state = docs[item_id]["data"]["drive"].get("state")
            questions[item_id] = {"session": session.name, "card": turn.card, "state": "idle" if state in (None, "running") else state,
                                  "replies": [] if questions else [reply for card_id, reply in turn.replies if card_id == turn.card],
                                  "request": {"method": ask.request["method"], "params": params}, "call": ask.call, "cost": None, "ran": [] if questions else turn.ran_before + ran}
            if ask.request.get("form"):
                questions[item_id].update(form=next(iter(questions)), said=ask.request["form"].said)
        session.store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": {"drive": {"aside": True, "state": kept["state"]}}} for item_id, kept in questions.items()]
                            + [{"op": "update", "collection": "items", "doc_id": item_id, "data": {"seenAt": None}} for item_id in others])
        if others:
            tell(session, "Your last turn was ended at your question, and what the person wrote on the other cards comes again. What you did of it already, do not do again: say what came of it.")
        driver.kept["aside"].update(questions)
        driver.end_turn(session.name)  # in one write of drive.json: a restart finds the turn, or the question set aside
    return questions


def end_aside(session, turn, call, questions):
    """Ends the prompt of a turn whose questions are kept. Not with the store's lock held: the agent can take its time to stop, and
    nothing else on the board could be read or written meanwhile."""
    driver = session.driver
    driver.allow_again(turn.waiting)
    turn.over = True
    stop_prompt(session, turn, call)
    with session.store.lock:
        first = next(iter(questions))
        if first in driver.kept["aside"] and turn.cost is not None and session.spent is not None:
            driver.kept["aside"][first]["cost"] = turn.cost - session.spent + turn.cost_before
            driver.save()
        elif first in driver.kept["aside"] and turn.tokens:
            driver.kept["aside"][first]["tokens"] = turn.tokens
            driver.save()
    session.spent, session.ended = turn.cost if turn.cost is not None else session.spent, board_doctor.stamp(datetime.now(timezone.utc))
    session.show("waiting")


def put_back(session, turn, sentence):
    """What the turn was given waits again, with this sentence for the agent beside it. True when there is any. The caller holds the
    store's lock."""
    docs = [session.store.get("items", item_id) for _, item_id in turn.replies]
    back = [doc["id"] for doc in docs if doc and doc["data"].get("status") == "answered"]
    session.store.write([{"op": "update", "collection": "items", "doc_id": item_id, "data": {"seenAt": None}} for item_id in back])
    tell(session, sentence)
    session.driver.end_turn(session.name)
    session.driver.allow_again(turn.waiting)
    turn.over = True
    return bool(back)


def switched_off(session, turn, call):
    """The person turned the agent's switch off while its turn waits for them: nothing more goes to it."""
    name = session.adapter.SHORT_NAME
    with session.store.lock:
        for item_id in list(turn.asks):
            session.close_ask(item_id, "You turned off \"Let the board run " + name + "\", so its turn was ended. Nothing was done on this.")
        put_back(session, turn, "Your last turn was ended before it was done. What you did of it already, do not do again: say what came of it.")
    stop_prompt(session, turn, call)
    session.say(turn.card, name + "'s turn was ended, since you turned off \"Let the board run " + name + "\".", **spent_on(turn))
    session.show("waiting")


def go_on_later(session, turn, text):
    """After a no, when another program has the conversation open by now: what the turn was given waits for the next one, which
    begins once that program has closed it, and is told of the no."""
    with session.store.lock:
        waits = put_back(session, turn, text)
    said = session.adapter.DRIVE_BUSY_LINE + ". "
    session.say(turn.card, said + ("Then the board tells it of your no, and it goes on." if waits else "It hears of your no with your next note."), **spent_on(turn))
    session.show("waiting")


def spent_on(turn):
    return line_fields({"tokens": turn.tokens, "ran": turn.ran_before + [board_alone.shown(command) for command in turn.ran()]})


def stop_prompt(session, turn, call):
    """Cancels the prompt that runs, and with it the agent's open requests. An agent that does not end it is stopped."""
    session.client.notify("session/cancel", {"sessionId": turn.sid})
    for ask in turn.asks.values():
        session.pass_on(ask.request, ask.cancelled)
    deadline, over = time.monotonic() + CANCEL_SECONDS, False
    while not over and time.monotonic() < deadline:
        over = call.wait(board_driver.TICK_SECONDS)
        for message in session.client.take():
            cost = board_driver.cost_in(message)
            turn.cost = turn.cost if cost is None else cost
    turn.tokens += board_driver.tokens_in(call.result if isinstance(call.result, dict) else {})
    if not over or call.error:
        session.disconnect()


# The turns after it.

def pick(session, turn):
    """Takes the answer this turn goes on with, as it is now. False when there is none any more: changed or taken back since the
    turn was chosen."""
    item_id = turn.waiting[0][1]["id"]
    kept = of(session).get(item_id)
    if kept is None:
        return True  # a turn for replies
    with session.store.lock:
        doc = session.store.get("items", item_id)
        if doc is None or not is_answer(session, kept, doc["data"]):
            return False
        others = with_it(session, item_id, kept)
        if others is None:
            return False
        turn.resumed, turn.resumed_with = (item_id, kept, dict(doc["data"])), others
    return True


def prompt(session, turn):
    """What the prompt says of a question: the answer to the one this turn goes on with, and what else is to tell."""
    said = []
    if turn.resumed:
        _, kept, data = turn.resumed
        choice = data.get("choice") or ""
        if kept["request"]["method"] != PERMISSION:
            pairs = [(subject(one), ": ".join(part for part in (given.get("choice"), words_of(given)) if part)) for _, one, given in [turn.resumed] + turn.resumed_with]
            pairs = [tuple(pair) for pair in kept.get("said") or []] + pairs
            said.append("Your question was answered. " + " ".join("You asked: " + question + " The answer: " + answer + "." for question, answer in pairs) + " Go on where you stopped.")
        elif choice in made_again(session, kept).runs:
            said.append("Your request was allowed: " + subject(kept) + ". Go on where you stopped.")
        else:
            said.append("Your request was rejected: " + subject(kept) + ". Do not do that, and go on without it.")
        said.append("What the person wrote meanwhile, if anything, is in your context, from river-board.")
    turn.told = list(session.driver.kept["tell"].get(session.name) or [])
    return " ".join(said + turn.told + board_close.told(session, turn))


def take_up(session, turn, given):
    """The agent works. In a turn that goes on with a question, the replies on its card are the turn's again, and the ask closes. A
    question whose card got a note that this turn's hook handed over (`given`) is withdrawn, which the next turn is told. The
    caller holds the store's lock, and saves drive.json with the turn."""
    kept_of = session.driver.kept
    board_close.heard(session, turn)
    left = [sentence for sentence in kept_of["tell"].pop(session.name, []) if sentence not in turn.told]
    if left:
        kept_of["tell"][session.name] = left
    if any(sentence.startswith(board_hooks.SAID_NO) for sentence in turn.told):
        board_allow.be_careful(session, turn)  # it goes on after a no (go_on_later)
    if turn.resumed:
        kept = turn.resumed[1]
        for one_id, one, data in [turn.resumed] + turn.resumed_with:
            now, permission = (session.store.get("items", one_id) or {"data": {}})["data"], one["request"]["method"] == PERMISSION
            same = is_answer(session, one, now) and (now.get("choice"), words_of(now)) == (data.get("choice"), words_of(data))
            if same:
                turn.given.append({"about": signature(one["request"], one["call"]), "call": one["call"] if permission else None, "choice": data.get("choice") or "", "words": words_of(data), "option": option_of(session, one, data), "at": now.get("repliedAt")})
            # Else the person took it back or changed it since the prompt was made: the agent has to ask again.
            if permission and same and data.get("choice") in made_again(session, one).runs:
                board_allow.note_yes(session, one["call"])
            elif permission:
                board_allow.note_no(session, one["call"], turn)
            kept_of["aside"].pop(one_id, None)
        turn.tokens += kept.get("tokens") or 0
        turn.cost_before, turn.ran_before = kept.get("cost") or 0, kept.get("ran") or []
        turn.replies = [(kept["card"], reply) for reply in open_replies(session, kept)] + turn.replies
    noted = {doc["data"]["stream"] for doc in given if doc["data"].get("askedBy") == "you"}
    for item_id, kept in of(session).items():
        if kept["card"] in noted:
            withdraw(session, item_id, kept)


def option_of(session, kept, data):
    """The option the person chose, {kind, name}: a new request has options of its own."""
    chosen = (made_again(session, kept).answer(data.get("choice"), "") or {}).get("outcome") or {}
    return next((option for option in kept["request"]["params"].get("options") or [] if option.get("optionId") == chosen.get("optionId")), {})


def same_option(chosen, options):
    """The option of a new request that says what the person chose, or None: the one of its kind and name, else the only one of its
    kind. Allowed for good is allowed now, when the request offers no such option or several."""
    kind = [option for option in options if option.get("kind") == chosen.get("kind")]
    named = [option for option in kind if option.get("name") == chosen.get("name")]
    if named or len(kind) == 1:
        return (named or kind)[0]
    return next((option for option in options if option.get("kind") == "allow_once"), None) if chosen.get("kind") == "allow_always" else None


def signature(request, call):
    """What a request is about, the same for a second one with the same tool and arguments."""
    params = request.get("params") or {}
    about = {key: call.get(key) for key in ("kind", "title", "rawInput", "locations", "content")} if request["method"] == PERMISSION else {key: params.get(key) for key in ("message", "requestedSchema")}
    return json.dumps(about, sort_keys=True)


def give(session, turn, request, made):
    """Answers a request the person has answered already, once. True when it did."""
    about = signature(request, made.call) if turn.given else None
    given = next((one for one in turn.given if one["about"] == about), None)
    if not given or noted_after(session, turn.card, given["at"]):
        return False
    if request["method"] == PERMISSION:
        option = same_option(given["option"], (request.get("params") or {}).get("options") or [])
        result = {"outcome": {"outcome": "selected", "optionId": option.get("optionId")}} if option else None
    else:
        result = made.answer(given["choice"], given["words"])
    if result is None:
        return False
    turn.given.remove(given)
    if request["method"] == PERMISSION and not str(given["option"].get("kind")).startswith("reject"):
        session.tool_started(turn, made.call)
    else:
        session.note_answer(turn, request, made.call, {"choice": given["choice"], "reply": given["words"]})
    session.pass_on(request, result)
    return True
