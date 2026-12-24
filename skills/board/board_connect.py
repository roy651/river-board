"""Connect: the page's strip "New session in this folder", the server's part. The offers come from the agents' hooks
(board_offers.py). The person presses Connect or "Not this one", and in Claude Code the session's background hook
(board_waker.py) does the rest. Nothing is connected without that press: only the page can send it, and it names a session the
board knows of and a name, never a command or a folder.

"Find running sessions" asks the agent which ones run (the adapter's running_sessions), on the press alone, and what it found is
kept in memory until the next press or until the person puts it away."""

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_hooks
import board_offers
import board_platform
from board_cards import Refused
from board_doctor import BUSY_AWAY, NOT_LISTENING_AFTER, last_active, parse_time

LATE_AFTER = timedelta(minutes=2)   # a session that listens by then is connected; later the page says what to type


class Connect:
    """What the page shows of the sessions that are not on the board. Its methods may be called from any thread."""

    def __init__(self, store, project):
        self.store, self.project = store, Path(project)
        self.found = {}         # session id -> what the last "Find running sessions" said of it
        self.offered = set()    # session ids that had an offer: one whose offer is gone is over
        self.shown = None       # what the pages were told last
        self.finding = threading.Lock()

    # What the page shows.

    def view(self):
        """[{sid, agent, title, folder, at, doing, state, name, reached, type, wakes}], the newest first. `state`: "new", "connecting"
        after the press, "late" when the session did not start its waiter in time. `name`: the one Connect proposes, or was given.
        `reached`: Connect reaches the session. `type`: what the person types in it where Connect does not, or did not. `wakes`: false
        for an agent that reads what is written at its next turn only."""
        with self.store.lock:
            if not board_offers.switched_on(self.project):
                return []
            offers, answers = board_offers.offers(self.project), board_offers.answers(self.project)
            self.offered |= set(offers)
            rows = []
            for sid in set(offers) | set(self.found):
                offer, found, answer = offers.get(sid) or {}, self.found.get(sid), answers.get(sid) or {}
                if offer and not board_offers.is_alive(offer):
                    board_offers.withdraw(self.project, sid)
                    offer = {}
                if found and isinstance(found.get("pid"), int) and not board_platform.process_alive(found["pid"]):
                    self.found.pop(sid)
                    found = None
                if not offer and not found:
                    continue
                if self.on_the_board(sid) or (answer.get("answer") == "no" and not found):
                    continue
                if answer.get("answer") == "connect" and self.adapter_of(offer).REPLIES_THROUGH_HOOKS:
                    continue
                rows.append(self.row(sid, offer, found or {}, answer))
        return sorted(rows, key=lambda row: (row["at"], row["sid"]), reverse=True)

    def row(self, sid, offer, found, answer):
        adapter = self.adapter_of(offer)
        pressed = parse_time(answer.get("at") or "") if answer.get("answer") == "connect" else None
        state = "new" if pressed is None else "late" if datetime.now(timezone.utc) - pressed >= LATE_AFTER else "connecting"
        name = answer.get("name") if pressed else self.suggested(sid, offer, adapter)
        if adapter.REPLIES_THROUGH_HOOKS:
            to_type = ""
        elif not offer and answer.get("answer") != "no":
            to_type = "/reload-plugins"  # it runs without the hook, or with one of an older version
        else:
            to_type = adapter.BOARD_COMMAND if name == self.store.home_session() else "Work on the board as " + name
        return {"sid": sid, "agent": adapter.SHORT_NAME, "title": found.get("name") or offer.get("title") or "",
                "folder": self.folder_words(offer.get("folder") or found.get("folder")), "at": offer.get("at") or found.get("at") or "",
                "doing": found.get("doing") or "", "state": state, "name": name, "reached": bool(offer), "type": to_type, "wakes": not adapter.REPLIES_THROUGH_HOOKS}

    def adapter_of(self, offer):
        """The agent of the offer. A session without one was found by the only agent that lists what runs."""
        return agent.AGENTS.get(offer.get("agent")) or self.lister()

    def lister(self):
        return next(adapter for adapter in agent.AGENTS.values() if hasattr(adapter, "running_sessions"))

    def on_the_board(self, sid):
        """Whether a waiter of this conversation listened under a name that no other conversation took after it."""
        names = (self.store.records.get(sid) or {}).get("names") or {}
        return any(self.store.claude_ids.get(name, sid) == sid for name in names)

    def folder_words(self, folder):
        """The folder as the page names it: from the board's folder down, "" for that one itself."""
        try:
            below = Path(folder or self.project).resolve().relative_to(self.project).as_posix()
            return "" if below == "." else below
        except (ValueError, OSError):
            return str(folder)

    # Names.

    def usual_name(self, folder, adapter):
        """The name a session in this folder has by itself: a joined folder's, an agent's own, or the home session's."""
        return board_offers.nearest_board(folder)[1] or getattr(adapter, "SESSION_NAME", None) or self.store.home_session()

    def names_by_hooks(self):
        """{session id: the name it works under} of the open sessions of agents without a waiter (Codex, Bob), which the board knows by
        their hooks alone. One without an offer began before its hooks wrote any: it counts for as long as a busy session may be away."""
        by_hooks = lambda entry: getattr(agent.AGENTS.get(entry.get("agent")), "REPLIES_THROUGH_HOOKS", False)
        offers, records, now = board_offers.offers(self.project), self.store.records, datetime.now(timezone.utc)
        names = {sid: (records.get(sid) or {}).get("folderSession") or self.usual_name(offer.get("folder") or self.project, self.adapter_of(offer))
                 for sid, offer in offers.items() if by_hooks(offer) and board_offers.is_alive(offer)}
        names.update({sid: entry.get("folderSession") for sid, entry in records.items()
                      if by_hooks(entry) and sid not in offers and sid not in self.offered and now - last_active(entry) < BUSY_AWAY})
        return names

    def is_free(self, name, sid, adapter):
        """Whether no other session works under the name now: none listens or did a moment ago, none of an agent without a waiter is open
        under it, no other open one was connected as it, and the conversation that had it last is not open. An agent that names its own
        sessions works under that name already."""
        with self.store.lock:
            if any(other != sid and taken == name for other, taken in self.names_by_hooks().items()):
                return False
        with_name = {other for other, answer in board_offers.answers(self.project).items() if isinstance(answer, dict) and answer.get("name") == name}
        if any(other != sid and board_offers.is_open(self.project, other) for other in with_name | {str(self.store.claude_ids.get(name) or "")}):
            return False
        if name == getattr(adapter, "SESSION_NAME", None):
            return True
        if name in self.store.waiting_sessions() or name in (self.store.driver.driven_names() if self.store.driver else []):
            return False
        heard = parse_time(self.store.heard().get(name) or "")
        return heard is None or datetime.now(timezone.utc) - heard >= (BUSY_AWAY if name in self.store.busy_sessions() else NOT_LISTENING_AFTER)

    def suggested(self, sid, offer, adapter):
        """The name Connect proposes: the one the session has by itself (usual_name), while no other session works as it. Else the
        session's title, or its agent's or folder's name, with a number when the board has it already."""
        folder, home = offer.get("folder") or str(self.project), self.store.home_session()
        usual = self.usual_name(folder, adapter)
        if usual and self.is_free(usual, sid, adapter):
            return usual
        base = board_offers.one_line(offer.get("title"), board_offers.NAME_MAX - 4) or (adapter.NAME if adapter.REPLIES_THROUGH_HOOKS else Path(folder).name) or "session"
        with self.store.lock:
            taken = {home} | set(self.store.tabs()) | {entry["session"] for entry in self.store.areas()} | {doc["data"].get("owner") for doc in self.store.docs["streams"].values()}
        names = [base] + [base + " " + str(number) for number in range(2, 100)]
        return next((name for name in names if name not in taken and self.is_free(name, sid, adapter)), "")

    # The person's presses.

    def press(self, body):
        """{page, sid, answer: connect or no, name} from the page."""
        if body.get("page") is not True:
            raise Refused(403, "only the person connects a session, on the page")
        sid, answer = body.get("sid"), body.get("answer")
        if answer not in ("connect", "no"):
            raise Refused(400, "answer is connect or no")
        with self.store.lock:
            offer = board_offers.offer_of(self.project, sid) if isinstance(sid, str) and board_offers.SESSION_ID.fullmatch(sid) else {}
            if sid not in self.found and not (offer and board_offers.is_alive(offer)):
                raise Refused(404, "that session is not open any more")
            if answer == "no":
                self.found.pop(sid, None)
                board_offers.write_answer(self.project, sid, {"answer": "no", "at": board_offers.now_iso()})
            else:
                self.connect(sid, offer, body.get("name"))
            self.store.announce_listening()
        return {"answer": answer}

    def connect(self, sid, offer, name):
        if not offer:
            raise Refused(409, "the board cannot reach this session")
        name = board_offers.one_line(name, board_offers.NAME_MAX)
        if not name:
            raise Refused(400, "give the session a name")
        adapter = self.adapter_of(offer)
        if not self.is_free(name, sid, adapter):
            raise Refused(409, "another session works as " + name + ": choose another name")
        board_offers.write_answer(self.project, sid, {"answer": "connect", "name": name, "at": board_offers.now_iso()})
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
        """The sessions of the agents that can say which ones run, in this board's folder and below it, that are not on the board."""
        if body.get("page") is not True:
            raise Refused(403, "only the person looks for running sessions, on the page")
        if body.get("forget") is True:
            with self.store.lock:
                self.found = {}
                self.store.announce_listening()
            return {"found": 0}
        if not self.finding.acquire(blocking=False):
            raise Refused(409, "it is looking already")
        try:
            listed = self.lister().running_sessions()
        finally:
            self.finding.release()
        if listed is None:
            raise Refused(502, self.lister().DISPLAY_NAME + " did not say which sessions run")
        with self.store.lock:
            helper = str((self.store.get("meta", "mirror") or {"data": {}})["data"].get("helperId") or "")
            driven = set(self.store.driver.driven_names()) if self.store.driver else set()
            here = {entry["sid"]: entry for entry in listed if board_offers.nearest_board(entry["folder"])[0] == self.project}
            self.found = {sid: entry for sid, entry in here.items() if board_hooks.SESSION_ID.match(sid) and not self.on_the_board(sid)
                          and not (helper and sid.startswith(helper)) and not driven & set((self.store.records.get(sid) or {}).get("names") or {})}
            self.store.announce_listening()
            return {"found": len(self.found)}
