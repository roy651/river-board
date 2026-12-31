"""Tests that all the board says of where a card stands is one thing (0.60.3): the page's groups, the digest, `check`, `status`, the phone's copy and what the
team sees go by one rule (board_items.place). And of what the review of 0.60.3 found on drafts that are the answer to a note.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_one_place_0603.py
"""

import contextlib
import io
import itertools
import json
import os
import re
import subprocess
import unittest
from datetime import datetime, timezone
from unittest import mock

import disc_people
import test_draft_answers_0603
from test_board import CHROME, PAGE, page_function
from test_windows_files_0491 import LinkCase
import board
import board_digest
import board_items
import board_links
import board_share
import mirror
from board_cards import Refused

NOW, SINCE = datetime(2026, 12, 28, 9, tzinfo=timezone.utc), datetime(2026, 12, 27, 9, tzinfo=timezone.utc)
REPLIED, SEEN = "2026-12-28T07:00:00Z", "2026-12-28T07:01:00Z"
ALICE = {"id": "alice", "name": "Alice"}
ANSWERED = {"kind": "decision", "askedBy": "claude", "status": "answered", "choice": "Ship", "repliedAt": REPLIED}
ITEMS = {
    "none": None, "ask": {"kind": "decision", "askedBy": "claude", "status": "open"}, "finished": board_items.finish_ask("c", "Built.", REPLIED),
    "theirs": {"kind": "team", "askedBy": "team", "by": ALICE, "status": "open"}, "wait": {"kind": "team", "askedBy": "team", "status": "waiting", "note": {"to": [ALICE], "status": {}}},
    "sent": ANSWERED, "read": dict(ANSWERED, seenAt=SEEN), "read at once": dict(ANSWERED, seenAt=REPLIED), "changed": dict(ANSWERED, repliedAt="2026-12-28T08:00:00Z", seenAt=SEEN),
    "note": {"kind": "question", "askedBy": "you", "status": "answered", "reply": "Look", "repliedAt": REPLIED, "seenAt": SEEN}, "closed": dict(ANSWERED, seenAt=SEEN, status="closed"),
    "driven": {"kind": "decision", "askedBy": "claude", "status": "open", "drive": {"session": "bob"}}, "own": {"askedBy": "you", "status": "open"},
}


class RuleTest(unittest.TestCase):
    def test_the_page_and_the_server_say_the_same_of_every_card(self):
        cases = []
        for state, (one, first), (other, second), archived, tracks in itertools.product(("you", "running", "blocked", "idle", "parked", "done", "incoming", "claude", None), ITEMS.items(), ITEMS.items(), (False, True), (False, True)):
            if one <= other:
                card = dict({"id": "c", "state": state, "archived": archived}, **({"team": {"track": {"member": "alice"}}} if tracks else {}))
                cases.append((card, [dict(item, id=name, stream="c") for name, item in ((one, first), (other, second)) if item]))
        page = PAGE.read_text(encoding="utf-8")
        script = ("const state = { items: [] };\n" + re.search(r"^const STATE_ORDER = .*$", page, re.MULTILINE).group(0) + "\n"
                  + "\n".join(page_function(name) for name in ("stateKey", "nobodysMove", "movedUp", "parksItself", "followsQuietly", "worksOnReply", "ownPlace", "unseen", "logTime", "isFinishAsk"))
                  + "\nconst facts = (s) => ({ asked: state.items.filter(i => i.stream === s.id && i.askedBy !== 'you') });\n"
                  "const cases = JSON.parse(require('fs').readFileSync(0, 'utf8')); console.log(JSON.stringify(cases.map(([card, items]) => { state.items = items; return ownPlace(card); })));")
        done = subprocess.run(["node", "-e", script], input=json.dumps(cases), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        differ = [(card, [item["id"] for item in items], place, board_items.place(card, items)) for (card, items), place in zip(cases, json.loads(done.stdout)) if place != board_items.place(card, items)]
        self.assertEqual((differ[:3], len(cases) > 3000), ([], True))
        self.assertEqual({board_items.place(card, items) for card, items in cases}, {"you", "running", "blocked", "idle", "parked", "done", "incoming", "following"})

    def said(self, state, *items, **more):
        """What the digest, `check`, `status`, the phone's copy, a teammate's page and a work card say of one card."""
        card = dict({"id": "w13", "no": 13, "title": "Release", "state": state, "updatedAt": REPLIED, "blocks": []}, **more)
        items = [dict(item, id="i" + str(n), stream="w13", n=n) for n, item in enumerate(items, 1)]
        docs = {"streams": [card], "items": items, "talk": [], "reads": [], "meta": [], "log": [], "pins": []}
        digest = [entry["reason"] for section in board_digest.build(docs, NOW, SINCE)["sections"] if section["key"] == "unread" for entry in section["entries"]]
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            board.status(docs, "home", "home")
        return {"digest": digest, "check": [line for line in board.card_findings(card, docs, NOW) if "waits on the person" in line], "status": printed.getvalue(),
                "phone": mirror.place_of(card, items), "team": board_share.shared_form("w13", card, items, "public")["state"], "work card": board_links.state_of("w13", card, items)}

    def test_an_answer_that_is_read_is_nobodys_move_but_the_agents(self):
        for state in ("you", "blocked", "idle"):
            said = self.said(state, ITEMS["read"])
            self.assertEqual({key: said[key] for key in ("digest", "check", "phone", "team", "work card")}, {"digest": ["now running"], "check": [], "phone": "running", "team": "running", "work card": "running"}, state)
            self.assertIn(state + " (shown under Running: a reply is read and not closed), 0 open, 1 answered", said["status"])  # the agent sees what it stored

    def test_the_other_places(self):
        said = self.said("running", ITEMS["ask"])
        self.assertEqual((said["digest"], said["phone"], said["team"], said["work card"]), (["now needs you"], "you", "you", "you"))
        self.assertIn("running (the person's move)", said["status"])
        said = self.said("you", ITEMS["sent"])  # not read yet: it stays where it was
        self.assertEqual((said["digest"], said["phone"], said["team"], len(said["check"])), (["now needs you"], "you", "you", 1))
        said = self.said("idle", ITEMS["wait"])
        self.assertEqual((said["phone"], said["team"], said["work card"]), ("parked", "parked", "parked"))
        self.assertTrue(said["digest"][0].startswith("now parked, waits on "), said["digest"])
        said = self.said("blocked", blocked="Waiting on a run")
        self.assertEqual((said["digest"], said["phone"], said["team"]), (["now blocked: Waiting on a run"], "blocked", "blocked"))
        # What is done is done for the team, or those who follow the card would hear it twice.
        said = self.said("done", ITEMS["read"])
        self.assertEqual((said["phone"], said["team"], said["work card"]), ("running", "done", "done"))

    def test_a_card_whose_agent_works_on_a_reply_does_not_stand_still(self):
        card = {"id": "w1", "no": 1, "title": "Old", "state": "blocked", "blocked": "Waiting on Iris", "updatedAt": "2026-12-01T10:00:00Z"}
        stalled = lambda *items: [entry["reason"] for entry in board_digest.stalled_entries([card], NOW, [dict(item, id="i", stream="w1") for item in items])]
        self.assertEqual((len(stalled()), stalled(ITEMS["read"])), (1, []))


class PressIdTest(LinkCase):
    def setUp(self):
        super().setUp()
        self.link.apply(self.note(4, "n1"))
        self.link.take({"card": "note-n1"})
        self.link.cache["members"] = [{"id": "alice", "name": "Alice"}, {"id": "bob", "name": "Bob"}]

    def draft(self):
        self.store.write([{"op": "set", "collection": "items", "doc_id": "ask", "data": {"stream": "note-n1", "kind": "action", "askedBy": "claude", "title": "Tell Bob", "status": "open", "to": "bob", "blocks": [{"t": "note", "v": "Yes."}]}}])

    def press(self, **body):
        return self.link.send_item(dict({"inTeam": self.link.team_key(), "item": "ask", "how": "board", "to": ["bob"], "text": "Yes.", "waits": False}, **body))

    def sent(self):
        return [entry["body"] for entry in self.read("outbox.json") if entry["path"] in ("/api/reply", "/api/send")]

    def test_a_new_ask_with_the_words_of_one_that_was_deleted_goes_out_too(self):
        for n, body in enumerate(({"answer": True}, {"answer": True}, {}, {}), 1):
            self.draft()
            self.assertEqual(self.press(**body)["sent"]["by"], "board")
            self.assertEqual(len(self.sent()), n)
            self.store.write([{"op": "delete", "collection": "items", "doc_id": "ask"}])
        self.assertEqual(len({body["clientId"] for body in self.sent()}), 4)

    def test_an_answer_and_a_new_note_are_two_presses_for_the_hub(self):
        """The first one may have reached it when the board stopped before it wrote anything down."""
        self.draft()
        ids = []

        def stops(body, with_note=None):
            ids.append(body["clientId"])
            raise Refused(503, "stopped")
        with mock.patch.object(self.link, "send", stops):
            for body in ({"answer": True}, {"answer": True}, {"first": True}):
                self.assertRaises(Refused, self.press, **body)
        self.assertEqual((ids[0] == ids[1], ids[0] == ids[2]), (True, False))

    def test_which_card_goes_on_in_the_conversation_of_its_note(self):
        """Also one that is finished, archived, or whose sender heard that it is done. Not one of a team that was left."""
        change = lambda **data: self.store.write([{"op": "update", "collection": "streams", "doc_id": "note-n1", "data": data}])
        found = lambda card="note-n1": self.link.talks.newest_with(card, ["bob"])
        for data in ({"state": "done"}, {"archived": True}, {"team": {"doneSent": True}}):
            change(**data)
            self.assertEqual(found(), "n1", data)
        self.assertEqual((found("w12"), self.link.talks.newest_with("note-n1", ["bob", "cara"]), self.link.talks.newest_with("note-n1", [])), (None, None, None))
        self.write("team.json", dict(self.read("team.json"), hub="http://127.0.0.1:8"))  # on another team
        change(team={"teamLeft": True})
        self.assertIsNone(found())

    def test_an_answer_nobody_confirmed_says_so_on_the_ask_and_the_card(self):
        self.draft()
        self.press(answer=True)
        self.link.not_confirmed(next(entry for entry in self.read("outbox.json") if entry["path"] == "/api/reply"))
        self.assertTrue(self.store.get("items", "ask")["data"]["sent"]["unsure"])
        self.assertIn("Your answer: it may not have arrived: Bob did not confirm it.", [doc["data"]["text"] for doc in self.store.docs["talk"].values()])


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
@unittest.skipIf(os.name == "nt", "the browser is driven over a pipe")
class RealPageTest(test_draft_answers_0603.ServerTest.__mro__[1]):
    """The button on the page, with a real board and a real team server behind it, a real mouse and real keys."""

    def test_the_press_puts_the_draft_at_the_senders_note(self):
        note, card_id = self.taken()
        self.draft(card_id)
        page = disc_people.Person(self, self.blake, "blake")
        page.run("setView('split'); selectCard('%s');" % card_id)
        page.click("#tab-needs-" + card_id)
        page.until("document.body.textContent.includes('Goes on in your conversation with Alice.')")
        page.click("#noteboard-ask")
        page.until("document.getElementById('movedText').textContent.startsWith('Sent to Alice at ')")
        self.until(lambda: self.wait(note)["status"] == "open")
        self.assertEqual((self.wait(note)["blocks"], self.blake.card(card_id)["state"]), ([{"t": "p", "v": test_draft_answers_0603.DRAFT}], "idle"))

    def test_the_agent_reads_the_answer_and_the_row_moves_whatever_the_mouse_and_the_keys_do(self):
        """The row was pressed, and Shift after it, as somebody does who goes to another window. The pointer still lies in the list."""
        self.write(self.blake, "streams", "b1", no=1, title="Which form?", state="you")
        self.write(self.blake, "streams", "b2", no=2, title="Other", state="running")
        self.write(self.blake, "items", "q", stream="b1", kind="question", askedBy="you", title="Note", reply="Look", status="answered", repliedAt=REPLIED)
        page = disc_people.Person(self, self.blake, "blake")
        page.run("setView('split');")
        page.click("#row-b1")
        page.browser.send("Input.dispatchKeyEvent", page.page, type="keyDown", key="Shift", code="ShiftLeft", windowsVirtualKeyCode=16)
        page.browser.send("Input.dispatchKeyEvent", page.page, type="keyUp", key="Shift", code="ShiftLeft", windowsVirtualKeyCode=16)
        group = "document.getElementById('row-b1').closest('.stategroup').id"
        self.assertEqual(page.run("return " + group), "group-you")
        self.write(self.blake, "items", "q", op="update", seenAt=SEEN)
        page.until(group + " === 'group-running'", 5)
        self.assertEqual(page.run("return [chosenId, document.getElementById('row-b1').getAttribute('aria-current')]"), ["b1", "true"])


del LinkCase  # else unittest finds them here once more


if __name__ == "__main__":
    unittest.main()
