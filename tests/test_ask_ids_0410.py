"""Tests of the readable ids of asks and of the morning digest that waits to be read (river-board 0.41.0): the numbers
the server writes, the upgrade of an old board, two writers at once, board.py's answers, the hub, the digest's Read, and
the page's ids and jumps.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_ask_ids_0410.py
"""

import json
import socket
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_layout_0380
import test_team3_page
import test_work_0400
from test_board import CHROME, CLI, BoardTest, utc_in, wait_until, wake_lines
from test_layout_0380 import card

import board  # noqa: E402  (test_board put the skill's folder on the path)
import board_digest  # noqa: E402
import board_items  # noqa: E402
import board_phone  # noqa: E402
import board_push  # noqa: E402
import board_server  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402
import mirror  # noqa: E402
import river_hub  # noqa: E402

NOW = datetime(2031, 12, 22, 9, 0, tzinfo=timezone.utc)  # far ahead: the store refuses a next run that is past


def item(stream, kind="decision", **extra):
    return dict({"stream": stream, "kind": kind, "askedBy": "claude", "status": "open", "title": "Which?"}, **extra)


class IdTest(unittest.TestCase):
    def test_the_letter_follows_the_kind_and_the_label_the_card(self):
        top, sub = {"id": "a", "no": 72}, {"id": "b", "no": 20, "sub": 10}
        ids = [board_items.ask_id(dict(item("x", kind), n=4), top) for kind in ("decision", "action", "question", "team", "moved")]
        self.assertEqual(ids, ["W72-D4", "W72-A4", "W72-Q4", "W72-4", "W72-4"])
        self.assertEqual(board_items.ask_id({"n": 23}, sub), "W20.10-D23")
        self.assertEqual([board_items.ask_id({"n": 1}, {"id": "c"}), board_items.ask_id({}, top), board_items.ask_id({"n": 1}, None)], ["", "", ""])

    def test_a_lookup_takes_any_letter_and_never_mixes_up_sub_labels(self):
        cards = [{"id": "a", "no": 20, "sub": 1}, {"id": "b", "no": 20, "sub": 10}, {"id": "c", "no": 20}]
        items = [dict(item(stream), id=stream + str(n), n=n) for stream in "abc" for n in (1, 2)]
        found = lambda text: (board_items.find_item(text, cards, items) or {}).get("id")
        self.assertEqual([found(text) for text in ("W20.1-D1", "W20.10-A1", "W20-2", " w20.1-q2 ", "W20.1-D3", "W2-D1", "a1", "W20.1")],
                         ["a1", "b1", "c2", "a2", None, None, None, None])


class NumberTest(BoardTest):
    def number(self, doc_id):
        return self.call("GET", "/api/docs/items/" + doc_id)[1]["data"].get("n")

    def put(self, doc_id, data, op="set"):
        status, answer = self.write({"op": op, "collection": "items", "doc_id": doc_id, "data": data})
        self.assertEqual(status, 200, answer)
        return answer["results"][0]

    def setUp(self):
        super().setUp()
        self.start_server()
        self.write({"op": "set", "collection": "streams", "doc_id": "a", "data": {"no": 1, "title": "A"}},
                   {"op": "set", "collection": "streams", "doc_id": "top", "data": {"no": 2, "title": "Top"}},
                   {"op": "set", "collection": "streams", "doc_id": "b", "data": {"no": 2, "sub": 1, "parent": "top", "title": "B"}})

    def test_one_count_a_card_over_all_kinds_written_by_the_server_only(self):
        self.assertEqual([self.put("i1", item("a", n=99))["ask"], self.put("i2", item("a", "action"))["ask"], self.put("i3", item("b", "question"))["ask"]], ["W1-D1", "W1-A2", "W2.1-Q1"])
        # A client's own number is dropped, a change of kind keeps it, and a whole write over the document too.
        self.assertEqual(self.put("i1", {"kind": "question", "n": 7}, "update")["ask"], "W1-Q1")
        self.assertEqual(self.put("i1", item("a", "action"))["ask"], "W1-A1")
        # A deleted item's number is not given again, nor to the same document written anew.
        self.write({"op": "delete", "collection": "items", "doc_id": "i2"})
        self.assertEqual((self.put("i4", item("a"))["ask"], self.put("i2", item("a"))["ask"]), ("W1-D3", "W1-D4"))
        self.assertEqual(self.write({"op": "set", "collection": "meta", "doc_id": "itemNumbers", "data": {"last": {"a": 1}}})[0], 400)
        self.assertEqual(self.write({"op": "delete", "collection": "meta", "doc_id": "itemNumbers"})[0], 400)

    def test_an_item_put_on_another_card_keeps_its_number_only_when_that_card_never_gave_it(self):
        for n in range(3):
            self.put("a" + str(n), item("a"))
        self.put("b0", item("b"))
        self.assertEqual(self.put("a2", {"stream": "b"}, "update")["ask"], "W2.1-D3")  # b gave 1 only
        self.assertEqual(self.put("a0", {"stream": "b"}, "update")["ask"], "W2.1-D4")  # 1 was b's own
        self.write({"op": "delete", "collection": "items", "doc_id": "a0"})
        self.assertEqual(self.put("a1", {"stream": "b"}, "update")["ask"], "W2.1-D5")  # the counter, not the items there now
        self.assertEqual(self.put("new", item("a"))["ask"], "W1-D4")

    def test_two_writers_at_once_give_each_item_its_own_number(self):
        answers = []

        def hammer(name):
            for n in range(20):
                answers.append(self.put(name + str(n), item("a"))["ask"])
        writers = [threading.Thread(target=hammer, args=(name,)) for name in ("x", "y")]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        self.assertEqual(sorted(answers, key=lambda ask: int(ask[4:])), ["W1-D" + str(n) for n in range(1, 41)])

    def test_the_cards_new_label_is_its_items(self):
        self.put("i0", item("b"))
        self.assertEqual(self.put("i1", item("b"))["ask"], "W2.1-D2")
        self.assertEqual(self.call("POST", "/api/move-under", {"card": "b", "parent": "a"})[0], 200)
        self.assertEqual(self.put("i1", {"title": "Same"}, "update")["ask"], "W1.1-D2")
        self.assertEqual(self.call("POST", "/api/move-out", {"card": "b"})[0], 200)
        self.assertEqual(self.put("i1", {"title": "Again"}, "update")["ask"], "W3-D2")

    def test_commands_answer_with_the_id_and_take_it(self):
        made = self.cli("set", "items", "i1", "--data", json.dumps(item("a", title="Which gate?")))
        self.assertEqual(json.loads(made.stdout)["ask"], "W1-D1", made.stderr)
        self.assertEqual(json.loads(self.cli("get", "items", "W1-D1").stdout)["id"], "i1")
        self.assertEqual(json.loads(self.cli("update", "items", "w1-1", "--data", '{"recommend": "yes"}').stdout)["id"], "i1")
        batch = self.project / "batch.json"
        batch.write_text(json.dumps([{"op": "update", "collection": "items", "doc_id": "W1-D1", "data": {"status": "answered", "choice": "go", "repliedAt": "2026-12-22T09:00:00Z"}},
                                     {"op": "set", "collection": "talk", "doc_id": "t1", "data": {"stream": "a", "who": "claude", "kind": "ask", "item": "W1-D1", "text": "x", "at": "2026-12-22T09:00:00Z"}}]))
        self.assertEqual(self.cli("batch", str(batch)).returncode, 0)
        self.assertEqual(self.call("GET", "/api/docs/talk/t1")[1]["data"]["item"], "i1")
        self.assertIn("W1 A: no state, 0 open, 1 answered (W1-D1) (1 not read yet)", self.cli("status").stdout)
        self.write({"op": "update", "collection": "streams", "doc_id": "a", "data": {"state": "done"}})
        self.assertIn("1 open or answered items (W1-D1).", self.cli("check").stdout)
        # A readable id no item has writes nothing.
        refused = self.cli("update", "items", "W1-D9", "--data", "{}")
        self.assertEqual((refused.returncode, refused.stderr.strip()), (1, "No item W1-D9 on the board."))
        # The waiter's reply line names it.
        waiter = subprocess.run([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(wake_lines(waiter.stdout)[1])["ask"], "W1-D1")

    def test_set_refuses_a_readable_id_since_it_would_replace_that_ask(self):
        self.put("i1", item("a", title="Which gate?"))
        before = self.call("GET", "/api/docs/items/i1")[1]
        refused = self.cli("set", "items", "W1-Q1", "--data", json.dumps(item("a", title="Another")))
        self.assertEqual(refused.returncode, 1)
        self.assertIn("W1-Q1 is the shape of a readable id", refused.stderr)
        # In a batch too, before any of its writes.
        batch = self.project / "batch.json"
        batch.write_text(json.dumps([{"op": "update", "collection": "streams", "doc_id": "a", "data": {"title": "Changed"}},
                                     {"op": "set", "collection": "items", "doc_id": "w1-9", "data": item("a")}]))
        self.assertEqual(self.cli("batch", str(batch)).returncode, 1)
        self.assertEqual((self.call("GET", "/api/docs/items/i1")[1], self.call("GET", "/api/docs/streams/a")[1]["data"]["title"], len(self.call("GET", "/api/docs/items")[1]["docs"])), (before, "A", 1))
        # A document that has the very id, from before 0.41.0, stays writable; a batch deletes by the readable one.
        self.write({"op": "set", "collection": "items", "doc_id": "W9-D1", "data": item("b")})
        self.assertEqual(json.loads(self.cli("set", "items", "W9-D1", "--data", json.dumps(item("b", title="Kept"))).stdout)["ask"], "W2.1-D1")
        batch.write_text(json.dumps([{"op": "delete", "collection": "items", "doc_id": "W1-D1"}]))
        self.assertEqual((self.cli("batch", str(batch)).returncode, self.call("GET", "/api/docs/items/i1")[0]), (0, 404))

    def test_a_waiter_that_leaves_with_events_unread_frees_its_name_at_once(self):
        address = "/events?role=waiter&session=home&token=" + self.info["token"]
        for _ in range(3):
            waiter = socket.create_connection(("127.0.0.1", self.info["port"]), timeout=10)
            waiter.sendall(("GET " + address + " HTTP/1.1\r\nHost: 127.0.0.1:" + str(self.info["port"]) + "\r\n\r\n").encode())
            self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["waiters"] == 1, 5))
            for n in range(3):
                self.put("w" + str(n), item("a"))
            waiter.close()  # with the events in its buffer: a reset, not an orderly end
            self.assertTrue(wait_until(lambda: self.call("GET", "/api/ping")[1]["sessions"] == [], 1.5), "the name stays taken")

    def test_an_old_snapshot_restored_gets_its_numbers(self):
        self.restore_write({"op": "set", "collection": "items", "doc_id": "late", "data": item("a", at="2026-12-02T10:00:00Z")},
                           {"op": "set", "collection": "items", "doc_id": "early", "data": item("a", at="2026-12-01T10:00:00Z")})
        self.assertEqual((self.number("early"), self.number("late")), (1, 2))


class UpgradeTest(BoardTest):
    def store(self):
        return board_server.Store(self.project / ".claude" / "board" / "data", self.project / ".claude" / "board.json")

    def old_board(self, items, talk=()):
        """The files of a board from before 0.41.0, written past the server."""
        streams = [("a", {"no": 1, "title": "A"}), ("gone", {"no": 2, "title": "Gone", "archived": True})]
        for collection, docs in (("streams", streams), ("items", items), ("talk", talk)):
            folder = self.project / ".claude" / "board" / "data" / collection
            folder.mkdir(parents=True, exist_ok=True)
            for doc_id, data in docs:
                (folder / (doc_id + ".json")).write_text(json.dumps({"id": doc_id, "data": data, "version": 3}))

    def test_the_first_start_numbers_each_cards_items_by_when_they_were_made_and_a_second_changes_nothing(self):
        self.old_board([("by-line", item("a")), ("by-at", item("a", at="2026-12-01T10:00:00Z")), ("by-order", item("a", askedBy="you", order=1796119200000)),  # 12-01 10:00 to 11:20
                        ("no-time", item("a", order=2)), ("no-time-1", item("a", order=1)), ("archived", item("gone", "action", repliedAt="2026-12-01T09:00:00Z"))],
                       [("t2", {"item": "by-line", "at": "2026-12-01T09:00:00Z"}), ("t1", {"item": "by-line", "at": "2026-12-01T08:00:00Z"})])
        first = self.store()
        numbers = {doc_id: doc["data"]["n"] for doc_id, doc in first.docs["items"].items()}
        self.assertEqual(sorted((n, doc_id) for doc_id, n in numbers.items() if doc_id != "archived"),
                         [(1, "no-time-1"), (2, "no-time"), (3, "by-line"), (4, "by-at"), (5, "by-order")])
        self.assertEqual((numbers["archived"], first.get("meta", "itemNumbers")["data"]), (1, {"last": {"a": 5, "gone": 1}}))
        files = lambda: {path: path.read_bytes() for path in (self.project / ".claude" / "board" / "data").rglob("*.json")}
        before = files()
        self.store()
        self.assertEqual(files(), before)

    def test_the_later_of_two_items_with_one_number_gets_a_new_one(self):
        """A 0.40.0 server puts an item on another card with its number and all."""
        self.old_board([("late", item("a", at="2026-12-05T10:00:00Z", n=1)), ("early", item("a", at="2026-12-01T10:00:00Z", n=1)), ("two", item("a", at="2026-12-02T10:00:00Z", n=2)),
                        ("other", item("gone", at="2026-12-02T10:00:00Z", n=1))])
        numbers = lambda: {doc_id: doc["data"]["n"] for doc_id, doc in self.store().docs["items"].items()}
        self.assertEqual(numbers(), {"early": 1, "two": 2, "late": 3, "other": 1})
        self.assertEqual(numbers(), {"early": 1, "two": 2, "late": 3, "other": 1})

    def test_items_an_older_server_adds_later_go_after_the_ones_numbered(self):
        self.old_board([("one", item("a", at="2026-12-05T10:00:00Z"))])
        self.store()
        self.old_board([("older", item("a", at="2026-12-01T10:00:00Z"))])
        self.assertEqual({doc_id: doc["data"]["n"] for doc_id, doc in self.store().docs["items"].items()}, {"one": 1, "older": 2})


class ShownElsewhereTest(unittest.TestCase):
    CARD = {"id": "w1", "no": 1, "title": "Gate", "state": "you"}

    def docs(self, *items, meta=()):
        return {"streams": [self.CARD], "items": list(items), "talk": [], "log": [], "reads": [], "pins": [], "meta": list(meta)}

    def test_the_push_the_phone_copy_and_the_digest_name_the_ask(self):
        ask = dict(item("w1", "action"), id="i1", n=4)
        self.assertEqual(board_push.push_text(self.docs(ask), ["i1"]), "W1 needs you: W1-A4 Which?")
        self.assertEqual(mirror.ask_doc(ask, self.CARD)["id"], "W1-A4")
        self.assertNotIn("id", mirror.ask_doc(dict(item("w1"), id="i1"), self.CARD))
        entries = board_digest.waiting_entries([self.CARD], [ask], [], NOW)
        self.assertEqual((entries[0]["reason"], entries[0]["ask"]), ("W1-A4 Which? age unknown", "W1-A4"))

    def test_a_hub_gets_a_decisions_id_only_when_it_lists_the_field_and_no_track_fires_for_it(self):
        taken = dict(item("w1"), id="i1", n=4, choice="go", repliedAt="2026-12-22T09:00:00Z")
        form = board_share.shared_form("w1", self.CARD, [taken], "public")
        self.assertEqual(form["decisions"][0]["id"], "W1-D4")
        old, new = board_share.for_hub(form, {"area"}), board_share.for_hub(form, {"area", "decisionIds"})
        self.assertEqual((old["decisions"][0], new["decisions"][0]["id"]), ({"title": "Which?", "choice": "go", "at": "2026-12-22T09:00:00Z"}, "W1-D4"))
        self.assertIsNone(river_hub.card_problem("w1", old))
        self.assertIsNone(river_hub.card_problem("w1", new))
        self.assertIsNotNone(river_hub.card_problem("w1", dict(new, decisions=[dict(new["decisions"][0], n=4)])))
        # The ids alone are no change of the card: no line in the change log, no match of "any change" or "new decisions".
        self.assertEqual(river_hub.content_hash(old), river_hub.content_hash(new))
        for kind in ("any", "decision"):
            self.assertIsNone(river_hub.match({"kind": kind}, river_hub.track_view(old), river_hub.track_view(new)))
        # The decision log and the overview give it as `ask`.
        entry = {"card": new, "receivedAt": "2026-12-22T09:00:00Z"}
        self.assertEqual(river_hub.decision_log([({"id": "roy"}, "w1", entry)])[0]["ask"], "W1-D4")


class HubUploadTest(test_work_0400.BoardAndHubTest):
    """A board that shares decisions, against the real hub, before and after the hub knows their ids."""
    locals().update({name: None for name in dir(test_work_0400.BoardAndHubTest) if name.startswith("test_")})  # run in their own file

    def test_the_ids_cost_one_upload_of_the_cards_with_decisions(self):
        self.store.write([{"op": "set", "collection": "items", "doc_id": "i1", "data": item("w1", choice="go", repliedAt="2026-12-22T09:00:00Z", status="closed")}])
        puts, real = [], board_team.hub_request

        def counted(hub, token, method, path, body=None, **extra):
            if method == "POST" and (body or {}).get("put"):
                puts.extend(put["id"] for put in body["put"])
            return real(hub, token, method, path, body, **extra)
        with mock.patch.object(board_team, "hub_request", counted):
            with mock.patch.object(river_hub, "DECISION_IDS", "another"):  # a hub that does not list the field
                self.full_sync()
                self.assertEqual((puts, "id" in self.seen(self.mona)["decisions"][0]), (["w1"], False))
                self.full_sync()
                self.assertEqual(puts, ["w1"])
            self.full_sync()
            self.assertEqual((puts, self.seen(self.mona)["decisions"][0]["id"]), (["w1", "w1"], "W1-D1"))
            self.full_sync()
            self.store.write([{"op": "update", "collection": "items", "doc_id": "i1", "data": {"seenAt": "2026-12-22T09:01:00Z"}}])
            self.full_sync()
            self.assertEqual(puts, ["w1", "w1"])


class DigestReadTest(BoardTest):
    """The morning digest's card waits with one button, Read."""

    def setUp(self):
        super().setUp()
        self.start_server()
        self.store_at = lambda: board_server.Store(self.project / ".claude" / "board" / "data", self.project / ".claude" / "board.json")

    def test_read_finishes_the_card_and_wakes_no_waiter(self):
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "d1", "data": {"no": 63, "sub": 1, "title": "Morning digest", "state": "you", "run": {"at": "2026-12-22T07:00:00Z"}}},
                           {"op": "set", "collection": "items", "doc_id": "r1", "data": board_items.read_ask("d1", "2026-12-22T07:00:00Z")})
        waiter = subprocess.Popen([sys.executable, str(CLI), "--project", str(self.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True)
        self.processes.append(waiter)
        self.assertTrue(wait_until(lambda: "home" in self.call("GET", "/api/ping")[1]["sessions"], 10))
        status, answer = self.write({"op": "update", "collection": "items", "doc_id": "r1", "data": {"status": "answered", "choice": "Read", "reply": "", "repliedAt": "2026-12-22T08:00:00Z"}})
        self.assertEqual((status, answer["results"][0]["ask"], len(answer["results"])), (200, "W63.1-A1", 1))
        done = self.call("GET", "/api/docs/streams/d1")[1]["data"]
        self.assertEqual((done["state"], self.call("GET", "/api/docs/items/r1")[1]["data"]["status"], bool(done["readAt"])), ("done", "closed", True))
        with self.assertRaises(subprocess.TimeoutExpired):
            waiter.wait(timeout=3)
        # Known-good control: the same press with words is a reply, and wakes the session.
        self.write({"op": "update", "collection": "items", "doc_id": "r1", "data": {"status": "answered", "choice": "Read", "reply": "And the lab?", "repliedAt": utc_in(5)}})
        self.assertIn("And the lab?", waiter.communicate(timeout=15)[0])

    def test_a_run_lands_waiting_and_finishes_the_one_not_read(self):
        store = self.store_at()
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "by": "server", "paused": False}
        parked = {"no": 63, "title": "Morning digest", "state": "parked", "waitingOn": "the next run", "due": board.iso(NOW), "atDue": "check", "repeat": repeat, "area": "Ops"}
        old = {"no": 63, "sub": 1, "parent": "digest", "title": "Morning digest, 2031-12-20", "state": "done", "run": {"at": "2031-12-20T09:00:00Z"}}
        store.write([{"op": "set", "collection": "streams", "doc_id": "digest", "data": parked}, {"op": "set", "collection": "streams", "doc_id": "old", "data": old}], restore=True)
        [first] = board_digest.run_due(store, NOW)
        card = store.get("streams", first)["data"]
        asks = lambda card_id: [doc["data"] for doc in store.listing("items") if doc["data"]["stream"] == card_id]
        self.assertEqual((card["state"], card["area"], [(ask["title"], ask["kind"], ask["options"], ask["runFindings"], ask["status"], ask["n"]) for ask in asks(first)]),
                         ("you", "Ops", [("Read this digest", "action", ["Read"], True, "open", 1)]))
        [second] = board_digest.run_due(store, NOW + timedelta(days=1))
        self.assertEqual((store.get("streams", first)["data"]["state"], asks(first)[0]["status"], asks(first)[0]["answer"]), ("done", "closed", "Superseded by the digest of 2031-12-23."))
        self.assertEqual((store.get("streams", second)["data"]["state"], store.get("streams", "old")["version"]), ("you", 1))  # the older cards stay as they were
        # Neither digest counts itself or an older one, and none is pushed or keeps the phone reads going.
        self.assertNotIn("Waiting on you", json.dumps(store.get("streams", second)["data"]["blocks"]))
        docs = dict(board_digest.board_docs_of(store), log=[], pins=[])
        read_ask = next(ask["id"] for ask in docs["items"] if ask["stream"] == second)
        self.assertEqual((board_push.push_text(docs, [read_ask]), mirror.has_copied_ask(docs)), ("", False))

    def test_the_phone_copy_of_a_digest_holds_no_teammates_text(self):
        store = self.store_at()
        repeat = {"every": "daily", "at": "09:00", "tz": "UTC", "by": "server", "paused": False}
        moved, words = "2031-12-22T08:30:00Z", "TEAMMATE"
        note = {"noteId": "n", "role": "recipient", "from": {"id": "al", "name": "Al"}}
        put = lambda collection, doc_id, **data: {"op": "set", "collection": collection, "doc_id": doc_id, "data": data}
        store.write([put("streams", "digest", no=63, title="Morning digest", state="parked", waitingOn="the next run", due=board.iso(NOW), atDue="check", repeat=repeat),
                     put("streams", "note", no=5, title=words + " note", state="running", news=words + " news", updatedAt="2031-12-20T08:00:00Z", team=note),
                     put("streams", "waits", no=6, title="My card", state="blocked", blocked="Al's W12 " + words, blockedBy={"member": "al", "card": "w12"}, updatedAt="2031-12-10T08:00:00Z"),
                     put("streams", "mine", no=7, title="My own", state="running", news="Mine moved", updatedAt=moved),
                     put("items", "asked", **item("mine", "team", askedBy="team", title=words + " asks")), put("items", "own", **item("mine", title="My ask")),
                     put("meta", "settings", overviewInDigest=True),
                     put("meta", "overview", request=1, handled=1, saved={"today": {"text": "Al's W12 " + words, "at": "2031-12-22T08:00:00Z", "by": "home", "cards": 3}})], restore=True)
        team = {"memberId": "me", "members": [{"id": "al", "name": "Al"}], "cards": {"al": {"w12": {"card": {"id": "w12", "label": "W12", "title": words, "state": "running"}, "effectiveAt": moved}}}}
        [result] = board_digest.run_due(store, NOW, team=lambda: team)
        self.assertGreaterEqual(json.dumps(store.get("streams", result)["data"]["blocks"]).count(words), 5)  # on the board: overview, news, stalled, ask, Team
        docs, *_ = mirror.wanted_docs(store.data_dir)
        copied = docs["cards/" + board_phone.card_ref(result)]
        shown = json.dumps(copied)
        self.assertEqual((shown.count(words), copied["blocks"][-1], [ask["title"] for ask in copied["asks"]]), (0, {"t": "p", "v": "The team part is on the board."}, ["Read this digest"]))
        for own in ("Mine moved", "My ask"):
            self.assertIn(own, shown)
        # The push names the digest's card, never its text.
        everything = dict(board_digest.board_docs_of(store), log=[], pins=[])
        everything["meta"] = [dict(m, pushKinds={"results": True}) if m["id"] == "settings" else m for m in everything["meta"]]
        read = next(i["id"] for i in everything["items"] if i["stream"] == result)
        self.assertEqual((board_push.push_text(everything, [read]), board_push.card_push_text(everything, [result])), ("", "W63.1 result: Morning digest, 2031-12-22"))
        # An overview saved later goes on the board's card only, and a digest with nothing of the team has no such line.
        store.write([{"op": "update", "collection": "streams", "doc_id": result, "data": {"blocks": [{"t": "p", "v": words, "overview": True}]}}])
        self.assertNotIn(words, json.dumps(mirror.wanted_docs(store.data_dir)[0]["cards/" + board_phone.card_ref(result)]))
        plain = {"parent": "digest", "blocks": [{"t": "p", "v": "x"}], "copyBlocks": [{"t": "p", "v": "x"}]}
        self.assertEqual(mirror.copied_blocks(plain, {"digest"}), [{"t": "p", "v": "x"}])
        self.assertEqual(mirror.copied_blocks({"parent": "digest", "blocks": [{"t": "p", "v": words}]}, {"digest"}), [{"t": "p", "v": "The team part is on the board."}])

    def test_a_read_that_comes_late_from_the_phone_is_recorded_and_wakes_nobody(self):
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "d1", "data": {"no": 63, "sub": 1, "title": "Morning digest", "state": "done"}},
                           {"op": "set", "collection": "items", "doc_id": "r1", "data": dict(board_items.read_ask("d1", "2026-12-22T07:00:00Z"), status="closed", answer="Superseded by the digest of 2026-12-23.")})
        stored = self.call("GET", "/api/docs/items/r1")[1]
        reply = lambda rid, text: {"id": rid, "data": {"item": board_phone.ref("r1"), "rev": "old", "ans": "old", "choice": "A", "text": text}}
        decide = lambda one, ask: board_phone.decide(one, {"items": [ask], "log": [], "streams": []}, {"r1": stored["version"]}, datetime.now(timezone.utc))
        decided = decide(reply("rABCDEFGHJKLM", " "), dict(stored["data"], id="r1"))
        self.assertEqual((decided["outcome"], self.write(*decided["writes"])[0]), ("recorded", 200))
        items = self.call("GET", "/api/docs/items")[1]["docs"]
        self.assertEqual([(doc["id"], doc["data"]["status"], doc["data"]["phoneReplies"]) for doc in items], [("r1", "closed", ["rABCDEFGHJKLM"])])
        self.assertEqual(self.call("GET", "/api/docs/talk")[1]["docs"], [])
        self.assertEqual(decide(reply("rABCDEFGHJKLM", ""), dict(items[0]["data"], id="r1"))["outcome"], "known")
        self.assertEqual(decide(reply("rNPQRSTUVWXYZ", "And the lab?"), dict(items[0]["data"], id="r1"))["outcome"], "late")  # words still reach Claude

    def test_a_read_from_the_phone_finishes_it_too(self):
        self.restore_write({"op": "set", "collection": "streams", "doc_id": "d1", "data": {"no": 63, "sub": 1, "title": "Morning digest", "state": "you"}},
                           {"op": "set", "collection": "items", "doc_id": "r1", "data": board_items.read_ask("d1", "2026-12-22T07:00:00Z")})
        stored = self.call("GET", "/api/docs/items/r1")[1]
        ask = dict(stored["data"], id="r1")
        reply = {"id": "rABCDEFGHJKLM", "data": {"item": board_phone.ref("r1"), "rev": board_phone.rev(ask), "ans": board_phone.ans(ask), "choice": "A", "text": ""}}
        docs = {"items": [ask], "log": [], "streams": []}
        decided = board_phone.decide(reply, docs, {"r1": stored["version"]}, datetime.now(timezone.utc))
        self.assertEqual((decided["outcome"], self.write(*decided["writes"])[0]), ("recorded", 200))
        self.assertEqual((self.call("GET", "/api/docs/items/r1")[1]["data"]["status"], self.call("GET", "/api/docs/streams/d1")[1]["data"]["state"]), ("closed", "done"))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageIdTest(unittest.TestCase):
    probe = test_team3_page.PageChromeTest.probe
    probe_at = test_layout_0380.LayoutChromeTest.probe_at
    probe_in_real_time = test_layout_0380.LayoutChromeTest.probe_in_real_time

    def fixture(self, **extra):
        streams = [card("a", 20, "you", sub=10), card("b", 20, "running", sub=1), card("old", 5, "done", archived=True), card("dig", 63, "you", sub=1, run={"at": "2026-12-22T07:00:00Z"})]
        items = [dict(item("a", title="Which gate?"), id="i1", n=2), dict(item("a", "question", title="My note", askedBy="you", reply="My note", status="closed"), id="i2", n=1),
                 dict(item("old", "action", title="Run it", status="done"), id="i3", n=7), dict(item("b", title="Other", status="closed"), id="i4", n=2),
                 dict(board_items.read_ask("dig", "2026-12-22T07:00:00Z"), id="i5", n=1)]
        talk = [{"id": "t1", "stream": "a", "who": "claude", "kind": "ask", "item": "i1", "text": "The gate waits.", "at": "2026-12-01T09:00:00Z"},
                {"id": "t2", "stream": "a", "who": "you", "kind": "note", "item": "", "text": "My note", "at": "2026-12-01T09:01:00Z"}]
        return dict({"docs": {"streams": streams, "items": items, "talk": talk}}, **extra)

    def test_the_id_stands_before_each_asks_title_and_in_the_chat_and_a_click_copies_it(self):
        result = self.probe(self.fixture(), """
byId("head-a").click(); await wait(50);
const copied = []; Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => copied.push(text) } });
const head = byId("src-a-ii1").querySelector(".item-head");
const result = { head: [...head.children].map(n => n.textContent), tag: head.querySelector(".askid").tagName };
head.querySelector(".askid").click(); await wait(30);
result.copied = copied; result.stillOpen = byId("head-a").getAttribute("aria-expanded");
byId("tab-talk-a").click(); await wait(50);
result.chat = [...byId("talk-a").querySelectorAll(".who")].map(n => (n.querySelector(".askid") || {}).textContent || "");
finish(result);
""")
        self.assertEqual(result["head"][:3], ["decision", "W20.10-D2", "Which gate?"])
        self.assertEqual((result["tag"], result["copied"], result["stillOpen"]), ("BUTTON", ["W20.10-D2"], "true"))
        self.assertEqual(result["chat"], ["W20.10-Q1", "W20.10-D2"])  # newest first; the person's note has its item's id

    JUMPED = """
const jumped = () => ({ marked: [...document.querySelectorAll(".jumpmark")].map(n => n.id), hash: location.hash, tab: (document.querySelector('.stream .tab[aria-selected="true"]') || {}).id,
  visible: [...document.querySelectorAll(".jumpmark")].every(n => { const r = n.getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.top < innerHeight; }) });
"""

    def test_the_address_opens_the_ask_also_on_an_archived_card(self):
        at_load = self.probe(self.fixture(), self.JUMPED + "await wait(400); finish(jumped());", hash="#W20.10-D2")
        # On the real clock: a smooth scroll does not move under virtual time. The page runs in a frame there, whose address
        # starts as about:srcdoc.
        result = self.probe_in_real_time(1280, self.fixture(), self.JUMPED + """
const result = {};
location.hash = "#w5-7"; await wait(700); result.archived = Object.assign(jumped(), { fold: byId("archiveFold").open });
location.hash = "#W20.10-Q1"; await wait(700); result.note = jumped();
location.hash = "#W20.10-D99"; await wait(50); result.none = byId("err").textContent;
finish(result);
""")
        self.assertEqual({key: at_load[key] for key in ("marked", "hash", "tab", "visible")}, {"marked": ["src-a-ii1"], "hash": "", "tab": "tab-needs-a", "visible": True})
        self.assertEqual((result["archived"]["marked"], result["archived"]["fold"], result["archived"]["visible"]), (["src-old-ii3"], True, True))
        self.assertEqual((result["note"]["marked"], result["note"]["visible"]), (["src-a-tt2"], True))  # the person's note: its line in the Chat
        self.assertEqual(result["none"], "No ask W20.10-D99 on this board.")

    def test_the_search_box_finds_an_id_exactly_and_enter_opens_it(self):
        result = self.probe_at(390, self.fixture(), self.JUMPED + """
openSearch(); type(byId("boardSearch"), "W20.1-D2"); await wait(50);
const result = { cards: shown(), link: byId("searchAsk").textContent, hidden: byId("searchAsk").hidden };
key(byId("boardSearch"), "Enter"); await wait(700);
Object.assign(result, jumped(), { box: byId("boardSearch").value, row: byId("searchRow").hidden });
type(byId("boardSearch"), "gate"); await wait(30); result.plain = byId("searchAsk").hidden;
finish(result);
""")
        self.assertEqual((result["cards"], result["link"], result["hidden"]), (["b"], "Enter opens W20.1-D2: Other", False))
        self.assertEqual((result["marked"], result["visible"], result["box"], result["row"], result["plain"]), (["src-b-ii4"], True, "", True, True))

    def test_a_digest_offers_read_alone_and_sends_it(self):
        result = self.probe(self.fixture(), """
byId("head-dig").click(); await wait(50);
// The digest shows first, with the button under it; Needs you has it too.
const result = { opens: [!!byId("tab-updates-dig") && byId("tab-updates-dig").getAttribute("aria-selected"), !!byId("read-i5")] };
byId("tab-needs-dig").click(); await wait(50);
const ask = byId("src-dig-ii5"); Object.assign(result, { buttons: buttons(ask), boxes: ask.querySelectorAll("textarea").length });
byId("read-i5").click(); await wait(50);
finish(result);
""")
        self.assertEqual(result["opens"], ["true", True])
        self.assertEqual((result["buttons"], result["boxes"]), (["W63.1-A1", "Read"], 0))
        sent = [write["data"] for name, writes in result["calls"] if name == "batch" for write in writes if write.get("doc_id") == "i5"]
        self.assertEqual([(s["status"], s["choice"]) for s in sent], [("answered", "Read")])


if __name__ == "__main__":
    unittest.main()
