"""Tests of 0.62.0, one conversation with colleagues stays on one card: real boards and a hub on loopback. Every word lands once, on the card that holds the
conversation, on every side, whatever became of that card meanwhile.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_conversations_link_0620.py
"""

import json
import unittest
from unittest import mock

import test_hub
import test_notes_older_0550
from test_notes_clear_0550 import NotesCase
from test_team import of_the_page
import board_share


class TalksCase(NotesCase):
    def words(self, member, card):
        """The words on this card in their order: (who, text)."""
        found = [line for line in self.docs(member, "talk").values() if line["stream"] == card and line.get("turn")]
        return [((line.get("by") or {}).get("name", "You"), line["text"].split(": ", 1)[-1] if line["turn"] == 1 and line["who"] == "you" else line["text"]) for line in sorted(found, key=lambda line: line["turn"])]

    def heard(self, member, card, text):
        self.until(lambda: any(words == text for _, words in self.words(member, card)))

    def cards(self, member):
        return {card_id for card_id in self.docs(member, "streams")}

    def unread(self, member, card):
        """What this card shows its person as new: (the title, the words)."""
        return [(item["title"], [reply["text"] for reply in item.get("replies") or []]) for item in self.docs(member, "items").values() if item["stream"] == card and item["status"] == "open"]

    def seen_on(self, member, item):
        return [reply["id"] for reply in self.docs(member, "items")[item].get("replies") or []]

    def read(self, member, card, note):
        item = "reply-" + note
        return self.team(member, "done", card=card, item=item, seen=self.seen_on(member, item))

    def last(self, member, card):
        """Who wrote last, and which colleagues have read it."""
        found = max((line for line in self.docs(member, "talk").values() if line["stream"] == card and line.get("turn")), key=lambda line: line["turn"])
        return (found.get("by") or {}).get("name", "You"), sorted(found.get("readBy") or {})


class OneCardTest(TalksCase):
    def test_a_back_and_forth_stays_on_one_card_on_both_sides(self):
        blake = self.joined("Blake")
        note = self.ask("blake", text="Friday or Monday?")
        his = "note-" + note
        self.arrived(blake, note)
        before = self.alice.card("w12")
        # He answers in the inbox, she goes on, and her word brings his note back there.
        self.team(blake, "done", card=his, text="Friday works.", inbox=True)
        self.heard(self.alice, "w12", "Friday works.")
        self.assertEqual(self.unread(self.alice, "w12"), [("New from Blake", ["Friday works."])])
        self.assertEqual(blake.card(his)["state"], "done")
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Who signs it off?", seen=self.seen_on(self.alice, "reply-" + note))
        self.assertEqual((self.unread(self.alice, "w12"), self.shown()), ([], "idle"))
        self.heard(blake, his, "Who signs it off?")
        self.assertEqual((blake.card(his)["state"], self.unread(blake, his)), ("incoming", [("New from Alice", ["Who signs it off?"])]))
        self.assertEqual(self.last(self.alice, "w12"), ("You", []))
        # He makes it a card, reads it there, and she hears that he did.
        self.team(blake, "take", card=his)
        self.read(blake, his, note)
        self.until(lambda: self.last(self.alice, "w12") == ("You", ["blake"]))
        # He writes twice, she reads it.
        self.team(blake, "reply", card=his, text="I do.")
        self.team(blake, "reply", card=his, text="On Thursday.")
        self.heard(self.alice, "w12", "On Thursday.")
        self.assertEqual(self.unread(self.alice, "w12"), [("New from Blake", ["I do.", "On Thursday."])])
        self.read(self.alice, "w12", note)
        self.until(lambda: self.last(blake, his) == ("You", ["alice"]))
        said = [("You", "Friday or Monday?"), ("Blake", "Friday works."), ("You", "Who signs it off?"), ("Blake", "I do."), ("Blake", "On Thursday.")]
        other = [({"You": "Alice", "Blake": "You"}[who], text) for who, text in said]
        self.assertEqual((self.words(self.alice, "w12"), self.words(blake, his)), (said, other))
        self.assertEqual((self.cards(self.alice), self.cards(blake)), ({"w12"}, {his}))
        self.assertEqual({key: value for key, value in self.alice.card("w12").items() if key != "readAt"}, before)

    def test_a_first_note_for_information_goes_on_the_same_way_and_its_read_says_nothing(self):
        blake = self.joined("Blake")
        note = self.team(self.alice, "send", to=["blake"], text="The shop is live.", card="w12", fyi=True)["note"]
        his = "note-" + note
        self.arrived(blake, note)
        self.team(blake, "done", card=his)
        self.team(self.alice, "send", to=["blake"], text="With the new prices.", card="w12", expects="answer")  # the rule of the board's server, whatever was said of waiting
        self.heard(blake, his, "With the new prices.")
        self.assertEqual((self.last(self.alice, "w12"), [line.get("readBy") for line in self.docs(self.alice, "talk").values()], self.docs(self.alice, "items")), (("You", []), [None, None], {}))
        self.team(blake, "done", card=his, text="Good.", inbox=True, seen=self.seen_on(blake, "reply-" + note))
        self.heard(self.alice, "w12", "Good.")
        self.assertEqual((self.cards(self.alice), self.cards(blake)), ({"w12"}, {his}))

    def test_two_conversations_with_one_person_and_crossed_answers(self):
        blake = self.joined("Blake")
        self.write(self.alice, "streams", "w13", no=13, title="Venue", state="idle")
        first = self.ask("blake", text="About the shop?")
        second = self.team(self.alice, "send", to=["blake"], text="About the venue?", card="w13", expects="answer")["note"]
        third = self.team(self.alice, "send", to=["blake"], text="A third matter?", card="w12", expects="answer", first=True)["note"]  # the page showed it as a first note
        for note in (first, second, third):
            self.arrived(blake, note)
        for note, text in ((third, "To the third."), (second, "To the venue."), (first, "To the shop.")):
            self.team(blake, "done", card="note-" + note, text=text, inbox=True)
        for card, note, text in (("w12", first, "To the shop."), ("w13", second, "To the venue."), ("w12", third, "To the third.")):
            self.until(lambda: "replies" in (self.wait(note) or {}))
            self.assertEqual((self.wait(note)["stream"], [reply["text"] for reply in self.wait(note)["replies"]]), (card, [text]))
        for note in (first, second, third):
            card = self.wait(note)["stream"]
            self.team(self.alice, "writeback", card=card, item="reply-" + note, text="More on " + note, seen=self.seen(note))
        for note in (first, second, third):
            self.heard(blake, "note-" + note, "More on " + note)
        self.assertEqual(self.cards(blake), {"note-" + note for note in (first, second, third)})

    def test_three_people(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        self.until(lambda: "Cara" in [one["name"] for one in blake.call("GET", "/api/team")[1]["members"] or []], 90)  # his board reads who is there once a minute
        note = self.ask("blake", "cara", text="Hall 2?")
        his = "note-" + note
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "done", card=his, text="It is free.", inbox=True, to=["alice", "cara"])
        self.heard(self.alice, "w12", "It is free."), self.heard(cara, his, "It is free.")
        self.assertEqual((blake.card(his)["state"], cara.card(his)["state"], self.unread(cara, his)[-1]), ("done", "incoming", ("New from Blake", ["It is free."])))
        # He writes twice: that ends nobody else's part.
        self.team(blake, "reply", card=his, text="Until six.", to=["alice", "cara"])
        self.heard(self.alice, "w12", "Until six.")
        self.read(self.alice, "w12", note)
        self.assertEqual((self.wait(note)["status"], self.wait(note)["title"]), ("waiting", "Waits on Blake and Cara"))
        self.team(cara, "done", card=his, text="Too small for us.", inbox=True, to=["alice", "blake"], seen=self.seen_on(cara, "reply-" + note))
        self.heard(self.alice, "w12", "Too small for us."), self.heard(blake, his, "Too small for us.")
        self.assertEqual(self.wait(note)["title"], "New from Cara")
        # To all, then to one of them.
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Hall 3 then.", to=["blake", "cara"], seen=self.seen(note))
        self.heard(blake, his, "Hall 3 then."), self.heard(cara, his, "Hall 3 then.")
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Can you book it?", to=["cara"])
        self.heard(cara, his, "Can you book it?")
        self.team(cara, "done", card=his, text="Booked.", inbox=True, to=["alice", "blake"], seen=self.seen_on(cara, "reply-" + note))
        for member, card in ((self.alice, "w12"), (blake, his)):
            self.heard(member, card, "Booked.")
        self.assertNotIn("Can you book it?", [text for _, text in self.words(blake, his)])
        self.assertEqual([self.cards(member) for member in (self.alice, blake, cara)], [{"w12"}, {his}, {his}])

    def test_somebody_new_gets_a_conversation_of_their_own_on_the_same_card(self):
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake")
        self.arrived(blake, note)
        other = self.team(self.alice, "send", to=["blake", "cara"], text="Cara joins us.", card="w12", expects="answer")
        self.arrived(blake, other["note"]), self.arrived(cara, other["note"])
        self.assertEqual((other["waits"], self.cards(blake)), ("reply-" + other["note"], {"note-" + note, "note-" + other["note"]}))

    def test_a_draft_goes_on_in_the_conversation_of_its_card(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "take", card="note-" + note)
        self.write(blake, "items", "draft", stream="note-" + note, kind="action", askedBy="claude", title="Send this?", status="open", order=1, to=["alice"], blocks=[{"t": "note", "v": "It does."}])
        key = blake.call("GET", "/api/team")[1]["link"]["key"]
        press = dict(item="draft", draft={"n": 0, "v": "It does.", "to": ["alice"]}, to=["alice"], how="board", waits=True, inTeam=key)
        sent = self.team(blake, "send-item", **press)["sent"]
        self.assertTrue(self.team(blake, "send-item", **press)["again"])
        self.assertEqual((sent["goesOn"], "waits" in sent), (True, False))
        self.assertEqual([reply["text"] for reply in self.answered(note)["replies"]], ["It does."])
        # And one of Alice's session, from board.py.
        done = self.alice.cli("team", "send", "--to", "blake", "--card", "w12", "--text", "Thank you.")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["conversation"], note)
        self.heard(blake, "note-" + note, "Thank you.")


class WhereTest(TalksCase):
    """What became of the card meanwhile."""

    def begun(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "take", card="note-" + note)
        return blake, note

    def form(self):
        """The card as the team has it."""
        cards = self.docs(self.alice, "streams")
        return board_share.shared_form("w12", cards["w12"], [item for item in self.docs(self.alice, "items").values() if item["stream"] == "w12"], "public")

    def test_a_finished_card_comes_back_and_goes_back_after_read(self):
        blake, note = self.begun()
        for state in ({"state": "done"}, {"state": "done", "archived": True}, {"state": "idle", "archived": True}):
            with self.subTest(state):
                self.write(self.alice, "streams", "w12", no=12, title="Web shop", updatedAt="2026-12-01T10:00:00.000Z", news="All set.", **state)
                before, form = self.alice.card("w12"), self.form()
                self.team(blake, "reply", card="note-" + note, text="One more thing, " + str(state))
                self.until(lambda: self.alice.card("w12")["state"] == "you")
                self.assertEqual((self.alice.card("w12")["archived"], self.unread(self.alice, "w12")), (False, [("New from Blake", ["One more thing, " + str(state)])]))
                now = self.form()
                self.assertEqual({key for key in form if form[key] != now[key]}, {"state", "asks"})
                self.read(self.alice, "w12", note)
                after = self.alice.card("w12")
                self.assertEqual({key: value for key, value in after.items() if value is not None and key != "archived"}, {key: value for key, value in before.items() if key != "archived"})
                self.assertEqual(bool(after.get("archived")), bool(before.get("archived")))
        self.assertEqual(self.cards(self.alice), {"w12"})

    def test_a_card_that_came_back_and_got_work_stays(self):
        blake, note = self.begun()
        self.write(self.alice, "streams", "w12", "update", state="done")
        self.team(blake, "reply", card="note-" + note, text="It broke.")
        self.until(lambda: self.alice.card("w12")["state"] == "you")
        self.team(self.alice, "passon", card="w12", item="reply-" + note, seen=self.seen(note), text="Look at it", page=True)
        self.assertEqual((self.alice.card("w12")["state"], self.alice.card("w12").get("goesBackTo"), self.wait(note)["status"]), ("idle", None, "closed"))

    def test_the_backlog_keeps_its_card_and_shows_the_words(self):
        blake, note = self.begun()
        self.team(blake, "reply", card="note-" + note, text="Yes.")
        self.answered(note)
        self.read(self.alice, "w12", note)
        self.assertEqual(self.alice.call("POST", "/api/ice", {"card": "w12", "action": "put"})[0], 200)
        before = self.alice.card("w12")
        self.team(blake, "reply", card="note-" + note, text="Or no.")
        self.answered(note)
        self.assertEqual((self.alice.card("w12"), self.unread(self.alice, "w12")), (before, [("New from Blake", ["Or no."])]))
        self.assertIn("Blake answered (W12)", self.alice.cli("push-text", "reply-" + note).stdout)
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Later.", seen=self.seen(note))
        self.heard(blake, "note-" + note, "Later.")
        self.assertEqual((self.alice.card("w12"), self.wait(note)["status"]), (before, "closed"))

    def test_a_deleted_card_makes_a_new_one_which_holds_the_conversation(self):
        blake, note = self.begun()
        self.write(self.alice, "streams", "w12", "delete")
        self.team(blake, "reply", card="note-" + note, text="Yes.")
        new = "reply-" + note
        self.heard(self.alice, new, "Yes.")
        self.team(blake, "reply", card="note-" + note, text="On both.")
        self.heard(self.alice, new, "On both.")
        self.assertEqual((self.cards(self.alice), self.alice.card(new)["state"], len(self.unread(self.alice, new))), ({new}, "incoming", 1))
        self.team(self.alice, "writeback", card=new, item=new, text="Thanks.", seen=self.seen_on(self.alice, new))
        self.heard(blake, "note-" + note, "Thanks.")
        self.assertEqual((self.alice.card(new)["state"], self.unread(self.alice, new)), ("done", []))
        # And on the side of the one who got it.
        self.write(blake, "streams", "note-" + note, "delete")
        self.team(self.alice, "writeback", card=new, item=new, text="Still there?")
        self.until(lambda: self.cards(blake))
        his = self.cards(blake).pop()
        self.assertEqual((blake.card(his)["state"], blake.card(his)["title"]), ("incoming", "From Alice: Still there?"))
        self.team(self.alice, "writeback", card=new, item=new, text="Hello?")
        self.heard(blake, his, "Hello?")
        self.team(blake, "done", card=his, text="Here.", inbox=True)
        self.heard(self.alice, new, "Here.")
        self.assertEqual((self.cards(blake), self.cards(self.alice)), ({his}, {new}))

    def test_a_card_that_went_to_the_teams_backlog_is_linked_from_a_new_one(self):
        blake, note = self.begun()
        self.write(self.alice, "streams", "w12", "update", state="idle", archived=True, toTeam={"id": "b1"})
        before = self.alice.card("w12")
        self.team(blake, "reply", card="note-" + note, text="Yes.")
        self.heard(self.alice, "reply-" + note, "Yes.")
        self.assertEqual((self.alice.card("w12"), self.alice.card("reply-" + note)["team"]["sentFrom"]), (before, "w12"))

    def test_somebody_who_left(self):
        """Words for somebody who is gone go to nobody, until the person chose who gets them."""
        blake, cara = self.joined("Blake"), self.joined("Cara")
        note = self.ask("blake", "cara")
        self.arrived(blake, note), self.arrived(cara, note)
        self.team(blake, "leave")
        there = lambda *names: self.until(lambda: [one["name"] for one in self.alice.call("GET", "/api/team")[1]["members"]] == ["Alice", *names])
        there("Cara")
        before = self.lines()
        self.assertEqual(self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Hello both.", to=["blake", "cara"], status=409)["changed"], ["Blake"])
        self.assertEqual(self.lines(), before)
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Just us now.", to=["cara"])
        self.heard(cara, "note-" + note, "Just us now.")
        self.team(cara, "leave")
        there()
        self.assertEqual(self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Anybody?", to=["cara"], status=409)["changed"], ["Cara"])

    def test_to_leave_a_team_ends_its_conversations_also_for_one_who_comes_back(self):
        blake, note = self.begun()
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Still there?")
        self.team(self.alice, "leave")
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Hello?", status=409)
        self.assertEqual(self.alice.cli("team", "join", self.hub.invite("Alice"), "--tz", "Europe/London").returncode, 0)
        self.until(lambda: self.alice.team_state() == "connected")
        self.assertNotIn("conversation", self.team(self.alice, "send", to=["blake"], text="I am back.", card="w12", expects="answer"))


class AddTest(TalksCase):
    """A note in the inbox on a matter that has a card: Add to a card, and Undo."""

    def setUp(self):
        super().setUp()
        self.blake = self.joined("Blake")
        self.write(self.blake, "streams", "w7", no=7, title="Release", state="idle")

    def came(self, text="About the release: MARKERWORD", **body):
        """A note from Alice in Blake's inbox."""
        note = self.team(self.alice, "send", to=["blake"], text=text, card="w12", **dict({"expects": "answer", "first": True}, **body))["note"]
        self.arrived(self.blake, note)
        return note

    def page(self, action, status=200, **body):
        got, answer = of_the_page(self.blake, action, **body)
        self.assertEqual(got, status, answer)
        return answer

    def test_the_note_goes_to_the_card_and_so_does_what_comes_after(self):
        note = self.came()
        self.assertEqual(self.blake.call("POST", "/api/team/addto", {"card": "note-" + note, "to": "w7"})[0], 403)  # a session's call
        self.team(self.alice, "send", to=["blake"], text="And one more.", card="w12")
        self.heard(self.blake, "note-" + note, "And one more.")
        before = self.blake.card("w7")
        self.assertEqual(self.page("addto", card="note-" + note, to="w7"), {"card": "w7", "label": "W7", "item": "reply-" + note})
        self.page("addto", card="note-" + note, to="w7", status=404)
        self.assertEqual((self.cards(self.blake), self.blake.card("w7")), ({"w7"}, before))
        self.assertEqual(self.unread(self.blake, "w7"), [("New from Alice", ["About the release: MARKERWORD", "And one more."])])
        self.assertEqual({item["stream"] for item in self.docs(self.blake, "items").values()}, {"w7"})
        # Alice hears what she hears when it is made a card, and not which.
        self.until(lambda: self.wait(note)["note"]["status"]["blake"]["taken"])
        self.assertNotIn("W7", json.dumps([self.docs(self.alice, name) for name in ("items", "talk")]))
        # His answer goes to the note, and her further word to the card.
        self.team(self.blake, "writeback", card="w7", item="reply-" + note, text="On it.", seen=self.seen_on(self.blake, "reply-" + note))
        self.assertEqual([reply["text"] for reply in self.answered(note)["replies"]], ["On it."])
        self.page("takeback", card="w7", item="reply-" + note, status=409)
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Thanks.", seen=self.seen(note))
        self.heard(self.blake, "w7", "Thanks.")
        self.assertEqual((self.cards(self.blake), self.unread(self.blake, "w7")), ({"w7"}, [("New from Alice", ["Thanks."])]))

    def test_undo_brings_the_note_back_with_what_came_meanwhile(self):
        # The card waits for her too: her note counts as the answer, until it is taken back.
        asked = self.team(self.blake, "send", to=["alice"], text="Is it ready?", card="w7", expects="answer")["note"]
        self.until(lambda: "note-" + asked in self.alice.docs("streams"))
        self.until(lambda: not self.docs(self.blake, "items")["reply-" + asked]["note"].get("onItsWay"))
        note = self.came()
        kept = lambda: [{key: {field: held for field, held in value.items() if field != "n"} for key, value in self.docs(self.blake, name).items()} for name in ("streams", "items", "talk")]  # an ask gets a new number
        before = kept()
        self.page("addto", card="note-" + note, to="w7")
        self.assertEqual(self.docs(self.blake, "items")["reply-" + asked]["status"], "closed")
        self.page("takeback", card="w7", item="reply-" + note)
        after = kept()
        self.assertEqual((after[0], after[1], {key: value["stream"] for key, value in after[2].items()}), (before[0], before[1], {key: value["stream"] for key, value in before[2].items()}))
        self.page("takeback", card="w7", item="reply-" + note, status=409)
        # Once more, and words come while it is there.
        self.page("addto", card="note-" + note, to="w7")
        self.team(self.alice, "send", to=["blake"], text="And one more.", card="w12")
        self.heard(self.blake, "w7", "And one more.")
        self.page("takeback", card="w7", item="reply-" + note)
        self.assertEqual((self.words(self.blake, "note-" + note), self.unread(self.blake, "w7")), ([("Alice", "About the release: MARKERWORD"), ("Alice", "And one more.")], []))
        self.assertEqual(sorted(self.unread(self.blake, "note-" + note)), [("About the release: MARKERWORD", []), ("New from Alice", ["And one more."])])
        self.team(self.alice, "send", to=["blake"], text="A third.", card="w12")
        self.heard(self.blake, "note-" + note, "A third.")

    def test_what_ends_the_undo(self):
        for how in ("read", "passed", "line"):
            with self.subTest(how):
                note = self.came("Matter " + how)
                self.page("addto", card="note-" + note, to="w7")
                if how == "read":
                    self.read(self.blake, "w7", note)
                elif how == "passed":
                    self.page("passon", card="w7", item="reply-" + note, text="")
                else:
                    line = next(line_id for line_id, line in self.docs(self.blake, "talk").items() if line["text"] == "Matter line")
                    self.page("passon", card="w7", line=line, text="")
                self.page("takeback", card="w7", item="reply-" + note, status=409)

    def test_where_a_note_cannot_go(self):
        note = self.came()
        other = self.came("Another matter")
        self.write(self.blake, "streams", "old", no=8, title="Old", state="done")
        for to in ("old", "note-" + other, "note-" + note, "nothing", None):
            self.page("addto", card="note-" + note, to=to, status=409)
        self.team(self.blake, "take", card="note-" + note)
        self.page("addto", card="note-" + note, to="w7", status=409)

    def test_no_command_shows_the_agent_words_that_were_not_passed_on(self):
        note = self.came()
        self.page("addto", card="note-" + note, to="w7")
        shown = lambda: "".join(done.stdout + done.stderr for done in (self.blake.cli(*args) for args in (
            ("status",), ("snapshot",), ("read",), ("check",), ("get", "items", "reply-" + note), ("list", "items"), ("list", "talk"), ("list", "streams"), ("get", "streams", "w7"), ("digest",), ("push-text", "reply-" + note))))
        self.assertIn("W7", shown())
        self.assertNotIn("MARKERWORD", shown())
        self.assertNotIn("MARKERWORD", json.dumps(self.blake.call("GET", "/api/docs/items")[1]) + json.dumps(self.blake.call("GET", "/api/docs/talk")[1]))
        self.read(self.blake, "w7", note)
        self.assertNotIn("MARKERWORD", shown() + json.dumps(self.blake.call("GET", "/api/docs/items")[1]))


class ReplayTest(TalksCase):
    def test_all_events_once_more_change_nothing(self):
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "done", card="note-" + note, text="Yes.", inbox=True)
        self.answered(note)
        self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Good.", seen=self.seen(note))
        self.heard(blake, "note-" + note, "Good.")
        self.team(blake, "done", card="note-" + note, seen=self.seen_on(blake, "reply-" + note))
        self.until(lambda: self.last(self.alice, "w12") == ("You", ["blake"]))
        for member in (self.alice, blake):
            before = [self.docs(member, name) for name in ("streams", "items", "talk")]
            member.stop()
            state = json.loads((member.board_dir / "team_state.json").read_text())
            (member.board_dir / "team_state.json").write_text(json.dumps(dict(state, lastSeq=0)))
            member.start()
            self.until(lambda: json.loads((member.board_dir / "team_state.json").read_text()).get("lastSeq") == state["lastSeq"])
            self.assertEqual([self.docs(member, name) for name in ("streams", "items", "talk")], before)


class OlderTest(TalksCase):
    """Real boards and a real team server of earlier versions, from this repository's history."""

    older = test_notes_older_0550.OlderBoardTest.older
    BOARDS = {"0.54.0": "e1691b3", "0.60.3": "fd29561", "0.61.0": "15d2940"}

    def all_words(self, member):
        """Every text of a colleague on this board, by its lines: nothing may be missing, and nothing twice."""
        return sorted(line["text"] for line in self.docs(member, "talk").values() if line["who"] == "team" and line["kind"] in ("note", "reply", "done") and line["text"] != "Done")

    def test_with_an_older_board_the_answers_come_to_the_card_and_nothing_is_lost(self):
        made = []
        for version, commit in self.BOARDS.items():
            with self.subTest(version):
                name, card = "Blake" + version.replace(".", ""), "w" + version.replace(".", "")
                blake, who = self.older(name, commit), name.lower()
                self.write(self.alice, "streams", card, no=int(card[1:]), title="Web shop", state="idle")
                note = self.team(self.alice, "send", to=[who], text="Friday or Monday? " + version, card=card, expects="answer")["note"]
                self.arrived(blake, note)
                self.team(blake, "reply", card="note-" + note, text="Friday.")
                self.answered(note)
                # Her further word is a card of its own there, as before, and his answer to that comes to her card.
                further = self.team(self.alice, "writeback", card=card, item="reply-" + note, text="Who signs?", seen=self.seen(note))["note"]
                self.arrived(blake, further)
                self.assertEqual(blake.docs("items")["note-" + further]["data"]["blocks"][0]["v"], "Re: Friday or Monday? " + version + "\n\nWho signs?")
                self.team(blake, "reply", card="note-" + further, text="I do.")
                self.heard(self.alice, card, "I do.")
                self.team(blake, "done", card="note-" + note, text="On Thursday.")  # and one to the first note once more
                self.heard(self.alice, card, "On Thursday.")
                self.assertEqual((self.cards(self.alice) - {"w12", *made}, self.unread(self.alice, card)), ({card}, [("New from " + name, ["I do.", "On Thursday."])]))
                self.assertEqual(self.all_words(blake), sorted(["Friday or Monday? " + version, "Re: Friday or Monday? " + version + "\n\nWho signs?"]))
                self.read(self.alice, card, note)
                made.append(card)

    def test_an_older_board_that_asked_gets_every_answer_at_its_note(self):
        for version, commit in self.BOARDS.items():
            with self.subTest(version):
                name = "Blake" + version.replace(".", "")
                blake = self.older(name, commit)
                self.write(blake, "streams", "b1", no=1, title="Theirs", state="idle")
                for fyi in (False, True):
                    before = self.cards(self.alice)
                    note = self.team(blake, "send", to=["alice"], text="Is it out? " + str(fyi), card="b1", **({"fyi": True} if fyi else {"expects": "answer"}))["note"]
                    hers = "note-" + note
                    self.arrived(self.alice, note)
                    self.team(self.alice, "take", card=hers)
                    for text in ("Since noon." + str(fyi), "In both shops." + str(fyi)):
                        self.team(self.alice, "reply", card=hers, text=text)
                        self.until(lambda: sum(text in one for one in self.all_words(blake)) == 1)
                    # Their Write back names no conversation: it is a note in the inbox here, with nothing lost. "Add to a card" puts it where it belongs.
                    if version != "0.54.0":
                        again = self.team(blake, "writeback", card="b1", item="reply-" + note, text="And the price?", waits=True, seen=self.seen_on(blake, "reply-" + note))["note"]
                        self.arrived(self.alice, again)
                        self.assertEqual(of_the_page(self.alice, "addto", card="note-" + again, to=hers)[0], 200)
                        self.assertEqual(self.unread(self.alice, hers), [("New from " + name, ["Re: Is it out? " + str(fyi) + "\n\nAnd the price?"])])
                        self.team(self.alice, "writeback", card=hers, item="reply-" + again, text="The same.", seen=self.seen_on(self.alice, "reply-" + again))
                        self.until(lambda: sum("The same." in one for one in self.all_words(blake)) == 1 + fyi)
                    self.assertEqual(self.cards(self.alice) - before, {hers})


class OlderServerTest(TalksCase):
    def setUp(self):
        older = mock.patch.object(test_hub, "HUB", test_notes_older_0550.older_board("bc55de8").parent / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_a_team_server_of_0450_does_as_before(self):
        """It knows no conversation: an answer still comes to its card, and a further word that answers no note is a card of its own."""
        blake = self.joined("Blake")
        note = self.ask("blake")
        self.arrived(blake, note)
        self.team(blake, "done", card="note-" + note, text="Yes.", inbox=True)
        self.answered(note)
        self.read(self.alice, "w12", note)  # its sign of that has no place there, and nobody hears of it
        self.until(lambda: self.alice.call("GET", "/api/ping")[1]["team"]["outbox"] == 0)
        self.assertEqual(self.alice.call("GET", "/api/ping")[1]["team"]["error"], "")
        further = self.team(self.alice, "writeback", card="w12", item="reply-" + note, text="Both forks?")["note"]
        self.arrived(blake, further)
        self.team(blake, "done", card="note-" + further, text="Both.", inbox=True)
        self.heard(self.alice, "w12", "Both.")
        self.assertEqual((self.cards(self.alice), len(self.cards(blake))), ({"w12"}, 2))


if __name__ == "__main__":
    unittest.main()
