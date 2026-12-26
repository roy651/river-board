"""Connect: the page's strip "New session in this folder", the server's part. The offers come from the agents' hooks
(board_offers.py). The person presses Connect or "Not this one", and in Claude Code the session's background hook
(board_waker.py) does the rest. Nothing is connected without that press: only the page can send it, and it names a session the
board knows of and a name, never a command or a folder.

"Find running sessions" looks for the sessions of the whole machine (board_found.py), on the press alone, and what it found is
kept in memory until the next press or until the person puts it away. Connect for one whose folder has no board joins that folder, with
the pointer that `board.py join` writes. The page names the session only: the folder is the one it was found in. Its hook could not
wait there, so it hears of the press after its next turn. Until then the page shows it as waiting, and Cancel takes the pointer back."""

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import agent
import board_found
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
        """[{sid, agent, title, folder, at, doing, state, name, reached, type, wakes, place, board, why, below, more, terminal}], the
        newest first. `state`: "new", "connecting" after the press, "late" when the session did not start its waiter in time, "joining"
        while its folder is joined and it has not heard of it, "ended" when it ended before that. `name`: the one Connect proposes, or
        was given. `reached`: Connect reaches the session. `type`: what the person types in it where Connect does not, or did not.
        `wakes`: false for an agent that reads what is written at its next turn only. The rest is from board_found.py."""
        with self.store.lock:
            if not board_offers.switched_on(self.project):
                return []
            offers, answers = board_offers.offers(self.project), board_offers.answers(self.project)
            self.offered |= set(offers)
            rows = []
            joining = {sid for sid, answer in answers.items() if isinstance(answer, dict) and board_offers.waits_to_join(self.project, sid, answer)}
            for sid in set(offers) | set(self.found) | joining:
                offer, found, answer = offers.get(sid) or {}, self.found.get(sid), answers.get(sid) or {}
                if offer and not board_offers.is_alive(offer):
                    board_offers.withdraw(self.project, sid)
                    offer = {}
                if found and isinstance(found.get("pid"), int) and not board_platform.process_alive(found["pid"]):
                    self.found.pop(sid)
                    found = None
                if sid in joining and not offer and not self.on_the_board(sid):
                    if self.still_joining(answer, offers.values()):
                        rows.append(self.joining_row(sid, answer))
                        continue
                    board_offers.write_answer(self.project, sid, {})
                    answer = {}
                if not offer and not found:
                    continue
                if self.on_the_board(sid) or (answer.get("answer") == "no" and not found):
                    continue
                if answer.get("answer") == "connect" and self.adapter_of(offer).REPLIES_THROUGH_HOOKS:
                    continue
                rows.append(self.row(sid, offer, found or {}, answer))
        return sorted(rows, key=lambda row: (row["at"], row["sid"]), reverse=True)

    def row(self, sid, offer, found, answer):
        adapter, place = self.adapter_of(offer or found), "here" if offer else found["place"]
        pressed = parse_time(answer.get("at") or "") if answer.get("answer") == "connect" and place == "here" else None
        if pressed and answer.get("joins") and (offer.get("told") == answer["at"] or board_offers.waits_to_join(self.project, sid, answer)):
            pressed = max(pressed, parse_time(offer.get("at") or "") or pressed)  # its hook began to wait only then
        state = "new" if pressed is None else "late" if datetime.now(timezone.utc) - pressed >= LATE_AFTER else "connecting"
        if place in ("other", "program"):
            name = ""
        else:
            name = answer.get("name") if pressed else self.suggested(sid, offer or found, adapter, joins=place == "elsewhere")
        if place != "here":
            to_type = found.get("type") or ""
        elif adapter.REPLIES_THROUGH_HOOKS:
            to_type = ""
        elif not offer and answer.get("answer") != "no":
            to_type = "/reload-plugins"  # it runs without the hook, or with one of an older version
        else:
            to_type = adapter.BOARD_COMMAND if name == self.store.home_session() else "Work on the board as " + name
        return {"sid": sid, "agent": adapter.SHORT_NAME, "title": found.get("name") or offer.get("title") or "",
                "folder": self.folder_words(offer.get("folder") or found.get("folder")), "at": offer.get("at") or found.get("at") or "",
                "doing": found.get("doing") or "", "state": state, "name": name, "reached": bool(offer), "type": to_type, "wakes": not adapter.REPLIES_THROUGH_HOOKS,
                "place": place, **{key: found.get(key) or empty for key, empty in (("board", ""), ("why", ""), ("below", []), ("more", 0), ("terminal", False))}}

    # A session whose folder the page joined, until its hook ran again.

    def still_joining(self, answer, offers):
        """Whether the folder still has the pointer of this press, and the session's window no other conversation that a hook offered."""
        joins = answer["joins"]
        try:
            pointer = board_platform.read_text(board_offers.pointer_of(joins["folder"]))
        except OSError:
            return False
        return pointer == board_offers.pointer_text(self.project, answer["name"]) and not (joins["pid"] is not None and any(offer.get("pid") == joins["pid"] for offer in offers))

    def joining_row(self, sid, answer):
        joins, pressed = answer["joins"], parse_time(answer["at"])
        ended = isinstance(joins["pid"], int) and not board_platform.process_alive(joins["pid"])
        late = datetime.now(timezone.utc) - pressed >= LATE_AFTER
        return dict(self.row(sid, {}, dict(joins, place="elsewhere"), {}), name=answer["name"], state="ended" if ended else "joining", type="/reload-plugins" if late and not ended else "")

    def adapter_of(self, offer):
        """The agent of the offer, or of what was found. What Claude Code lists has none."""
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
            return board_found.in_words(Path(folder).resolve())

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
        under it, no other open one was connected as it, no folder was joined under it for a session that still has to hear of it, and the
        conversation that had it last is not open. An agent that names its own sessions works under that name already."""
        with self.store.lock:
            if any(other != sid and taken == name for other, taken in self.names_by_hooks().items()):
                return False
        with_name = {other: answer for other, answer in board_offers.answers(self.project).items() if isinstance(answer, dict) and answer.get("name") == name}
        if any(other != sid and board_offers.waits_to_join(self.project, other, answer) for other, answer in with_name.items()):
            return False
        if any(other != sid and board_offers.is_open(self.project, other) for other in set(with_name) | {str(self.store.claude_ids.get(name) or "")}):
            return False
        if name == getattr(adapter, "SESSION_NAME", None):
            return True
        if name in self.store.waiting_sessions() or name in (self.store.driver.driven_names() if self.store.driver else []):
            return False
        heard = parse_time(self.store.heard().get(name) or "")
        return heard is None or datetime.now(timezone.utc) - heard >= (BUSY_AWAY if name in self.store.busy_sessions() else NOT_LISTENING_AFTER)

    def suggested(self, sid, offer, adapter, joins=False):
        """The name Connect proposes: the one the session has by itself (usual_name), while no other session works as it. Else the
        session's title, or its agent's or folder's name, with a number when the board has it already. Where Connect joins the folder
        the name is the folder's too, so its own name comes first."""
        folder, home = offer.get("folder") or str(self.project), self.store.home_session()
        usual = None if joins else self.usual_name(folder, adapter)
        if usual and self.is_free(usual, sid, adapter):
            return usual
        base = board_offers.one_line(offer.get("title"), board_offers.NAME_MAX - 4) or (adapter.NAME if adapter.REPLIES_THROUGH_HOOKS else Path(folder).name) or "session"
        with self.store.lock:
            taken = {home} | set(self.store.tabs()) | {entry["session"] for entry in self.store.areas()} | {doc["data"].get("owner") for doc in self.store.docs["streams"].values()}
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
        said = ""
        with self.store.lock:
            offer = board_offers.offer_of(self.project, sid) if isinstance(sid, str) and board_offers.SESSION_ID.fullmatch(sid) else {}
            offer = offer if offer and board_offers.is_alive(offer) else {}
            earlier = board_offers.answer_of(self.project, sid) if isinstance(sid, str) else {}
            joining = bool(earlier) and not offer and not self.on_the_board(sid) and board_offers.waits_to_join(self.project, sid, earlier)
            if not (isinstance(sid, str) and sid in self.found) and not joining and not offer:
                raise Refused(404, "that session is not open any more")
            if answer == "cancel":
                if not joining:
                    raise Refused(409, "it has joined already" if offer or self.on_the_board(sid) else "its folder's .claude/board.json was changed since, so it stays")
                said = self.cancel(sid, earlier)
            elif joining and answer == "connect":
                raise Refused(409, "it joins as " + earlier["name"] + " already")
            elif joining:
                board_offers.write_answer(self.project, sid, {})  # the folder stays joined, and the session can be offered again
            elif answer == "no":
                found = self.found.pop(sid, None)
                if offer or not found or found["place"] == "here":
                    board_offers.write_answer(self.project, sid, {"answer": "no", "at": board_offers.now_iso()})
            elif not offer and self.found[sid]["place"] == "elsewhere":
                self.join(sid, self.found[sid], body.get("name"))
            else:
                self.connect(sid, offer, body.get("name"))
            self.store.announce_listening()
        return {"answer": answer, "said": said}

    def name_for(self, sid, name, adapter):
        """The name the person gave the session, as the board keeps it. Refused when it is none, or another session has it."""
        name = board_offers.one_line(name, board_offers.NAME_MAX)
        if not name:
            raise Refused(400, "give the session a name")
        if not self.is_free(name, sid, adapter):
            raise Refused(409, "another session works as " + name + ": choose another name")
        return name

    def join(self, sid, found, name):
        """Joins the folder in which the session was found to this board. The session hears of it after its next turn."""
        folder = Path(found["folder"])
        name = self.name_for(sid, name, self.lister())
        if name == self.store.home_session():
            raise Refused(409, name + " is the home session of this board: choose another name")
        why = "its folder belongs to a board already: look again" if board_offers.nearest_board(folder)[0] else board_found.why_not_to_join(folder)
        if why:
            raise Refused(409, why)
        made = not board_offers.pointer_of(folder).parent.exists()
        try:
            board_offers.write_pointer(folder, self.project, name)
        except FileExistsError:
            raise Refused(409, "its folder has a .claude/board.json by now: look again")
        except OSError as error:
            raise Refused(409, "the board could not write in its folder (" + type(error).__name__ + ")")
        joins = {key: found.get(key) for key in ("folder", "name", "at", "pid")}
        board_offers.write_answer(self.project, sid, {"answer": "connect", "name": name, "at": board_offers.now_iso(), "joins": dict(joins, made=made)})
        self.place_again()

    def cancel(self, sid, answer):
        """Takes the pointer back that Connect wrote, and says what the person must know of it."""
        joins, said = answer["joins"], ""
        pointer = board_offers.pointer_of(joins["folder"])
        try:
            if board_platform.read_text(pointer) == board_offers.pointer_text(self.project, answer["name"]):
                pointer.unlink()
                if joins["made"] and not any(pointer.parent.iterdir()):
                    pointer.parent.rmdir()
            else:
                said = "The .claude/board.json in " + board_found.in_words(joins["folder"]) + " was changed since, so it stays."
        except FileNotFoundError:
            pass  # somebody took it away already
        except OSError as error:
            raise Refused(409, "the board could not take its .claude/board.json away (" + type(error).__name__ + ")")
        board_offers.write_answer(self.project, sid, {})
        for other, offer in board_offers.offers(self.project).items():
            if board_offers.nearest_board(offer.get("folder") or self.project)[0] is None:
                board_offers.withdraw(self.project, other)  # another session there, which the pointer brought here
        self.place_again()
        return said

    def place_again(self):
        """After a folder joined or left the board: where each session that was found stands now."""
        for found in self.found.values():
            board_found.place(found, self.project)

    def connect(self, sid, offer, name):
        if not offer:
            raise Refused(409, "the board cannot reach this session")
        adapter = self.adapter_of(offer)
        name = self.name_for(sid, name, adapter)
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
        finally:
            self.finding.release()
        if listed is None:
            raise Refused(502, " ".join(missed))
        with self.store.lock:
            helper = str((self.store.get("meta", "mirror") or {"data": {}})["data"].get("helperId") or "")
            driven = set(self.store.driver.driven_names()) if self.store.driver else set()
            self.found = {sid: entry for sid, entry in ((entry["sid"], entry) for entry in listed) if board_hooks.SESSION_ID.match(sid) and not self.on_the_board(sid)
                          and not (helper and sid.startswith(helper)) and not driven & set((self.store.records.get(sid) or {}).get("names") or {})}
            self.store.announce_listening()
            return {"found": len(self.found), "missed": missed}
