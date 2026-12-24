"""Tests of what a change of team does to the notes a session drafted for several people, to a card on ice and to the copy for the
phone (0.48.0). Real boards on one hub that holds two teams, whose people have the same ids, and the whole page in headless Chrome.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_team_change_0480.py
"""

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import test_notes_send
import test_page_0430
import test_phone_helper
import test_team3_page
import test_teams_board
from test_board import CHROME, SKILL
from test_hub import wait_until
from test_layout_0380 import card
from test_page_0430 import item

sys.path.insert(0, str(SKILL))
import board_notes  # noqa: E402
import mirror  # noqa: E402

NEXT_DAN = "Dan of the next team"


class TeamChangeTest(test_teams_board.BoardsTest):
    """Alice, Dan and Cara on the first team. The next team is Mia's, with another Dan."""

    next_team, got = test_teams_board.LeaveTest.next_team, test_teams_board.LeaveTest.got

    def setUp(self):
        super().setUp()
        self.dan, self.cara = self.join(self.board("Dan")), self.join(self.board("Cara"))
        self.team(self.alice, lambda answer: len(answer["members"] or []) == 3)
        self.write(self.alice, "w1", no=1, title="Release", state="you")
        self.key = self.link_key()

    def link_key(self):
        return self.ok(self.alice, "GET", "/api/team")["link"]["key"]

    def draft(self, item_id, *blocks, **more):
        data = dict({"stream": "w1", "kind": "action", "askedBy": "claude", "title": "Send this", "status": "open", "order": 1, "options": [], "blocks": list(blocks)}, **more)
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "set", "collection": "items", "doc_id": item_id, "data": data}]})

    def change_item(self, item_id, **fields):
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "items", "doc_id": item_id, "data": fields}]})

    def item(self, item_id):
        return self.alice.docs("items")[item_id]["data"]

    def press(self, item_id, **body):
        return self.alice.call("POST", "/api/team/send-item", dict({"item": item_id, "how": "board", "waits": False}, **body))

    def test_a_draft_for_several_loses_every_receiver(self):
        note = lambda text, **more: dict({"t": "note", "v": text}, **more)
        self.draft("list", note("One"), to=["dan", "cara"])
        self.draft("all", note("One"), to="all")
        self.draft("each", {"t": "h", "v": "Two notes"}, note("One", to="dan"), note("Two", to=["cara", "Mia"]))
        self.draft("stranger", note("One"), to="Mia")
        self.assertEqual({name: self.item(name)["toTeam"] for name in ("list", "all", "each", "stranger")}, dict.fromkeys(("list", "all", "each", "stranger"), self.key))
        other_dan, change = self.next_team()
        change()
        said = lambda words: {"t": "p", "v": words}
        self.assertEqual(self.item("list")["blocks"], [said("This note was for Dan, Cara of Team, a team you have left."), note("One")])
        self.assertEqual(self.item("all")["blocks"], [said("This note was for everyone of Team, a team you have left."), note("One")])
        self.assertEqual(self.item("each")["blocks"], [{"t": "h", "v": "Two notes"}, said("This note was for Dan of Team, a team you have left."), note("One"),
                                                       said("This note was for Cara of Team, a team you have left, and for Mia."), note("Two")])
        self.assertEqual(self.item("stranger")["blocks"], [said("This note was for Mia. You have left Team since."), note("One")])
        self.assertEqual([(self.item(name)["to"], self.item(name)["toTeam"]) for name in ("list", "all", "each", "stranger")], [(None, None)] * 4)
        # A page that still shows the old draft sends nothing. Once the person ticks somebody of this team, it goes.
        self.assertEqual(self.press("list", to=["dan"], draft={"v": "One", "to": ["dan", "cara"]}), (409, {"error": "Claude changed this note, look at it again"}))
        self.assertEqual(self.press("list", to=["dan"], text=NEXT_DAN, draft={"v": "One", "to": None}, inTeam=self.link_key())[0], 200)
        self.assertTrue(wait_until(lambda: self.got(other_dan), 10))
        self.assertEqual((self.got(other_dan), self.got(self.dan)), (["From Alice: " + NEXT_DAN], []))

    def test_a_note_that_went_out_does_not_come_back_as_a_draft(self):
        self.draft("two", {"t": "note", "v": "First"}, {"t": "note", "v": "Second"}, to="dan", options=["Ship", "Wait"])
        status, first = self.press("two", to=["dan"], draft={"v": "First", "to": "dan"}, inTeam=self.key)
        self.assertEqual((status, first["open"]), (200, True))
        self.assertTrue(wait_until(lambda: self.got(self.dan), 10))
        other_dan, change = self.next_team()
        change()
        self.assertEqual([(draft["v"], draft["to"], bool(draft["sent"])) for draft in board_notes.drafts_of(self.item("two"))], [("First", "dan", True), ("Second", None, False)])
        again = self.press("two", to=["dan"], draft={"v": "First", "to": "dan"}, inTeam=self.link_key())[1]
        self.assertEqual((again.get("again"), again["sent"]["noteId"]), (True, first["sent"]["noteId"]))
        time.sleep(1)
        self.assertEqual(self.got(other_dan), [])

    def test_a_draft_from_before_the_join_goes_only_to_who_is_ticked(self):
        other_dan, _ = self.next_team()
        self.ok(self.alice, "POST", "/api/team/leave", {})
        self.draft("before", {"t": "note", "v": "One"}, to=["dan"])
        self.assertEqual(self.item("before")["toTeam"], "")
        self.join(self.alice, link=self.ok(self.mia, "POST", "/api/team/invite", {"name": "Alice"})["link"])
        self.team(self.alice, lambda answer: any(member["id"] == "dan" for member in answer["members"] or []))
        # An older page ticks by the ids of the draft, and says no team.
        refused = (409, {"error": "this note was written for a person of another team, not for Dan here: it was not sent"})
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}), refused)
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}, inTeam=self.key)[0], 409)  # ticked in the team before
        self.assertEqual((self.item("before")["status"], self.got(other_dan)), ("open", []))
        self.assertEqual(self.press("before", to=["dan"], draft={"v": "One", "to": ["dan"]}, inTeam=self.link_key())[0], 200)
        self.assertTrue(wait_until(lambda: self.got(other_dan), 10))

    def test_ticks_made_in_the_team_before_reach_nobody(self):
        """A draft that names nobody is not changed by the leave: only the page knows in which team the person ticked."""
        self.draft("open", {"t": "note", "v": "One"})
        other_dan, change = self.next_team()
        change()
        status, answer = self.press("open", to=["dan"], draft={"v": "One", "to": None}, inTeam=self.key)
        self.assertEqual((status, "begun in another team" in answer["error"], self.item("open")["status"], self.got(other_dan)), (409, True, "open", []))

    def test_a_write_that_leaves_an_old_receiver_leaves_the_team(self):
        self.draft("mixed", {"t": "note", "v": "One", "to": "dan"}, {"t": "note", "v": "Two"}, status="closed")
        _, change = self.next_team()
        change()
        self.change_item("mixed", status="open", to="mia")  # opened again for Mia, and the first note still names the Dan of before
        self.assertEqual(self.item("mixed")["toTeam"], self.key)
        self.assertEqual(self.press("mixed", to=["dan"], draft={"v": "One", "to": "dan"})[0], 409)
        self.change_item("mixed", blocks=[{"t": "note", "v": "One", "to": "mia"}])
        self.assertEqual(self.item("mixed")["toTeam"], self.key)  # the ask's own `to` is of before for all the server knows
        self.change_item("mixed", to=None, blocks=[{"t": "note", "v": "One", "to": "mia"}])
        self.assertEqual(self.item("mixed")["toTeam"], self.link_key())
        self.draft("plain", {"t": "p", "v": "No note"})
        self.assertNotIn("toTeam", self.item("plain"))

    def test_an_ask_whose_note_never_left_is_open_again(self):
        self.draft("ask", {"t": "note", "v": "One"}, to=["dan", "cara"])
        self.hub.stop()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "retrying", 15))
        sent = self.press("ask", to=["dan", "cara"], waits=True, draft={"v": "One", "to": ["dan", "cara"]}, inTeam=self.key)[1]["sent"]
        self.assertEqual(self.item("ask")["status"], "closed")
        self.assertIn("pending", self.ok(self.alice, "POST", "/api/team/leave", {}))
        ask, track = self.item("ask"), self.alice.card("track-" + sent["noteId"])
        self.assertEqual((ask["status"], ask["sent"], ask["sentNotes"]), ("open", None, []))
        self.assertEqual((track["state"], track["archived"], track["summary"]), ("done", True, "Not sent: the hub did not take it before you left Team"))
        self.assertIn("Not delivered: the hub did not take it before you left Team", self.lines(self.alice, "w1"))
        self.hub.restart()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "not joined", 40))
        self.assertEqual(self.item("ask")["blocks"][0]["v"], "This note was for Dan, Cara of Team, a team you have left.")
        self.assertEqual((self.got(self.dan), self.got(self.cara)), ([], []))

    def test_a_card_on_ice_with_an_earlier_tick_is_asked_about(self):
        self.write(self.alice, "p1", no=21, title="Only for the first team", state="idle", private=False)
        self.ok(self.alice, "POST", "/api/ice", {"action": "put", "card": "p1"})
        _, change = self.next_team()
        self.ok(self.mia, "POST", "/api/team/visibility", {"visibility": "private"})
        change()
        link = self.ok(self.alice, "GET", "/api/team")["link"]
        self.assertEqual((link["ask"], link["ticked"]), ("ticked", 1))
        self.ok(self.alice, "POST", "/api/reopen", {"card": "p1"})
        time.sleep(2)  # the quiet time of the tests is half a second
        self.assertEqual(self.mia.call("GET", "/api/team/card?member=alice&id=p1")[0], 404)
        self.ok(self.alice, "POST", "/api/team/share", {"answer": "new-only"})
        self.assertEqual((self.alice.card("p1")["private"], self.alice.card("p1")["archived"]), (True, False))

    # "Mark this card done" (board_close.py) on cards that have to do with a team.

    def close(self, card_id, **body):
        return self.alice.call("POST", "/api/close", dict({"card": card_id, "page": True}, **body))

    def test_a_card_closed_over_a_note_that_never_left_comes_back(self):
        self.draft("ask", {"t": "note", "v": "One"}, to="dan")
        self.draft("later", {"t": "note", "v": "Two"}, to="dan")
        self.write(self.alice, "w2", no=2, title="Deploy", state="you")
        self.draft("followed", {"t": "note", "v": "Three"}, to="dan", stream="w2")
        self.hub.stop()
        self.assertTrue(wait_until(lambda: self.alice.team_state() == "retrying", 15))
        self.assertEqual(self.press("ask", to=["dan"], draft={"v": "One", "to": "dan"}, inTeam=self.key)[0], 200)
        self.assertEqual(self.press("followed", to=["dan"], draft={"v": "Three", "to": "dan"}, inTeam=self.key, waits=True)[0], 200)
        self.assertEqual(self.close("w2")[0], 200)
        asks = self.close("w1")[1]["asks"]
        self.assertEqual(asks, ["1 question is open on it, and it closes with it."])
        self.assertEqual(self.close("w1", sure=asks)[0], 200)
        self.assertEqual(self.press("later", to=["dan"], draft={"v": "Two", "to": "dan"}, inTeam=self.key), (409, {"error": "this ask holds no note to send any more"}))
        self.ok(self.alice, "POST", "/api/write", {"writes": [{"op": "update", "collection": "streams", "doc_id": "w1", "data": {"archived": True}}]})
        self.assertIn("pending", self.ok(self.alice, "POST", "/api/team/leave", {}))
        card = self.alice.card("w1")
        self.assertEqual((self.item("ask")["status"], self.item("later")["status"]), ("open", "closed"))
        self.assertEqual((card["state"], card["archived"], card["doneBy"], card["doneAt"]), ("you", False, None, None))
        self.assertEqual((self.item("followed")["status"], self.alice.card("w2")["state"]), ("open", "you"))

    def test_a_closed_card_waits_on_nobody_of_the_team_before(self):
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="running")
        self.ok(self.dan, "POST", "/api/team/share", {"answer": "all"})
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 25))
        for card_id, no in (("w5", 5), ("w6", 6)):
            self.write(self.alice, card_id, no=no, title="Waits on Dan", state="idle")
            self.ok(self.alice, "POST", "/api/team/blockedby", {"card": card_id, "member": "dan", "on": "w3"})
        self.assertEqual(self.close("w5"), (200, {"card": "w5", "stay": []}))
        _, change = self.next_team()
        change()
        self.assertEqual((self.alice.card("w5")["state"], self.alice.card("w5").get("blockedBy"), "reply-left-w5" in self.alice.docs("items")), ("done", None, False))
        # The other says whom it waited on, and closes with that.
        self.assertEqual((self.alice.card("w6")["state"], self.item("reply-left-w6")["status"]), ("you", "open"))
        self.assertEqual(self.close("w6", sure=self.close("w6")[1]["asks"])[0], 200)
        self.assertEqual((self.alice.card("w6")["state"], self.item("reply-left-w6")["status"]), ("done", "closed"))

    def test_cards_of_a_team_left_end_in_their_own_way(self):
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="running")
        self.ok(self.dan, "POST", "/api/team/share", {"answer": "all"})
        self.assertTrue(wait_until(lambda: self.alice.call("GET", "/api/team/card?member=dan&id=w3")[0] == 200, 25))
        track = self.ok(self.alice, "POST", "/api/team/track", {"member": "dan", "card": "w3", "filter": {"kind": "any"}})["card"]
        note = "note-" + self.ok(self.dan, "POST", "/api/team/send", {"to": ["alice"], "text": "Please look"})["note"]
        self.assertTrue(wait_until(lambda: note in self.alice.docs("streams"), 15))
        self.ok(self.alice, "POST", "/api/team/take", {"card": note})
        self.write(self.dan, "w3", no=3, title="Dan's gate", state="blocked", blocked="A change nobody read")
        self.assertTrue(wait_until(lambda: self.item(track)["status"] == "open" if track in self.alice.docs("items") else False, 25))
        _, change = self.next_team()
        change()
        self.assertEqual(self.close(note)[0], 409)
        self.assertIn("is a teammate's note: its own Done asks what to tell them", self.close(note)[1]["error"])
        self.assertIn("it ends with Stop tracking or Got it", self.close(track)[1]["error"])
        for card_id in (note, track):
            self.ok(self.alice, "POST", "/api/team/done", {"card": card_id})
        self.assertEqual([self.alice.card(card_id)["state"] for card_id in (note, track)], ["done", "done"])


class PhoneCopyTest(unittest.TestCase):
    def test_the_boards_token_for_the_team_is_not_copied(self):
        """A token of one team of several is `<secret>.<team id>`. No pattern finds the bare one, so the copy has to know it."""
        secret = "abcdefgh" * 4
        folder = Path(tempfile.mkdtemp(prefix="board-phone-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        for path, content in (("server.json", {"port": 1, "token": "x" * 20}), ("team.json", {"hub": "http://hub:8790", "token": secret + ".platform"}),
                              ("data/streams/w1.json", {"id": "w1", "version": 1, "data": {"no": 1, "title": "Card", "state": "you", "news": "It is " + secret + ".platform\nLast line.", "next": "Or " + secret}})):
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(json.dumps(content))
        ops, _, _ = mirror.plan(folder / "data", {}, test_phone_helper.PUSH)
        [copied] = [op["data"] for op in ops if op["path"].startswith("cards/")]
        self.assertEqual((copied["news"], copied["next"]), (mirror.LEFT_OUT + "\nLast line.", mirror.LEFT_OUT))


@unittest.skipUnless(CHROME, "needs Chrome to run the whole page")
class PageTest(unittest.TestCase):
    probe, team, board, held = test_team3_page.PageChromeTest.probe, test_team3_page.PageChromeTest.team, test_page_0430.PageTest.board, test_notes_send.PageTest.held
    LOOK = test_notes_send.PageTest.LOOK + """
const joins = (key, change) => { change(); window.board.team.info = async () => Object.assign({}, team, { link: Object.assign({}, team.link, { key, joinedAt: "2026-12-2" + key.length + "T10:00:00Z" }) }); return loadTeam(); };
const says = (id, words) => ask(id).textContent.includes(words), CHANGED = "Claude changed this note, look at it again";
"""

    def fixture(self, *items):
        fixture = self.board([card("w1", 1, "you")], items)
        fixture["team"]["link"]["key"] = "team-a"
        return fixture

    def test_ticks_go_and_words_stay_when_the_team_changes(self):
        named, open_to = self.held("named", to="alice", toTeam="team-a"), self.held("nobody", n=2)
        result = self.probe(self.fixture(named, open_to), self.LOOK + """
const result = {};
byId("to-named-cara").click(); type(byId("note-named"), "My own words"); byId("to-nobody-alice").click(); result.before = [box("named")[0], box("nobody")[0]];
keepDrafts(); for (const id of ["named", "nobody"]) delete drafts[id]; readDrafts(); render(); result.reload = [box("named")[0], box("nobody")[0]];
await joins("team-bb", () => Object.assign(state.items.find(i => i.id === "named"), { to: null, toTeam: null, blocks: [{ t: "p", v: "This note was for Alice of Core, a team you have left." }, { t: "note", v: state.items[0].blocks[1].v }] }));
result.after = [box("named"), box("nobody")]; result.words = byId("note-named").value; result.changed = [says("named", CHANGED), says("nobody", CHANGED)];
byId("to-named-cara").click(); byId("noteboard-named").click(); await wait(50);
finish(Object.assign(result, { sends }));""")
        self.assertEqual((result["before"], result["reload"]), ([["Alice", "Cara"], ["Alice"]], [["Alice", "Cara"], ["Alice"]]))
        self.assertEqual((result["after"], result["words"], result["changed"]), ([[[], True, False], [[], True, False]], "My own words", [False, False]))
        [sent] = result["sends"]
        self.assertEqual((sent["to"], sent["text"], sent["inTeam"]), (["cara"], "My own words", "team-bb"))

    def test_ticks_kept_by_a_page_that_was_closed_during_the_change_go(self):
        result = self.probe(self.fixture(self.held("nobody")), self.LOOK + """
byId("to-nobody-alice").click(); const before = box("nobody")[0]; keepDrafts(); delete drafts.nobody;
await joins("team-bb", () => {}); readDrafts(); render(); finish({ before, after: box("nobody") });""")
        self.assertEqual((result["before"], result["after"]), (["Alice"], [[], True, False]))

    def test_a_session_that_changed_the_text_too_is_named(self):
        result = self.probe(self.fixture(self.held("q", to="alice", toTeam="team-a")), self.LOOK + """
byId("to-q-cara").click(); await joins("team-bb", () => Object.assign(state.items[0], { to: "cara", toTeam: "team-bb", blocks: [{ t: "note", v: "Other words" }] }));
finish({ box: box("q"), changed: says("q", CHANGED) });""")
        self.assertEqual((result["box"], result["changed"]), ([["Cara"], False, False], True))

    def test_a_draft_of_another_team_ticks_nobody_and_says_so(self):
        items = [self.held("list", to=["alice", "Mia"], toTeam="team-z"), self.held("all", n=2, to="all", toTeam=""), self.held("here", n=3, to="alice", toTeam="team-a"), self.held("old", n=4, to="alice")]
        result = self.probe(self.fixture(*items), self.LOOK + """
const result = { boxes: Object.fromEntries(state.items.map(i => [i.id, box(i.id)])) }, line = (id) => (ask(id).textContent.match(/This note was written for .*? here\\./) || [""])[0];
result.lines = state.items.map(i => line(i.id)); result.strange = says("list", "is not on the team");
byId("to-list-alice").click(); result.ticked = box("list")[0]; byId("noteboard-list").click(); await wait(50); finish(Object.assign(result, { sends }));""")
        self.assertEqual(result["boxes"], {"list": [[], True, False], "all": [[], True, False], "here": [["Alice"], False, False], "old": [["Alice"], False, False]})
        self.assertEqual(result["lines"], ["This note was written for alice, Mia, but not in this team. Tick who gets it here.", "This note was written for everyone, but not in this team. Tick who gets it here.", "", ""])
        self.assertEqual((result["strange"], result["ticked"], result["sends"][0]["to"], result["sends"][0]["inTeam"]), (False, ["Alice"], ["alice"], "team-a"))


if __name__ == "__main__":
    unittest.main()
