"""Connect: the page's strip "New session in this folder", the server's part. The offers come from the agents' hooks
(board_offers.py). The person presses Connect or "Not this one", and in Claude Code the session's background hook
(board_waker.py) does the rest. Nothing is connected without that press: only the page can send it, and it names a session the
board knows of and a name, never a command or a folder.

"Find running sessions" looks for the sessions of the whole machine (board_found.py), on the press alone, and what it found is
kept in memory until the next press or until the person puts it away. Connect for one whose folder has no board joins that folder, with
the pointer that `board.py join` writes. The page names the session only: the folder is the one it was found in. Its hook could not
wait there, so it hears of the press after its next turn. Until then the page shows it as waiting, and Cancel takes the pointer back."""

import contextlib
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_found
import board_hooks
import board_offers
import board_platform
import board_waker
from board_cards import Refused
from board_doctor import BUSY_AWAY, NOT_LISTENING_AFTER, last_active, parse_time, stamp, write_records

LATE_AFTER = timedelta(minutes=2)   # a session that listens by then is connected; later the page says what to type


class NameGiven(Refused):
    """The refusal of a waiter by the names the person gave with Connect. The waiter ends, since asking again changes nothing."""


class Connect:
    """What the page shows of the sessions that are not on the board. Its methods may be called from any thread."""

    def __init__(self, store, project):
        self.store, self.project = store, Path(project)
        self.found = {}         # session id -> what the last "Find running sessions" said of it
        self.shown = None       # what the pages were told last
        self.finding = threading.Lock()
        # One press at a time. A press that joins a folder, or takes that back, reads and writes in it without the store's lock, which
        # every other request and the server's timer wait for. What such a look said is kept in `found` and in the answers.
        self.pressing = threading.Lock()

    # What the page shows.

    def view(self):
        """[{sid, agent, title, folder, at, doing, state, name, reached, type, wakes, place, board, why, below, more, terminal}], the
        newest first. `state`: "new", "connecting" after the press, "late" when the session did not start its waiter in time, "joining"
        while its folder is joined and it has not heard of it, "ended" when it ended before that. `name`: the one Connect proposes, or
        was given. `reached`: Connect reaches the session. `type`: what the person types in it where Connect does not, or did not.
        `wakes`: false for an agent that reads what is written at its next turn only. `tab`: the name whose tab stands for a session that is
        open and lost its waiter. `found`: "Find running sessions" found it. `hears`: false while no hook of the session waits for the
        press, so that it hears of it after its next turn only. The rest is from board_found.py."""
        with self.store.lock:
            if not board_offers.switched_on(self.project):
                return []
            offers = self.open_offers()
            answers = self.settled_answers(offers)
            rows = []
            joining = {sid: state for sid, answer in answers.items() if sid not in offers for state in [self.joining(sid, answer, offers)] if state}
            for sid in set(offers) | set(self.found) | set(joining):
                offer, found, answer = offers.get(sid) or {}, self.found.get(sid), answers.get(sid) or {}
                if found and isinstance(found.get("pid"), int) and not board_platform.process_alive(found["pid"]):
                    self.found.pop(sid)
                    found = None
                if sid in joining:
                    rows.append(self.joining_row(sid, answer, joining[sid]))
                    continue
                if not offer and not found:
                    continue
                if answer.get("answer") == "connect" and self.adapter_of(offer).REPLIES_THROUGH_HOOKS:
                    continue
                stands = self.standing(sid, offer, found or {}, answer)
                tab = self.name_of(sid) if stands == "open" else ""
                if stands == "connected" or (answer.get("answer") in ("no", "removed") and not found and not tab):
                    continue
                rows.append(dict(self.row(sid, offer, found or {}, answer), tab=tab))
        return sorted(rows, key=lambda row: (row["at"], row["sid"]), reverse=True)

    def open_offers(self):
        """The offers of the sessions that run. One that does not takes its offer with it. The session record keeps the process of each."""
        offers, changed = board_offers.offers(self.project), False
        for sid, offer in list(offers.items()):
            alive, entry = board_offers.is_alive(offer), self.store.records.get(sid)
            if entry is not None and isinstance(offer.get("pid"), int):
                process = [offer["pid"], offer.get("began") or (board_platform.started(offer["pid"]) if alive else "gone")]
                changed = changed or process != entry.get("process")
                entry["process"] = process
            if not alive:
                board_offers.withdraw(self.project, sid)
                del offers[sid]
        if changed:
            self.write_records()
        return offers

    def process_of(self, sid):
        """[pid, its start] of the agent that has the conversation, or None when it is not known."""
        offer, known = board_offers.offer_of(self.project, sid), (self.store.records.get(sid) or {}).get("process")
        return [offer["pid"], offer.get("began") or ""] if isinstance(offer.get("pid"), int) and offer["pid"] != (known or [None])[0] else known

    def runs(self, sid):
        """Whether the session's process runs, looked at now. None when it is not known, as of a session from before 0.53.1 or without hooks."""
        process = self.process_of(sid)
        return board_platform.still_runs(*process) if process else None

    def is_heard(self, sid, process=None):
        """The conversation is heard, from this process when it says so. One known to be gone was that of the time before it was resumed."""
        self.open_offers()
        entry = self.store.records.get(sid) or {}
        if process:
            entry["process"] = process
        elif self.runs(sid) is False:
            entry.pop("process", None)

    def write_records(self):
        write_records(self.store.data_dir.parent, self.store.records, set(self.store.waiter_ids.values()))

    def row(self, sid, offer, found, answer):
        adapter, place = self.adapter_of(offer or found), "here" if offer else found["place"]
        pressed = parse_time(answer["at"]) if self.is_pressed(sid, answer, place) else None
        if pressed and answer.get("joins") and (offer.get("told") == answer["at"] or board_offers.waits_to_join(self.project, sid, answer)):
            pressed = max(pressed, parse_time(offer.get("at") or "") or pressed)  # its hook began to wait only then
        state = "new" if pressed is None else "late" if datetime.now(timezone.utc) - pressed >= LATE_AFTER else "connecting"
        joins = place == "elsewhere" or bool(found.get("terminal"))   # the folder joins, by Connect or by the line
        if place != "here" and not joins:
            name = ""
        else:
            name = answer.get("name") if pressed else self.suggested(sid, offer or found, adapter, joins)
        if place != "here":
            to_type = board_found.join_line(found["folder"], self.project, name) + found["setup"] if found.get("terminal") else found.get("type") or ""
        elif adapter.REPLIES_THROUGH_HOOKS:
            to_type = ""
        elif not offer and answer.get("answer") != "no":
            to_type = "/reload-plugins"  # it runs without the hook, or with one of an older version
        else:
            to_type = adapter.BOARD_COMMAND if name == self.store.home_session() else "Work on the board as " + name
        return {"sid": sid, "agent": adapter.SHORT_NAME, "title": found.get("name") or offer.get("title") or "",
                "folder": self.folder_words(offer.get("folder") or found.get("folder")), "at": offer.get("at") or found.get("at") or "",
                "doing": found.get("doing") or "", "state": state, "name": name, "reached": bool(offer), "type": to_type, "wakes": not adapter.REPLIES_THROUGH_HOOKS,
                "tab": "", "found": bool(found) and place != "elsewhere", "hears": self.hears(offer, answer, adapter),
                "place": place, **{key: found.get(key) or empty for key, empty in (("board", ""), ("why", ""), ("below", []), ("more", 0), ("terminal", False), ("setup", ""), ("alone", ""))}}

    # Where a session stands.

    def standing(self, sid, offer, found, answer):
        """The one place in which a session of an agent with a waiter stands. The tabs, the offers and "Find running sessions" go by it.
        - "connected": its waiter listens, or was heard within the time it may be away. It has the tab of its name.
        - "connecting": the person pressed Connect and it did not listen since. It has a line, which says after a while what to type.
        - "open": it runs, and is neither. Find lists it. By itself it is offered when it is new here. One whose tab the person removed is
          not, and one that lost its waiter keeps its tab, which offers Connect.
        - "": it ended, or nothing is known of its process and it does not listen."""
        if self.runs(sid) is False:
            return ""
        name = self.name_of(sid)
        if name and self.store.waiter_ids.get(name) == sid:
            return "connected"
        if (offer or found) and self.is_pressed(sid, answer, "here" if offer else found.get("place")):
            return "connecting"
        if name and self.was_heard(name, self.held(name, sid).get("heard")):
            return "connected"
        return "open" if offer or found else ""

    def name_of(self, sid):
        """The name the conversation listens under, or listened under last, while it is its name: no other one has it since, and the person did
        not remove its tab. Else ""."""
        names = (self.store.records.get(sid) or {}).get("names") or {}
        own = [name for name, held in names.items() if isinstance(held, dict) and not held.get("closed") and self.had_last(name) == sid]
        return max(own, key=lambda name: (self.store.waiter_ids.get(name) == sid, str(names[name].get("heard") or "")), default="")

    def is_pressed(self, sid, answer, place):
        """Whether the person pressed Connect for it and it did not listen since."""
        return answer.get("answer") == "connect" and place == "here" and bool(parse_time(answer.get("at") or "")) and not self.came_since(sid, answer["at"])

    def came_since(self, sid, moment):
        """Whether a waiter of the conversation listened since that time, under any name whose tab was not removed."""
        names = (self.store.records.get(sid) or {}).get("names") or {}
        return any(isinstance(held, dict) and not held.get("closed") and str(held.get("heard") or "") >= moment for held in names.values())

    def was_heard(self, name, *times):
        """Whether one of the times is within the time a waiter of that name may be away."""
        heard = max((moment for moment in map(parse_time, filter(None, times)) if moment), default=None)
        return bool(heard) and datetime.now(timezone.utc) - heard < (BUSY_AWAY if name in self.store.busy_sessions() else NOT_LISTENING_AFTER)

    def connected_names(self):
        """The names that connected sessions have: each has a tab (Store.with_tabs), also without a card."""
        now, found = datetime.now(timezone.utc), []
        for name, sid in list(self.store.claude_ids.items()):
            heard = parse_time(self.held(name, sid).get("heard") or "")
            if self.store.waiter_ids.get(name) != sid and not (heard and now - heard < BUSY_AWAY):
                continue  # known without a look at any file
            answer = board_offers.answer_of(self.project, sid)
            if name == self.name_of(sid) and self.standing(sid, board_offers.offer_of(self.project, sid), self.found.get(sid) or {}, answer) == "connected":
                found.append(name)
        return found

    def hears(self, offer, answer, adapter):
        """Whether the session hears of Connect at once: its background hook waits, or told it already. The hook ends when it wakes the
        session and when its process is killed, and the next one starts at the end of a turn."""
        if adapter.REPLIES_THROUGH_HOOKS or not offer or (answer.get("at") and offer.get("told") == answer["at"]):
            return True
        return isinstance(offer.get("waker"), int) and board_platform.process_alive(offer["waker"])

    # A session whose folder the page joined, until its hook ran again.

    def joining(self, sid, answer, offers):
        """"joining" while the session has not heard of the press that joined its folder, "ended" when it cannot any more, since it ended or
        its window has another conversation, and else ""."""
        if not isinstance(answer, dict) or not board_offers.waits_to_join(self.project, sid, answer) or self.came_since(sid, answer["at"]):
            return ""
        pid = answer["joins"]["pid"]
        gone = isinstance(pid, int) and (not board_platform.process_alive(pid) or any(offer.get("pid") == pid for other, offer in offers.items() if other != sid))
        return "ended" if gone else "joining"

    def settled_answers(self, offers):
        """The answers, after two things that can happen to a press that joined a folder before its session heard of it. The person began another
        conversation in the same window (/clear): the press goes over to it. Or the session came to the board by itself (/board):
        then it is a Connect like any other."""
        answers = board_offers.answers(self.project)
        for sid, answer in list(answers.items()):
            if isinstance(answer, dict) and answer.get("over") and sid in offers:
                board_offers.write_answer(self.project, sid, {})  # it was opened again, and is a session like any other
                answers = board_offers.answers(self.project)
                continue
            if not isinstance(answer, dict) or not board_offers.waits_to_join(self.project, sid, answer):
                continue
            joins = answer["joins"]
            next_one = next((other for other, offer in offers.items() if other != sid and offer.get("pid") == joins["pid"] and within(offer.get("folder"), joins["folder"])
                             and not answers.get(other) and not self.name_of(other)), None)
            if self.came_since(sid, answer["at"]):
                board_offers.write_answer(self.project, sid, dict(answer, joins=None))
            elif next_one:
                self.found.pop(sid, None)
                board_offers.write_answer(self.project, sid, {})
                board_offers.write_answer(self.project, next_one, answer)
            else:
                continue
            answers = board_offers.answers(self.project)
        return answers

    def joining_row(self, sid, answer, state):
        late = datetime.now(timezone.utc) - parse_time(answer["at"]) >= LATE_AFTER
        return dict(self.row(sid, {}, dict(answer["joins"], place="elsewhere"), {}), name=answer["name"], state=state, type="/reload-plugins" if late and state == "joining" else "")

    def adapter_of(self, offer):
        """The agent of the offer, or of what was found. What Claude Code lists has none."""
        return agent.AGENTS.get(offer.get("agent")) or self.lister()

    def lister(self):
        return next(adapter for adapter in agent.AGENTS.values() if hasattr(adapter, "running_sessions"))

    def folder_words(self, folder):
        """The folder as the page names it: from the board's folder down, "" for that one itself."""
        try:
            below = Path(folder or self.project).relative_to(self.project).as_posix()
            return "" if below == "." else below
        except ValueError:
            return board_found.in_words(folder)

    # Names.

    def usual_name(self, offer, adapter):
        """The name the session has by itself: a joined folder's, an agent's own, or the home session's."""
        return offer.get("joined") or getattr(adapter, "SESSION_NAME", None) or self.store.home_session()

    def names_by_hooks(self):
        """{session id: the name it works under} of the open sessions of agents without a waiter (Codex, Bob), which the board knows by
        their hooks alone. One without an offer began before its hooks wrote any: it counts for as long as a busy session may be away."""
        by_hooks = lambda entry: getattr(agent.AGENTS.get(entry.get("agent")), "REPLIES_THROUGH_HOOKS", False)
        offers, records, now = board_offers.offers(self.project), self.store.records, datetime.now(timezone.utc)
        names = {sid: (records.get(sid) or {}).get("folderSession") or self.usual_name(offer, self.adapter_of(offer))
                 for sid, offer in offers.items() if by_hooks(offer) and board_offers.is_alive(offer)}
        names.update({sid: entry.get("folderSession") for sid, entry in records.items()
                      if by_hooks(entry) and sid not in offers and self.runs(sid) is None and now - last_active(entry) < BUSY_AWAY})
        return names

    def is_free(self, name, sid, adapter):
        """Whether the session can have the name: no other one works under it, nor may be between two waiters."""
        with self.store.lock:
            self.open_offers()
            return not self.taken_by(name, sid, adapter) and not self.may_come_back(name, sid, adapter)

    def held(self, name, sid):
        """What the session record has of the conversation under this name, or {}."""
        found = ((self.store.records.get(sid) or {}).get("names") or {}).get(name)
        return found if isinstance(found, dict) else {}

    def had_last(self, name):
        """The conversation that has the name, or had it last: the one the person gave it to, or the one that listened under it since."""
        last = str(self.store.claude_ids.get(name) or "")
        given, at = board_offers.given_to(self.project, name)
        return given if given and at >= str(self.held(name, last).get("heard") or "") else last

    def follows(self, sid, before, process=None):
        """Whether the conversation came after that other one in the same process, as /clear begins one. `process`: the one its waiter named."""
        process, earlier = process or self.process_of(sid), self.process_of(before)
        return bool(sid != before and process and process == earlier and board_platform.still_runs(*earlier) and not board_offers.offer_of(self.project, before))

    def is_left(self, name, sid):
        """Whether the session that had the name last is known to have left it to this one: the person closed its tab, its process is gone, or
        this one follows it."""
        last = self.had_last(name)
        return bool(self.held(name, last).get("closed")) or self.runs(last) is False or self.follows(sid, last)

    def taken_by(self, name, sid, adapter):
        """Why the session cannot have the name, or "": another one listens under it, one of an agent without a waiter is open under it, a
        folder was joined under it for a session that still has to hear of it, or the one that was connected as it, or had it last, is
        open, however long it is silent, and its tab was not closed. An agent that names its own sessions works under that name already."""
        words = "another session works as " + name + ": choose another name"
        if any(other != sid and taken == name for other, taken in self.names_by_hooks().items()):
            return words
        with_name = {other: answer for other, answer in board_offers.answers(self.project).items() if isinstance(answer, dict) and answer.get("answer") == "connect" and answer.get("name") == name and not answer.get("over")}
        offers = board_offers.offers(self.project)
        if any(other != sid and self.joining(other, answer, offers) == "joining" for other, answer in with_name.items()):
            return words
        others = (set(with_name) | {str(self.store.claude_ids.get(name) or "")}) - {sid}
        if any((self.runs(other) or board_offers.is_open(self.project, other)) and not self.held(name, other).get("closed") and not self.follows(sid, other) for other in others):
            return name + " is open in another session. Close it, " + ("" if name == self.store.home_session() else "or remove it from the board, ") + "or choose another name"
        if name == getattr(adapter, "SESSION_NAME", None):
            return ""
        return words if name in self.store.waiting_sessions() or name in (self.store.driver.driven_names() if self.store.driver else []) else ""

    def may_come_back(self, name, sid, adapter):
        """(seconds since a waiter of the name was heard, seconds until the name is free, whether its session is busy) while that session
        may be between two waiters, else None. That is asked where its process is not known: see is_left and taken_by."""
        heard = parse_time(self.store.heard().get(name) or "")
        if heard is None or name == getattr(adapter, "SESSION_NAME", None) or self.had_last(name) == sid or self.is_left(name, sid):
            return None
        since, busy = datetime.now(timezone.utc) - heard, name in self.store.busy_sessions()
        left = (BUSY_AWAY if busy else NOT_LISTENING_AFTER) - since
        return (since.total_seconds(), left.total_seconds(), busy) if left > timedelta(0) else None

    # The conversation a name was given to, and the waiters of others.

    def holder(self, name):
        """The conversation the person gave the name to, while its process is known to run, however long it is silent, and its tab is not
        closed. Else None, also when another one listened under the name since."""
        given = board_offers.given_to(self.project, name)[0]
        return given if given and self.had_last(name) == given and self.runs(given) and not self.held(name, given).get("closed") else None

    def refuse_another(self, name, sid, process):
        """Refuses a waiter of another conversation than the one the name was given to, and one that comes under another name than Connect
        gave its conversation, while that is its name still. One without an id is let in as before."""
        self.open_offers()
        own = board_offers.connected_name(self.project, sid) if name and sid else None
        if own and own != name and self.had_last(own) == sid:
            raise NameGiven(409, "The person connected this session as " + own + ". Run this in the background instead: " + board_waker.waiter_command(self.project, own))
        holder = self.holder(name) if name and sid else None
        if holder and holder != sid and not self.follows(sid, holder, process):
            raise NameGiven(409, "The person gave the name " + name + " to another session with Connect on the board, so this session cannot listen under it. "
                            "Do not start this waiter again. On the board's page the person can connect this session under another name.")

    def listens(self, name, sid, process):
        """A waiter of the conversation listens under the name: when it follows the one the name was given to, the name is its own now. That
        the person sent this one away, or removed its tab, is over."""
        self.is_heard(sid, process)
        if board_offers.answer_of(self.project, sid).get("answer") in ("no", "removed"):
            board_offers.write_answer(self.project, sid, {})
        given, at = board_offers.given_to(self.project, name)
        if given and self.follows(sid, given, process):
            board_offers.write_answer(self.project, given, {})
            board_offers.write_answer(self.project, sid, {"answer": "connect", "name": name, "at": at})

    def tab_closed(self, name):
        """The person closed the tab of the name. Returns the conversation that had it. Its answer says so from now on: it is not offered by
        itself any more, and Find lists it with this name. Not where its folder still waits to join, which has a Cancel, nor for an agent
        without a waiter, which works under the name by its hooks."""
        self.open_offers()
        last = self.store.waiter_ids.get(name) or self.had_last(name)
        held, answer = self.held(name, last), board_offers.answer_of(self.project, last)
        if held:
            held["closed"] = stamp(datetime.now(timezone.utc))
            self.write_records()
        session = board_offers.offer_of(self.project, last) or self.store.records.get(last) or {}
        if last and not board_offers.waits_to_join(self.project, last, answer) and not self.adapter_of(session).REPLIES_THROUGH_HOOKS:
            board_offers.write_answer(self.project, last, {"answer": "removed", "name": name, "at": board_offers.now_iso()})
            self.found.pop(last, None)
        return last

    def suggested(self, sid, offer, adapter, joins=False):
        """The name Connect proposes: the one the session had here last, else the one it has by itself (usual_name), while no other session
        works as it. Else the
        session's title, or its agent's or folder's name, with a number when the board has it already, unless the session that had it left
        it (is_left). Where Connect joins the folder the name is the folder's too, so its own name comes first."""
        folder, home = offer.get("folder") or str(self.project), self.store.home_session()
        answer = board_offers.answer_of(self.project, sid)
        last = self.name_of(sid) or (answer.get("name") if answer.get("answer") == "removed" else "")
        if last and not (joins and last == home) and self.is_free(last, sid, adapter):
            return last
        usual = None if joins else self.usual_name(offer, adapter)
        if usual and self.is_free(usual, sid, adapter):
            return usual
        base = board_offers.one_line(offer.get("title"), board_offers.NAME_MAX - 4) or (adapter.NAME if adapter.REPLIES_THROUGH_HOOKS and not joins else Path(folder).name) or "session"
        with self.store.lock:
            taken = {getattr(one, "SESSION_NAME", home) for one in agent.AGENTS.values()} if joins else set()   # such an agent works under its own name elsewhere
            known = set(self.store.tabs()) | {entry["session"] for entry in self.store.areas()} | {doc["data"].get("owner") for doc in self.store.docs["streams"].values()}
            taken |= {home} | {name for name in known if not self.is_left(name, sid)}
        names = [base] + [base + " " + str(number) for number in range(2, 100)]
        return next((name for name in names if name not in taken and self.is_free(name, sid, adapter)), "")

    # The person's presses.

    def press(self, body):
        """{page, sid, answer: connect, cancel or no, name} from the page."""
        if body.get("page") is not True:
            raise Refused(403, "only the person connects a session, on the page")
        sid, answer = body.get("sid"), body.get("answer")
        if answer not in ("connect", "cancel", "no"):
            raise Refused(400, "answer is connect, cancel or no")
        with self.pressing:
            return self.answered(sid, answer, body.get("name"))

    def answered(self, sid, answer, name):
        with self.store.lock:
            offer = board_offers.offer_of(self.project, sid) if isinstance(sid, str) and board_offers.SESSION_ID.fullmatch(sid) else {}
            offer = offer if offer and board_offers.is_alive(offer) else {}
            found = self.found.get(sid) if isinstance(sid, str) else None
            earlier = board_offers.answer_of(self.project, sid) if isinstance(sid, str) else {}
            joining = not offer and self.joining(sid, earlier, board_offers.offers(self.project))
            if not found and not joining and not offer:
                raise Refused(404, "that session is not open any more")
            if answer == "cancel" and not joining:
                raise Refused(409, "it has joined already" if offer or self.name_of(sid) else "there is nothing to cancel any more")
            if answer == "connect" and joining:
                raise Refused(409, "it joins as " + earlier["name"] + " already")
            others = self.others_at_work(sid) if answer == "cancel" else []
            in_a_folder = answer == "cancel" or (answer == "connect" and not offer and found["place"] == "elsewhere")
            if in_a_folder:
                pass
            elif answer == "connect":
                self.connect(sid, offer, name)
            else:
                self.found.pop(sid, None)
                if offer and self.is_pressed(sid, earlier, "here"):   # the press is taken back, and Find lists it still
                    board_offers.write_answer(self.project, sid, {"answer": "removed", "name": earlier["name"], "at": board_offers.now_iso()})
                elif self.name_of(sid):
                    pass  # it lost its waiter: its tab stands for it, and only its line goes
                elif joining:
                    board_offers.write_answer(self.project, sid, {})  # the folder stays joined, and the session can be offered again
                elif offer or not found or found["place"] == "here":
                    board_offers.write_answer(self.project, sid, {"answer": "no", "at": board_offers.now_iso()})
        said = ""
        if in_a_folder:
            said = self.cancel(sid, earlier, others) if answer == "cancel" else self.join(sid, found, name)
            self.place_again()
        with self.store.lock:
            self.store.announce_listening()
        return {"answer": answer, "said": said}

    def name_for(self, sid, name, adapter):
        """The name the person gave the session, as the board keeps it. Refused when it is none, or another session has it."""
        name = board_offers.one_line(name, board_offers.NAME_MAX)
        if not name:
            raise Refused(400, "give the session a name")
        self.open_offers()
        taken = self.taken_by(name, sid, adapter)
        if taken:
            raise Refused(409, taken)
        away = self.may_come_back(name, sid, adapter)
        if away:
            since, left, busy = away
            raise Refused(409, name + " was heard " + time_words(since, math.floor) + " ago" + (", and it has a card that runs or a reply that is still open" if busy else "")
                          + ". If that session is closed, try again in " + time_words(left) + ", or choose another name")
        return name

    def give(self, name, sid, **more):
        """The person gave the name to this session, which answers.json keeps. What Connect said of any other one with the name is over, and
        so is what a closed tab left under it."""
        for other, answer in board_offers.answers(self.project).items():
            if other != sid and board_offers.connected_name(self.project, other) == name:
                board_offers.write_answer(self.project, other, dict(answer, over=True) if board_offers.waits_to_join(self.project, other, answer) else {})
        # The hook knows a press by its time, in whole seconds (`told`). A press within the second of the one it told last would count as that one,
        # and the session would never hear of it.
        at, told = board_offers.now_iso(), board_offers.offer_of(self.project, sid).get("told")
        if told and at <= told:
            at = stamp(parse_time(told) + timedelta(seconds=1))
        board_offers.write_answer(self.project, sid, dict({"answer": "connect", "name": name, "at": at}, **more))
        self.store.end_marks.pop(name, None)
        if self.held(name, sid).get("closed"):
            self.store.records[sid]["names"].pop(name)  # it begins anew: that it was heard before says nothing of this Connect
            self.write_records()

    # Connect in a folder without a board, and back. `pressing` is held, and the store's lock only for what is the store's.

    def join(self, sid, found, name):
        """Joins the folder in which the session was found to this board. The session hears of it after its next turn."""
        with self.store.lock:
            name = self.name_for(sid, name, self.lister())
            if name == self.store.home_session():
                raise Refused(409, name + " is the home session of this board: choose another name")
        now = board_found.place(dict(found), self.project)
        joined = now["place"] == "here" and pointer_as_written(now["folder"], self.project, name)  # under this name, since the look
        if (now["place"] != "elsewhere" and not joined) or now["why"]:
            raise Refused(409, now["why"] or "its folder belongs to a board by now: look again")
        pointer = board_offers.pointer_of(now["folder"])
        joins = dict({key: now.get(key) for key in ("folder", "name", "at", "pid")}, made=not pointer.parent.exists(), joined=bool(joined))
        try:
            if not joined:
                board_offers.write_pointer(now["folder"], self.project, name)
        except FileExistsError:
            raise Refused(409, "its folder has a .claude/board.json by now: look again")
        except OSError as error:
            raise Refused(409, "the board could not write in its folder (" + type(error).__name__ + ")")
        with self.store.lock:
            self.give(name, sid, joins=joins)
        return ""

    def others_at_work(self, sid):
        """[(name, folder)] of the other conversations that work on the board now: open and connected, or listening. An agent without a
        waiter works on it as soon as its hooks do."""
        offers, answers = board_offers.offers(self.project), board_offers.answers(self.project)
        found = [((answers.get(other) or {}).get("name") or offer.get("joined") or self.adapter_of(offer).SHORT_NAME, offer.get("folder")) for other, offer in offers.items()
                 if other != sid and board_offers.is_alive(offer) and (self.adapter_of(offer).REPLIES_THROUGH_HOOKS or self.name_of(other) or (answers.get(other) or {}).get("answer") == "connect")]
        for name in self.store.waiting_sessions():
            record = self.store.records.get(self.store.claude_ids.get(name)) or {}
            held = (record.get("names") or {}).get(name) or {}
            if self.store.claude_ids.get(name) != sid:
                found += [(name, folder) for folder in {record.get("folder"), held.get("folder")} if folder]
        return found

    def cancel(self, sid, answer, others):
        """Takes the pointer back that Connect wrote, and gives what the person must know of it. Refused while another session of
        `others` is on the board by that pointer. One that was there before Connect stays."""
        joins, said = answer["joins"], ""
        if joins.get("joined"):
            with self.store.lock:
                board_offers.write_answer(self.project, sid, {})
            return said
        folder = Path(joins["folder"])
        pointer, words = board_offers.pointer_of(folder), board_found.in_words(folder)
        try:
            for name, place in others:
                at = board_offers.nearest_pointer(place)
                if at and board_offers.same_folder(at, folder):
                    raise Refused(409, name + " works on this board from " + board_found.in_words(place) + ", through the same .claude/board.json. End that session first")
            written = pointer_as_written(folder, self.project, answer["name"])
            if written:
                pointer.unlink()
                if joins["made"] and not any(pointer.parent.iterdir()):
                    pointer.parent.rmdir()
            elif written is False:
                said = "The .claude/board.json in " + words + " was changed since, so it stays."
            elif not folder.is_dir():
                said = "The folder " + words + " is not there any more. If you moved it, its .claude/board.json went along: delete that file to take the folder off this board."
        except OSError as error:
            raise Refused(409, "the board could not take the .claude/board.json in " + words + " away (" + type(error).__name__ + ")")
        with self.store.lock:
            board_offers.write_answer(self.project, sid, {})
            offers = board_offers.offers(self.project)
        for other, offer in offers.items():
            if left_without_a_board(offer):
                board_offers.withdraw(self.project, other)  # a session there that the pointer offered here
        return said

    def place_again(self):
        """After a folder joined or left the board: where each session that was found stands now."""
        with self.store.lock:
            before = dict(self.found)
        after = {sid: board_found.place(dict(found), self.project) for sid, found in before.items()}
        with self.store.lock:
            self.found.update({sid: found for sid, found in after.items() if self.found.get(sid) is before[sid]})

    def connect(self, sid, offer, name):
        if not offer:
            raise Refused(409, "the board cannot reach this session")
        adapter = self.adapter_of(offer)
        name = self.name_for(sid, name, adapter)
        self.give(name, sid)
        if adapter.REPLIES_THROUGH_HOOKS:  # its hooks work under the name from now on (board_hooks.server_of), and nothing wakes it
            if sid in self.store.records:
                self.store.records[sid]["folderSession"] = name
                self.store.keep_records()
            self.store.commit([], restore=False, tabs=[name])

    def look(self):
        """Tells the pages when what they show has changed. The server's timer and a new offer call it."""
        with self.store.lock:
            if self.view() != self.shown:
                self.store.announce_listening()

    def for_page(self):
        """The view as the pages are told it."""
        self.shown = self.view()
        return self.shown

    # Sessions that run already.

    def find(self, body):
        """The sessions on this machine that are on no board, whatever their folder: {found: how many, missed: what could not be looked for}."""
        if body.get("page") is not True:
            raise Refused(403, "only the person looks for running sessions, on the page")
        if body.get("forget") is True:
            with self.store.lock:
                self.found = {}
                self.store.announce_listening()
            return {"found": 0, "missed": []}
        if not self.finding.acquire(blocking=False):
            raise Refused(409, "it is looking already")
        try:
            listed, missed = board_found.look(self.lister(), self.project)
            changed = self.changed_since()
        finally:
            self.finding.release()
        if listed is None:
            raise Refused(502, " ".join(missed))
        with self.store.lock:
            for sid, answer in changed.items():
                if board_offers.answer_of(self.project, sid) == answer:
                    board_offers.write_answer(self.project, sid, {})
            helper = str((self.store.get("meta", "mirror") or {"data": {}})["data"].get("helperId") or "")
            driven = set(self.store.driver.driven_names()) if self.store.driver else set()
            self.found = {sid: entry for sid, entry in ((entry["sid"], entry) for entry in listed) if board_hooks.SESSION_ID.match(sid) and self.standing(sid, board_offers.offer_of(self.project, sid), entry, board_offers.answer_of(self.project, sid)) != "connected"
                          and not (helper and sid.startswith(helper)) and not driven & set((self.store.records.get(sid) or {}).get("names") or {})}
            self.store.announce_listening()
            return {"found": len(self.found), "missed": missed}

    def changed_since(self):
        """{session id: answer} of each session that waits to join a folder whose pointer somebody took away or changed. Of a folder that is
        gone the person hears with Cancel."""
        with self.store.lock:
            waiting = {sid: answer for sid, answer in board_offers.answers(self.project).items() if isinstance(answer, dict) and board_offers.waits_to_join(self.project, sid, answer)}
        changed = {}
        for sid, answer in waiting.items():
            folder = Path(answer["joins"]["folder"])
            with contextlib.suppress(OSError):  # one that cannot be read now is not known to have changed
                if folder.is_dir() and not pointer_as_written(folder, self.project, answer["name"]):
                    changed[sid] = answer
        return changed


def time_words(seconds, rounded=math.ceil):
    """A time in whole seconds below a minute, else in whole minutes: "40 seconds", "1 minute"."""
    whole = max(1, rounded(seconds))
    number, unit = (whole, "second") if whole < 60 else (rounded(seconds / 60), "minute")
    return str(number) + " " + unit + ("" if number == 1 else "s")


def within(folder, above):
    """Whether a folder is the other one or below it, by their paths alone."""
    return isinstance(folder, str) and (folder == above or folder.startswith(above.rstrip(os.sep) + os.sep))


def pointer_as_written(folder, project, name):
    """Whether the folder's pointer is still exactly the one that joined it to this board under the name. None when it has none."""
    try:
        return board_platform.read_text(board_offers.pointer_of(folder)) == board_offers.pointer_text(project, name)
    except FileNotFoundError:
        return None


def left_without_a_board(offer):
    try:
        return board_offers.nearest_board(offer.get("folder") or "")[0] is None
    except OSError:
        return False
