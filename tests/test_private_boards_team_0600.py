"""Tests of private boards with real boards and a real team server: every way in which a card gets onto a board, each onto a board of the team and onto a
private one, with a word of its own. A stand-in in front of the server keeps every byte the boards send it. Then who may change the setting, and
an older River Board on the same folder.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_private_boards_team_0600.py
"""

import http.client
import io
import json
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_hub
import test_team
from test_backlog_0590 import BacklogCase
from test_discussions_link_0580 import press

RELEASED = "65181e4"  # river-board 0.59.1, which knows no private board


def on_disk(folder, word):
    """Whether a file there holds the word. The server writes meanwhile: it puts a new file beside the old one and renames it. When one was gone,
    its text can stand in a file that was read before, so all of them are read again."""
    for _ in range(50):
        gone = False
        for path in folder.rglob("*"):
            try:
                if path.is_file() and word in path.read_text(encoding="utf-8", errors="replace"):
                    return True
            except FileNotFoundError:
                gone = True
        if not gone:
            return False
    raise AssertionError("the files in " + str(folder) + " did not come to rest")


class Wire:
    """Hands every connection on to the team's server and keeps what was sent there. While `cut` is set there is no way through."""

    def __init__(self, test, port):
        self.sent, self.cut, self.to, self.open = [], threading.Event(), port, []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        test.addCleanup(self.listener.close)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                near, _ = self.listener.accept()
            except OSError:
                return
            if self.cut.is_set():
                near.close()
                continue
            far = socket.create_connection(("127.0.0.1", self.to))
            kept = bytearray()
            self.open += [near, far]
            self.sent.append(kept)
            for source, target, keep in ((near, far, kept), (far, near, None)):
                threading.Thread(target=self.pump, args=(source, target, keep), daemon=True).start()

    def cuts(self):
        self.cut.set()
        for end in self.open:
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    @staticmethod
    def pump(source, target, keep):
        try:
            while True:
                data = source.recv(65536)
                if keep is not None:
                    keep += data  # before it goes on, so that a card on the server is in here
                if not data:
                    break
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):  # the other thread ends too, and the last one closes both
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                end.close()

    def has(self, word):
        return any(word.encode() in bytes(kept) for kept in list(self.sent))


class PrivateCase(BacklogCase):
    """Alice's home session runs Web shop and Hiring, the session ops runs Servers and docs runs Prices. Hiring is private, and so is the own board of ops."""

    def setUp(self):
        start = test_hub.HubFixture.start

        def behind_the_wire(hub):
            start(hub)
            self.wire = Wire(self, hub.port)
            hub.port = self.wire.port
            return hub
        with mock.patch.object(test_hub.HubFixture, "start", behind_the_wire):
            super().setUp()
        self.boards = {}
        for name, session in (("Web shop", "home"), ("Hiring", "home"), ("Servers", "ops"), ("Prices", "docs")):
            self.boards[name] = self.page("/api/areas", action="add", name=name, session=session)["areas"][-1]["id"]
        self.page("/api/who-sees/set", area=self.boards["Hiring"], private=True)
        self.page("/api/who-sees/set", session="ops", private=True)

    def tearDown(self):
        """The name of the private board is private as well: whatever a test did, it is in nothing that was sent."""
        self.assertEqual((self.wire.has("Hiring"), self.on_server("Hiring")), (False, False))
        super().tearDown()

    def page(self, path, status=200, origin=True, member=None, **body):
        """A press on Alice's page. A browser names the page's address in Origin."""
        member = member or self.alice
        connection = http.client.HTTPConnection("127.0.0.1", member.info["port"], timeout=30)
        headers = {"Content-Type": "application/json", "X-Board-Token": member.info["token"]}
        if origin:
            headers["Origin"] = "http://127.0.0.1:" + str(member.info["port"])
        connection.request("POST", path, body=json.dumps(dict({"page": True}, **body)), headers=headers)
        response = connection.getresponse()
        answer = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, status, answer)
        return answer

    def agent(self, *writes, status=200):
        got, answer = self.alice.call("POST", "/api/write", {"writes": list(writes)})
        self.assertEqual(got, status, answer)

    def set_card(self, card_id, **data):
        self.agent({"op": "set", "collection": "streams", "doc_id": card_id, "data": data})

    def update(self, card_id, **data):
        self.agent({"op": "update", "collection": "streams", "doc_id": card_id, "data": data})

    def cli(self, *args):
        result = self.alice.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def on_server(self, word):
        return on_disk(self.hub.data, word)

    def held_by_server(self, card_id):
        return card_id in self.ledger() and bool(self.ledger()[card_id].get("hash"))

    def ledger(self):
        path = self.alice.board_dir / "team_shared.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def settled(self):
        """All that Alice's board has to send is with the server: a card written last is there, and one written after that, so that the batch of the first is through."""
        for _ in range(2):
            self.last = getattr(self, "last", 0) + 1
            self.update("w12", summary="sentinel%d." % self.last)
            self.until(lambda: self.on_server("sentinel%d." % self.last), 20)

    def tick_of(self, card_id):
        card = self.alice.card(card_id)
        return card.get("private"), card.get("privateBy")


class OnDiskTest(unittest.TestCase):
    def test_a_file_that_goes_while_the_folder_is_read_hides_nothing(self):
        folder = Path(tempfile.mkdtemp(prefix="board-ondisk-"))
        self.addCleanup(shutil.rmtree, folder)
        kept, beside = folder / "alice.json", folder / "alice.json.tmp"
        kept.write_text("old")
        beside.write_text("new")
        read = Path.read_text

        def renamed_meanwhile(path, *args, **more):
            if path == beside:
                beside.replace(kept)
            return read(path, *args, **more)
        with mock.patch.object(Path, "rglob", lambda *_: [path for path in (kept, beside) if path.exists()]), mock.patch.object(Path, "read_text", renamed_meanwhile):
            self.assertTrue(on_disk(folder, "new"))
        self.assertEqual((on_disk(folder, "new"), on_disk(folder, "old")), (True, False))


class WaysTest(PrivateCase):
    # Each way makes the card `card_id` on the board `board` with the word in it.

    def by_the_page(self, board, card_id, word):
        self.page("/api/write", writes=[{"op": "set", "collection": "streams", "doc_id": card_id, "data": {"no": self.number(), "title": word, "area": board}}])

    def by_an_agent(self, board, card_id, word):
        self.set_card(card_id, no=self.number(), title=word, area=board, private=False)

    def by_new_card(self, board, card_id, word):
        self.cli("new-card", card_id, word, "--board", board)

    def under_a_card(self, board, card_id, word):
        """A sub-card, a spin-off and the result of a recurring card: on this board, under a card the team sees."""
        self.cli("new-card", card_id, word, "--board", board, "--parent", "w12")

    def result_of_a_recurring_card(self, board, card_id, word):
        no = self.number()
        self.set_card(card_id + "-r", no=no, title="Every week", area=board, state="parked", atDue="check", due="2099-01-01T08:00:00Z", waitingOn="the next run",
                      repeat={"every": "daily", "at": "08:00", "tz": "Europe/London", "lastSub": 0})
        self.cli("new-card", card_id, word, "--parent", card_id + "-r")

    def from_the_backlog(self, board, card_id, word):
        card = self.put(title="Any title")
        work = self.act(self.alice, "take", card, title=word, text="Start.", give=False, area=board, press=card_id)["work"]
        self.assertEqual(work, card_id)

    def from_a_discussion(self, board, card_id, word):
        self.by_the_page(board, card_id, word)
        self.act(self.alice, "link", self.opened(self.alice, title="Any talk"), work=card_id)

    def moved_on_the_page(self, board, card_id, word):
        self.on_the_other(board, card_id)
        self.page("/api/move-area", card=card_id, area=self.boards[board])
        self.update(card_id, summary=word)

    def moved_with_its_parent(self, board, card_id, word):
        self.on_the_other(board, card_id + "-p")
        self.set_card(card_id, no=self.alice.card(card_id + "-p")["no"], sub=1, parent=card_id + "-p", title="Goes along", area=self.other(board))
        self.settled()
        self.page("/api/move-area", card=card_id + "-p", area=self.boards[board], subs=True)
        self.update(card_id, summary=word)

    def moved_by_an_agent(self, board, card_id, word):
        self.on_the_other(board, card_id)
        self.update(card_id, area=board, summary=word)

    def to_another_session(self, board, card_id, word):
        """The own board of ops is private, that of docs is the team's."""
        self.on_the_other("Hiring", card_id)
        self.page("/api/move-session", card=card_id, session="ops" if board == "Hiring" else "docs")
        self.update(card_id, summary=word)

    def other(self, board):
        """The board a card comes from: one of the team, since a card from a private one stays private."""
        return "Prices" if board == "Web shop" else "Web shop"

    def on_the_other(self, board, card_id):
        self.set_card(card_id, no=self.number(), title="Comes from there", area=self.other(board))
        self.until(lambda: self.held_by_server(card_id), 20)

    def number(self):
        self.numbers = getattr(self, "numbers", 100) + 1
        return self.numbers

    WAYS = (by_the_page, by_an_agent, by_new_card, under_a_card, result_of_a_recurring_card, from_the_backlog, from_a_discussion, moved_on_the_page, moved_with_its_parent, moved_by_an_agent,
            to_another_session)

    MAKES = (by_the_page, by_an_agent, by_new_card, under_a_card, result_of_a_recurring_card, from_the_backlog)

    def test_a_note_that_becomes_a_card(self):
        for board, private in (("Hiring", True), ("Web shop", None)):
            note = self.team(self.blake, "send", to=["alice"], text="Look at the offer.", expects="answer")["note"]
            self.arrived(self.alice, note)
            self.team(self.alice, "take", card="note-" + note, area=self.boards[board])
            self.assertEqual((self.alice.card("note-" + note)["area"], self.tick_of("note-" + note)[0]), (board, private))

    def test_every_way_onto_a_board_of_the_team_and_onto_a_private_one(self):
        made = []
        for number, way in enumerate(self.WAYS):
            for board in ("Web shop", "Hiring"):
                word = "quagga" + ("Open" if board == "Web shop" else "Shut") + "%02d" % number
                card_id = press()
                with self.subTest(way=way.__name__, board=board):
                    way(self, board, card_id, word)
                    made.append((way, board, card_id, word))
                    if way in self.MAKES:  # written once: the tick came in the same batch as the card
                        self.assertEqual(self.alice.docs("streams")[card_id]["version"], 1)
                    self.assertEqual(self.tick_of(card_id)[0] is True, board == "Hiring")
        self.settled()
        for way, board, card_id, word in made:
            with self.subTest(way=way.__name__, board=board, look="the server"):
                if board == "Web shop":
                    self.until(lambda: self.on_server(word) and self.wire.has(word))
                    self.until(lambda: self.held_by_server(card_id))
                else:
                    self.assertEqual((self.on_server(word), self.wire.has(word), self.held_by_server(card_id), self.tick_of(card_id)), (False, False, False, (True, "board")))

    def test_a_move_opens_nothing_and_the_persons_answer_does(self):
        ways = {"page": lambda card: self.page("/api/move-area", card=card, area=self.boards["Web shop"]), "agent": lambda card: self.update(card, area="Web shop", private=False),
                "session": lambda card: self.page("/api/move-session", card=card, session="ops"), "undo": lambda card: self.page("/api/write", writes=[{"op": "update", "collection": "streams", "doc_id": card, "data": {"owner": None, "area": "Web shop"}}])}
        self.page("/api/who-sees/set", session="ops", private=False, seen=self.page("/api/who-sees/ask", session="ops", private=False)["seen"])
        for card, way in ways.items():
            self.set_card("w-" + card, no=self.number(), title="quaggaMove" + card, area="Hiring")
            way("w-" + card)
        self.set_card("w-open", no=self.number(), title="quaggaOpened", area="Hiring")
        asked = self.page("/api/who-sees/ask", card="w-open", area=self.boards["Web shop"])
        self.assertEqual((asked["people"], [card["title"] for card in asked["cards"]], asked["held"]), (["Blake"], ["quaggaOpened"], 0))
        self.page("/api/move-area", 409, card="w-open", area=self.boards["Web shop"], open="something else")
        self.assertEqual(self.alice.card("w-open")["area"], "Hiring")
        self.page("/api/move-area", card="w-open", area=self.boards["Web shop"], open=asked["seen"])
        self.until(lambda: self.on_server("quaggaOpened"))
        self.settled()
        for card in ways:
            with self.subTest(card):
                self.assertEqual((self.tick_of("w-" + card), self.wire.has("quaggaMove" + card)), ((True, None), False))

    def test_a_session_that_writes_a_card_whole_or_clears_its_tick_is_told_that_it_stays(self):
        self.set_card("w1", no=1, title="quaggaWhole", area="Hiring")
        for write in ({"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "quaggaWhole2", "area": "Hiring"}},
                      {"op": "set", "collection": "streams", "doc_id": "w1", "data": {"no": 1, "title": "quaggaWhole3", "area": "Web shop"}},
                      {"op": "update", "collection": "streams", "doc_id": "w1", "data": {"private": False}}):
            status, answer = self.alice.call("POST", "/api/write", {"writes": [write]})
            self.assertEqual((status, len(answer["notes"])), (200, 1))
            self.assertIn("stays private", answer["notes"][0])
        self.settled()
        self.assertEqual((self.tick_of("w1"), self.wire.has("quaggaWhole")), ((True, None), False))

    def test_only_a_press_on_the_page_changes_the_setting(self):
        self.set_card("w1", no=1, title="quaggaPress", area="Hiring")
        hiring = self.boards["Hiring"]
        seen = self.page("/api/who-sees/ask", area=hiring, private=False)["seen"]
        for how in ({"origin": False}, {"page": False}):
            with self.subTest(**how):
                self.page("/api/who-sees/ask", 403, area=hiring, private=False, **how)
                self.page("/api/who-sees/set", 403, area=hiring, private=False, seen=seen, **how)
                self.page("/api/who-sees/set", 403, area=self.boards["Web shop"], private=True, **how)
                self.page("/api/move-area", 403, card="w1", area=self.boards["Web shop"], open=seen, **how)
                self.page("/api/areas", 403, action="add", name="Another", session="home", private=True, **how)
        self.settled()
        self.assertEqual((self.tick_of("w1"), self.wire.has("quaggaPress")), ((True, "board"), False))
        for body in ({"area": "none", "private": True}, {"private": True}, {"session": "", "private": True}):
            self.page("/api/who-sees/set", 404 if "area" in body else 400, **body)
        self.page("/api/who-sees/set", 400, area=hiring)

    def test_the_name_goes_with_nothing_that_a_person_sends_or_the_board_tells(self):
        """Notes and answers from each kind of card on Hiring, an archived one too, a card of the team that waits on one there, and one there that follows a colleague's."""
        self.write(self.blake, "streams", "w5", no=5, title="Blake's offer", state="idle")
        self.set_card("w1", no=1, title="Open there", area="Hiring")
        self.set_card("w2", no=2, title="Archived there", area="Hiring", archived=True)
        self.set_card("w3", no=1, sub=1, parent="w1", title="Under it", area="Web shop")
        note = self.team(self.blake, "send", to=["alice"], text="Look at the offer.", expects="answer")["note"]
        self.arrived(self.alice, note)
        self.team(self.alice, "take", card="note-" + note, area=self.boards["Hiring"])
        for number, card in enumerate(("w1", "w2", "w3", "note-" + note)):
            self.team(self.alice, "send", to=["blake"], text="quaggaNote%d" % number, card=card, expects="answer")
        self.team(self.alice, "reply", card="note-" + note, text="quaggaAnswer")
        for number in range(4):
            self.until(lambda: self.on_server("quaggaNote%d" % number))
        self.until(lambda: self.on_server("quaggaAnswer"))
        got = [doc["data"]["team"] for doc in self.blake.docs("streams").values() if isinstance(doc["data"].get("team"), dict)]
        self.assertEqual([team for team in got if team.get("area")], [])
        self.set_card("w4", no=4, title="Waits", area="Web shop")
        self.assertEqual(self.alice.call("POST", "/api/block", {"card": "w4", "by": "W1"})[0], 200)
        self.until(lambda: any(row["id"] == "w5" for row in self.alice.call("GET", "/api/team/cards?member=blake")[1]["cards"]), 20)
        follows = lambda act, **body: self.assertEqual(self.alice.call("POST", "/api/team/" + act, dict(body, member="blake"))[0], 200)
        follows("track", card="w5", filter={"kind": "any"})
        self.set_card("w6", no=6, title="Waits on a colleague's", area="Hiring")
        follows("blockedby", card="w6", on="w5")
        self.write(self.blake, "streams", "w5", op="update", state="done")
        self.until(lambda: self.alice.card("w6").get("news"))
        self.act(self.alice, "link", self.opened(self.alice, title="Any talk"), work="w1")
        # To the team backlog, which the person says again for a private card: its text goes, its board's name does not.
        self.set_card("w7", no=7, title="quaggaForAll", area="Hiring")
        move = {"work": "w7", "title": "quaggaForAll", "text": "What it is about.", "state": "ready"}
        self.ask_board(self.alice, "toteam", 409, **dict(move, press=press()))
        self.assertFalse(self.wire.has("quaggaForAll"))
        self.ask_board(self.alice, "toteam", **dict(move, press=press(), private=True))
        self.until(lambda: self.on_server("quaggaForAll"))
        self.assertEqual(self.tick_of("w7"), (True, "board"))
        self.settled()

    def test_from_the_team_backlog_and_back_to_it_on_a_private_board(self):
        """A card moved here, a line written on it afterwards, one typed into the person's own backlog, and both given to the team. The team gets what the form showed, and
        nothing else: no words of the card, no tick lost, no name of the board."""
        token = json.loads((self.blake.board_dir / "team.json").read_text())["token"]
        for place in ({"area": "Hiring"}, {"owner": "ops"}):
            with self.subTest(**place):
                card, work = self.put(), press()
                there = self.ask_board(self.alice, "read", card=card)["card"]
                self.act(self.alice, "take", card, title="quaggaMine", text="quaggaFirstWords", give=True, version=there["summary"]["version"], private=False, press=work, **place)
                made = self.alice.docs("streams")[work]
                heard = made["data"]["fromTeam"]["stamp"] != there["stamp"]  # the board heard from the server that the card moved, and wrote its new stamp: a write of its own, sooner or later
                self.assertEqual((self.tick_of(work), made["version"] - heard), ((True, "board"), 1))  # the tick was there from the first write
                self.hub.call("POST", "/api/shared/line", {"card": card, "text": "One more thing.", "names": [], "clientId": press()}, token)
                self.until(lambda: [line["text"] for line in self.alice.card(work)["fromTeam"]["lines"]] == ["One more thing."], 20)
                self.update(work, summary="quaggaSummary", state="idle")
                self.assertEqual(self.tick_of(work), (True, "board"))

                idea = press()
                self.page("/api/ice", action="add", text="quaggaIdea\nquaggaIdeaMore", press=idea, **place)
                self.assertEqual((self.tick_of(idea), self.alice.docs("streams")[idea]["version"]), ((True, "board"), 1))
                self.settled()
                for item in [doc["id"] for doc in self.alice.docs("items").values() if doc["data"].get("stream") == work]:
                    self.write(self.alice, "items", item, op="update", status="closed")
                for given in (work, idea):
                    self.assertFalse(self.wire.has("shown" + given))
                    move = {"work": given, "title": "shown" + given, "text": "What the form showed.", "state": "ready"}
                    self.assertIn("is private now", self.ask_board(self.alice, "toteam", 409, **dict(move, press=press()))["error"])
                    self.ask_board(self.alice, "toteam", **dict(move, press=press(), private=True))
                    self.until(lambda: self.on_server("shown" + given))
                    self.assertEqual((self.alice.card(given)["archived"], self.tick_of(given)), (True, (True, "board")))
                self.settled()
                self.assertEqual((self.wire.has("quagga"), self.on_server("quagga"), self.held_by_server(work), self.held_by_server(idea)), (False,) * 4)

    def test_a_note_that_waits_for_the_server_loses_the_name(self):
        self.page("/api/areas", action="add", name="Quaggamerger", session="home")
        self.wire.cuts()  # before the card: a card of a board that is not private yet goes out with the board's name
        self.set_card("w1", no=1, title="There", area="Quaggamerger")
        self.restarted(self.alice)  # no connection is left
        self.team(self.alice, "send", to=["blake"], text="quaggaWaits", card="w1", expects="answer")
        areas = self.alice.docs("meta")["areas"]["data"]["areas"]
        self.page("/api/who-sees/set", area=areas[-1]["id"], private=True)
        self.wire.cut.clear()
        self.until(lambda: self.on_server("quaggaWaits"), 40)
        self.settled()
        self.assertEqual((self.wire.has("Quaggamerger"), self.on_server("Quaggamerger")), (False, False))

    def test_a_session_that_renames_the_board_and_makes_another_of_the_name(self):
        for body in ({"action": "rename", "id": self.boards["Hiring"], "name": "Hiring 2026"}, {"action": "add", "name": "Hiring", "session": "home"}):
            self.assertEqual(self.alice.call("POST", "/api/areas", body)[0], 200)
        self.cli("new-card", "w2", "quaggaSalaryTalk", "--board", "Hiring")
        self.settled()
        self.assertEqual((self.tick_of("w2"), self.wire.has("quaggaSalaryTalk")), ((True, "board"), False))

    def test_while_the_server_is_away_nobody_is_let_in(self):
        self.set_card("w1", no=1, title="quaggaCut", area="Hiring")
        seen = self.page("/api/who-sees/ask", area=self.boards["Hiring"], private=False)["seen"]
        self.wire.cuts()
        asked = self.page("/api/who-sees/ask", area=self.boards["Hiring"], private=False)
        self.assertIn("does not answer", asked["why"])
        for given in (seen, asked["seen"]):
            self.page("/api/who-sees/set", 409, area=self.boards["Hiring"], private=False, seen=given)
        self.assertEqual(self.tick_of("w1"), (True, "board"))

    def test_a_setting_that_cannot_be_read(self):
        self.set_card("w1", no=1, title="quaggaUnread", area="Hiring")
        self.set_card("w2", no=2, title="Seen before", area="Web shop")
        self.settled()
        self.alice.stop()
        (self.alice.board_dir / "private_boards.json").write_text("{")
        self.alice.start()
        self.until(lambda: self.alice.team_state() == "connected", 30)
        self.set_card("w3", no=3, title="quaggaLater", area="Web shop")
        self.set_card("w4", no=4, title="quaggaPrivateLater", area="Hiring")
        self.team(self.alice, "send", to=["blake"], text="quaggaStillWorks", card="w3", expects="answer")  # the person works on
        self.until(lambda: self.on_server("quaggaStillWorks"))
        self.assertEqual((self.wire.has("quaggaLater"), self.on_server("Seen before"), self.alice.call("GET", "/api/team")[1]["link"]["sharing"]), (False, True, "stopped"))
        self.page("/api/who-sees/go-on", 403, origin=False)
        self.page("/api/who-sees/go-on")
        self.until(lambda: self.on_server("quaggaLater"), 20)
        self.settled()
        self.assertEqual((self.wire.has("quaggaUnread"), self.wire.has("quaggaPrivateLater"), self.on_server("Seen before")), (False, False, True))

    def test_a_new_board_with_the_choice(self):
        areas = self.page("/api/areas", action="add", name="Salaries", session="home", private=True)["areas"]
        self.set_card("w1", no=1, title="quaggaSalary", area="Salaries")
        self.page("/api/areas", action="close", id=areas[-1]["id"])
        self.assertEqual(self.tick_of("w1"), (True, None))
        self.page("/api/areas", action="add", name="Salaries", session="home", private=False)  # the person says it: the team sees new cards
        self.set_card("w2", no=2, title="quaggaPublic", area="Salaries")
        self.settled()
        self.assertEqual((self.wire.has("quaggaSalary"), self.wire.has("quaggaPublic"), self.tick_of("w2")), (False, True, (None, None)))

    def test_made_private_while_the_server_is_away_and_the_board_restarts(self):
        self.set_card("w1", no=1, title="Seen before", area="Web shop")
        self.settled()
        self.assertTrue(self.on_server("Seen before"))
        self.wire.cuts()
        self.page("/api/who-sees/set", area=self.boards["Web shop"], private=True)
        self.update("w1", summary="quaggaAway")
        self.restarted(self.alice)
        self.assertEqual(self.tick_of("w1"), (True, "board"))
        self.wire.cut.clear()
        self.until(lambda: self.alice.team_state() == "connected", 30)
        self.settled()
        self.until(lambda: not self.on_server("Seen before"))
        self.assertFalse(self.wire.has("quaggaAway"))

    def test_the_snapshot_and_restore_commands(self):
        self.set_card("w1", no=1, title="quaggaSnapshot", area="Hiring")
        self.cli("snapshot")
        kept = self.alice.board_dir / "kept.json"
        snapshot = json.loads((self.alice.board_dir / "snapshot.json").read_text())
        for doc in snapshot["collections"]["streams"]:  # as one from before the board was private
            doc["data"].pop("private", None), doc["data"].pop("privateBy", None)
        kept.write_text(json.dumps(snapshot))
        self.alice.stop()
        shutil.rmtree(self.alice.board_dir / "data" / "streams"), shutil.rmtree(self.alice.board_dir / "data" / "items")
        self.alice.start()
        self.cli("restore", str(kept))
        self.team(self.alice, "share", answer="all")
        self.settled()
        self.assertEqual((self.tick_of("w1"), self.wire.has("quaggaSnapshot")), ((True, "board"), False))


class OlderVersionTest(PrivateCase):
    def released(self):
        """The skill's folder as 0.59.1 had it, from this repository's history."""
        old = subprocess.run(["git", "-C", str(test_hub.HUB.parents[2]), "archive", RELEASED, "skills/board", ".claude-plugin"], capture_output=True)
        self.assertEqual(old.returncode, 0, old.stderr)
        folder = Path(tempfile.mkdtemp(prefix="river-board-0591-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with tarfile.open(fileobj=io.BytesIO(old.stdout)) as packed:
            packed.extractall(folder)
        return folder / "skills" / "board" / "board_server.py"

    def test_an_older_version_on_the_same_folder_and_back(self):
        self.set_card("w1", no=1, title="quaggaOne", area="Hiring")
        self.set_card("w2", no=2, title="quaggaTwo", area="Hiring")
        setting = (self.alice.board_dir / "private_boards.json").read_text()
        self.alice.stop()
        with mock.patch.object(test_team, "SERVER", self.released()):
            self.alice.start()
        self.assertEqual(self.alice.call("GET", "/api/ping")[1]["version"], "0.59.1")
        self.until(lambda: self.alice.team_state() == "connected", 30)
        # It changes the boards, and the cards on them.
        self.page("/api/areas", action="add", name="Sales", session="home")
        self.page("/api/areas", action="rename", id=self.boards["Hiring"], name="People")
        self.update("w1", summary="quaggaThree")
        self.page("/api/move-area", card="w2", area=self.boards["Web shop"])
        self.settled()
        self.assertEqual((self.alice.card("w1")["area"], self.tick_of("w1"), self.tick_of("w2")), ("People", (True, "board"), (True, "board")))
        # What it does not know: a new card has no tick there, and the team sees it until the newer version runs again.
        self.set_card("w3", no=3, title="Made by the older one", area="People")
        self.settled()
        self.assertTrue(self.on_server("Made by the older one"))
        self.assertEqual((self.alice.board_dir / "private_boards.json").read_text(), setting)
        self.alice.stop()
        self.alice.start()
        self.assertEqual((self.tick_of("w1"), self.tick_of("w2"), self.tick_of("w3")), ((True, "board"), (True, None), (True, "board")))
        self.until(lambda: self.alice.team_state() == "connected", 30)
        self.settled()
        self.until(lambda: not self.on_server("Made by the older one"))
        for word in ("quaggaOne", "quaggaTwo", "quaggaThree"):
            self.assertEqual((self.wire.has(word), self.on_server(word)), (False, False))


if __name__ == "__main__":
    unittest.main()
