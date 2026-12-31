"""Tests of 0.59.0: suggestions to the summary of a discussion, and work cards that come out of one (board_links.py): who may do what, what the hub is told of a
card and when, private ones, and what becomes of the tie when the card, the discussion or the team is gone. Boards and a hub on loopback.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_work_cards_0590.py
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_hub
import board_links
import board_shared
from test_discussions_link_0580 import DiscussionCase, press
from test_notes_clear_0550 import SECRET


class TwoBoards(DiscussionCase):
    def setUp(self):
        super().setUp()
        self.blake = self.joined("Blake")
        self.card = self.opened(self.alice)
        self.reaches(self.blake, self.card)

    def whole(self, member, card=None):
        return self.ask_board(member, "read", card=card or self.card)["card"]

    def acts(self, member, act, status=200, **body):
        return self.ask_board(member, act, status, **dict({"card": self.card, "press": press()}, **body))


class SuggestionTest(TwoBoards):
    def suggested(self, member=None, text="The calm one.", **body):
        """The suggestion as Alice's board has it."""
        member = member or self.blake
        self.acts(member, "suggest", text=text, **dict({"version": self.whole(member)["summary"]["version"]}, **body))
        found = lambda: next((one for one in self.whole(self.alice)["suggestions"] if one["by"]["name"] == member_name(member) and one["blocks"] == [{"t": "p", "v": text}]), None)
        member_name = lambda one: "Alice" if one is self.alice else "Blake" if one is self.blake else "Cara"
        self.until(found)
        return found()

    def test_everybody_suggests_and_the_owner_takes_it_over_with_one_press(self):
        one = self.suggested(title="Which look?")
        self.assertEqual((self.rows(self.alice)[self.card]["suggested"], self.rows(self.blake)[self.card]["suggested"]), (1, 0))
        self.acts(self.blake, "accept", 403, suggestion=one["id"], version=1)
        self.acts(self.alice, "accept", suggestion=one["id"], version=1)
        self.until(lambda: self.whole(self.blake)["summary"]["version"] == 2)
        now = self.whole(self.blake)
        self.assertEqual((now["title"], now["summary"]["blocks"], now["summary"]["by"]["name"], now["summary"]["takenOverBy"]["name"], now["suggestions"]),
                         ("Which look?", [{"t": "p", "v": "The calm one."}], "Blake", "Alice", []))

    def test_a_new_one_takes_the_place_of_the_last_and_can_be_taken_back(self):
        self.suggested()
        self.suggested(text="The loud one.")
        self.assertEqual([one["blocks"][0]["v"] for one in self.whole(self.alice)["suggestions"]], ["The loud one."])
        self.acts(self.alice, "takeback", 404)
        self.acts(self.blake, "takeback")
        self.until(lambda: self.whole(self.alice)["suggestions"] == [])

    def test_no_thanks_shows_to_its_writer(self):
        one = self.suggested()
        self.assertTrue(self.ask_board(self.alice, "list")["declines"])
        self.acts(self.blake, "decline", 403, suggestion=one["id"])
        self.acts(self.alice, "decline", suggestion=one["id"])
        self.until(lambda: self.whole(self.blake)["suggestions"][0].get("declined"))
        self.assertEqual(self.whole(self.blake)["suggestions"][0]["declined"]["by"]["name"], "Alice")
        self.assertEqual(self.rows(self.alice)[self.card]["suggested"], 0)
        self.assertEqual(self.whole(self.blake)["summary"]["blocks"], [])

    def test_one_from_an_older_summary_is_put_together_by_the_owner(self):
        one = self.suggested()
        self.acts(self.alice, "summary", version=1, text="Two looks.")
        self.assertEqual(self.acts(self.alice, "accept", 409, suggestion=one["id"], version=1)["present"]["version"], 2)
        self.acts(self.alice, "accept", suggestion=one["id"], version=2, text="Two looks. The calm one.", title="Look")
        now = self.whole(self.alice)
        self.assertEqual((now["summary"]["version"], now["summary"]["blocks"][0]["v"], now["summary"]["by"]["name"], now["title"]), (4, "Two looks. The calm one.", "Alice", "Look"))
        self.assertEqual([(head["version"], head["by"]["name"], (head.get("takenOverBy") or {}).get("name")) for head in now["versions"]], [(1, "Alice", None), (2, "Alice", None), (3, "Blake", "Alice")])

    def test_a_secret_is_held_in_the_two_texts_put_together(self):
        one = self.suggested()
        self.acts(self.alice, "summary", version=1, text="Mine.")
        for body in ({"text": "Both. Use " + SECRET}, {"text": "Both.", "title": SECRET}):
            self.assertTrue(self.acts(self.alice, "accept", 409, suggestion=one["id"], version=2, **body)["held"])
        self.assertEqual((self.whole(self.alice)["summary"]["version"], len(self.whole(self.alice)["suggestions"])), (2, 1))
        self.assertNotIn(SECRET, "".join(path.read_text() for path in (self.hub.data / "shared").iterdir()))

    def test_two_texts_put_together_that_are_too_long_change_nothing(self):
        one = self.suggested()
        self.acts(self.alice, "summary", version=1, text="Mine.")
        refused = self.acts(self.alice, "accept", 413, suggestion=one["id"], version=2, text="\u00e9" * 40000, title="Look")
        self.assertIn("at most 64 KB", refused["error"])
        now = self.whole(self.alice)
        self.assertEqual((now["summary"]["blocks"][0]["v"], len(now["suggestions"])), ("Mine.", 1))

    def test_when_the_second_of_the_two_writes_fails_it_says_what_stands_there(self):
        shared = board_shared.SharedCards(mock.Mock(board_dir=Path(tempfile.mkdtemp(prefix="accept-")), store=None))
        held = {"card": {"id": "card-0001", "suggestions": [{"id": "s", "by": {"id": "blake", "name": "Blake"}}]}, "lines": []}
        with mock.patch.object(shared, "held", return_value=held), mock.patch.object(shared, "refuse_secret"), mock.patch.object(shared, "change", side_effect=[{}, board_shared.Refused(502, board_shared.AWAY)]):
            with self.assertRaises(board_shared.Refused) as refusal:
                shared.accept({"card": "card-0001", "suggestion": "s", "version": 2, "text": "Both.", "title": "Look", "press": "p" * 24})
        self.assertEqual((refusal.exception.status, str(refusal.exception)), (502, "Blake's suggestion alone is the summary now, and your own words are not saved yet: " + board_shared.AWAY))

    def test_a_secret_is_held_in_a_suggestion(self):
        self.assertTrue(self.acts(self.blake, "suggest", 409, text="Use " + SECRET, version=1)["held"])
        self.assertTrue(self.acts(self.blake, "suggest", 409, text="Use it", title=SECRET, version=1)["held"])
        self.assertEqual(self.whole(self.blake)["suggestions"], [])


class WorkCardTest(TwoBoards):
    def setUp(self):
        super().setUp()
        self.team(self.alice, "share", answer="all")

    def linked(self, work="w12", card=None):
        self.acts(self.alice, "link", work=work, **({"card": card} if card else {}))
        self.until(lambda: self.links(card=card))
        return self.links(card=card)[-1]

    def links(self, member=None, card=None):
        return self.whole(member or self.blake, card)["links"]

    def stands(self, state, **fields):
        """Blake's board shows the one work card like this."""
        wanted = dict({"state": state}, **fields)
        self.until(lambda: len(self.links()) == 1 and {key: self.links()[0].get(key) for key in wanted} == wanted, 15)

    def test_the_card_shows_with_its_state_at_each_change(self):
        link = self.linked()
        self.assertEqual((link["member"]["name"], link["label"], link["title"], link["state"], link["private"], link["card"]), ("Alice", "W12", "Web shop", "idle", False, "w12"))
        tie = self.alice.card("w12")["teamCard"]
        self.assertEqual(tie, {"id": self.card, "link": link["id"]})
        self.assertEqual(self.alice.cli("update", "streams", "w12", "--data", '{"state": "running"}').returncode, 0)
        self.stands("running")
        # An open ask makes it the person's move, on the team card as on the board.
        self.write(self.alice, "items", "ask", stream="w12", kind="question", askedBy="claude", title="Which one?", status="open", order=1)
        self.stands("you")
        self.write(self.alice, "items", "ask", op="update", status="closed")
        self.write(self.alice, "streams", "w12", op="update", title="The web shop")
        self.stands("running", title="The web shop")
        self.write(self.alice, "streams", "w12", op="update", state="done")
        self.stands("done")
        self.write(self.alice, "streams", "w12", op="update", state="idle")
        self.stands("idle")
        self.write(self.alice, "streams", "w12", op="update", archived=True)
        self.stands("done", title="The web shop", private=False)
        self.write(self.alice, "streams", "w12", op="update", onIce="2026-12-28T10:00:00Z")
        self.stands("on ice")

    def test_of_a_private_card_only_the_state(self):
        self.write(self.alice, "streams", "own", no=20, title="Salaries", state="idle", private=True)
        self.linked("own")
        self.stands("idle", private=True, title=None, label=None, card=None)
        self.write(self.alice, "streams", "own", op="update", state="running")
        self.stands("running", private=True, title=None)
        self.assertNotIn("Salaries", "".join(path.read_text() for path in self.hub.data.rglob("*.json*")))
        # Shown to the team later, and private again: the title goes.
        self.write(self.alice, "streams", "own", op="update", private=False)
        self.stands("running", private=False, title="Salaries")
        self.write(self.alice, "streams", "own", op="update", private=True)
        self.stands("running", private=True, title=None, label=None, card=None)

    def test_a_card_that_is_held_back_or_not_shared_yet_tells_its_state_alone(self):
        self.write(self.alice, "streams", "held", no=21, title="Key " + SECRET, state="idle")
        self.linked("held")
        self.stands("idle", private=True, title=None)
        cards = self.links()
        cara = self.joined("Cara")  # she has not answered which cards the team may see
        self.write(cara, "streams", "c1", no=1, title="Not asked yet", state="idle")
        self.reaches(cara, self.card)
        self.acts(cara, "link", work="c1")
        self.until(lambda: len(self.links()) == len(cards) + 1)
        self.assertEqual((self.links()[-1]["private"], self.links()[-1]["title"]), (True, None))

    def under(self):
        """A card under w50, linked to the discussion."""
        self.write(self.alice, "streams", "w50", no=50, title="Hiring", state="idle")
        self.write(self.alice, "streams", "w50a", no=50, sub=1, parent="w50", title="Salary of the new cook", state="idle")
        self.linked("w50a")
        self.stands("idle", private=False, title="Salary of the new cook")

    def test_a_card_that_becomes_private_through_its_parent_loses_its_title_at_once(self):
        self.under()
        self.write(self.alice, "streams", "w50", op="update", private=True)
        self.stands("idle", private=True, title=None, label=None, card=None)

    def test_a_title_that_waited_does_not_go_out_once_the_card_is_private(self):
        self.under()
        self.hub.stop()
        self.until(lambda: not self.ask_board(self.alice, "list")["hubOk"], 30)
        self.write(self.alice, "streams", "w50a", op="update", title="Notice for the old cook")
        waiting = lambda: [entry["body"] for entry in json.loads((self.alice.board_dir / "outbox.json").read_text()) if entry["path"].endswith("/link")]
        self.until(lambda: [body.get("title") for body in waiting()[:1]] == ["Notice for the old cook"])
        self.write(self.alice, "streams", "w50", op="update", private=True)
        self.until(lambda: [body["private"] for body in waiting()[:1]] == [True])  # one read: between two the board can take the entry out and put it in again
        self.hub.restart()
        self.until(lambda: self.links()[0]["private"], 40)
        self.assertNotIn("Notice for the old cook", "".join(path.read_text() for path in self.hub.data.rglob("*.json*")))

    def test_the_sender_looks_again_before_a_title_goes_out(self):
        """The last look: an entry with a title, of a card that is private by now, whatever became of the look before."""
        link = mock.Mock(store=mock.Mock(docs={"streams": {"w1": {"id": "w1", "data": {"no": 1, "title": "Salary", "state": "idle", "teamCard": {"id": "card-1", "link": "work-1"}}}}}, lock=mock.MagicMock()))
        cards = board_links.WorkCards(mock.Mock(link=link))
        entry = {"path": board_links.LINK, "clientId": "p", "body": {"card": "card-1", "link": "work-1", "clientId": "p", "state": "idle", "private": False, "title": "Salary"}}
        with mock.patch.object(cards, "told", return_value={"state": "idle", "private": True}):
            self.assertEqual(cards.as_now(entry)["body"], {"card": "card-1", "link": "work-1", "clientId": "p", "state": "idle", "private": True})
        with mock.patch.object(cards, "told", return_value={"state": "running", "private": False, "title": "Wages", "label": "W1", "workCard": "w1"}):
            self.assertEqual({key: cards.as_now(entry)["body"][key] for key in ("title", "state", "clientId")}, {"title": "Wages", "state": "running", "clientId": "p"})
        link.store.docs["streams"].clear()
        self.assertEqual(cards.as_now(entry)["body"], {"card": "card-1", "link": "work-1", "clientId": "p", "state": "idle", "private": True})

    def test_the_teams_default_turned_to_private_takes_the_titles_along(self):
        self.linked()
        self.stands("idle", private=False, title="Web shop")
        _, admin = self.hub.member("Avery", "admin")
        self.assertEqual(self.hub.call("POST", "/api/team", {"visibility": "private"}, admin)[0], 200)
        self.stands("idle", private=True, title=None, label=None, card=None)

    def test_who_leaves_or_is_removed_leaves_no_title_behind(self):
        cara = self.joined("Cara")
        self.write(cara, "streams", "c1", no=1, title="Menu for spring", state="idle")
        self.team(cara, "share", answer="all")
        self.reaches(cara, self.card)
        self.linked()
        self.acts(cara, "link", work="c1")
        self.until(lambda: sorted(link["title"] or "" for link in self.links()) == ["Menu for spring", "Web shop"])
        self.team(self.alice, "leave")
        self.until(lambda: [(link["member"]["name"], link["title"]) for link in self.links()] == [("Alice", None), ("Cara", "Menu for spring")])
        self.hub.command("remove", "cara")
        self.until(lambda: [(link["title"], link["label"], link["card"], link["private"]) for link in self.links()] == [(None, None, None, True)] * 2, 20)

    def test_while_the_hub_is_away_the_last_state_waits_and_goes_out_later(self):
        self.linked()
        self.hub.stop()
        self.until(lambda: not self.ask_board(self.alice, "list")["hubOk"], 30)
        waiting = lambda: [entry["body"]["state"] for entry in json.loads((self.alice.board_dir / "outbox.json").read_text()) if entry["path"].endswith("/link")]
        for state in ("running", "blocked", "idle"):
            self.write(self.alice, "streams", "w12", op="update", state=state, blocked="Waiting on W3")
            self.until(lambda: waiting() == [state])  # one, the last
        self.write(self.alice, "streams", "other", no=22, title="Other", state="idle")
        self.acts(self.alice, "link", 502, work="other")  # a new tie needs the hub at once
        self.assertNotIn("teamCard", self.alice.card("other"))
        self.hub.restart()
        self.until(lambda: self.links() and self.links()[0]["state"] == "idle", 40)
        self.until(lambda: waiting() == [])

    def test_a_change_while_the_board_was_stopped_or_restored_is_told_at_the_start(self):
        self.linked()
        self.alice.stop()
        path = self.alice.board_dir / "data" / "streams" / "w12.json"
        doc = json.loads(path.read_text())
        path.write_text(json.dumps(dict(doc, data=dict(doc["data"], state="running"))))
        self.alice.start()
        self.stands("running")

    def test_a_deleted_card_comes_off_the_team_card(self):
        self.linked()
        self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "w12"}], "page": True})
        self.until(lambda: self.links() == [])

    def test_taken_off_by_the_person_or_by_the_owner_the_card_is_like_any_other(self):
        theirs = self.opened(self.blake, "Prices", "Net or gross?")
        self.reaches(self.alice, theirs)
        self.linked(card=theirs)
        self.acts(self.blake, "unlink", card=theirs, link=self.links(card=theirs)[0]["id"])  # Blake opened that one
        self.until(lambda: self.alice.card("w12").get("teamCard") is None)
        link = self.linked()
        self.acts(self.blake, "unlink", 403, link=link["id"])
        self.acts(self.alice, "unlink", link=link["id"])
        self.until(lambda: self.links() == [])
        self.assertIsNone(self.alice.card("w12").get("teamCard"))
        self.write(self.alice, "streams", "w12", op="update", state="running")
        self.says(self.alice, self.card, "Another line.")
        self.reaches(self.blake, self.card, 2)
        self.assertEqual(self.links(), [])  # its state goes nowhere any more

    def test_with_the_discussion_or_the_team_gone_the_tie_goes(self):
        self.linked()
        self.acts(self.alice, "delete")
        self.until(lambda: self.alice.card("w12").get("teamCard") is None)
        self.card = self.opened(self.alice)
        self.reaches(self.blake, self.card)
        self.linked()
        self.team(self.alice, "leave")
        self.until(lambda: self.alice.card("w12").get("teamCard") is None)
        self.assertEqual(self.links()[0]["member"]["name"], "Alice")  # as the rest of what she did there

    def test_one_taken_off_leaves_the_others_tied(self):
        self.write(self.alice, "streams", "other", no=22, title="Other", state="idle")
        first = self.linked()
        self.acts(self.alice, "link", work="other")
        self.until(lambda: len(self.links()) == 2)
        self.acts(self.alice, "unlink", link=first["id"])
        self.until(lambda: self.alice.card("w12").get("teamCard") is None)
        self.assertEqual(self.alice.card("other")["teamCard"]["id"], self.card)
        self.write(self.alice, "streams", "other", op="update", state="running")
        self.stands("running", title="Other")

    def test_the_pages_general_address_ties_no_card_either(self):
        tie = {"id": self.card, "link": "work-0123456789"}
        for write in ({"op": "update", "collection": "streams", "doc_id": "w12", "data": {"teamCard": tie}}, {"op": "set", "collection": "streams", "doc_id": "new", "data": {"title": "New", "state": "idle", "teamCard": tie}},
                      {"op": "add", "collection": "streams", "data": {"title": "New", "state": "idle", "teamCard": tie}}):
            self.assertEqual(self.alice.call("POST", "/api/write", {"writes": [write], "page": True})[0], 403, write)
        self.assertFalse([one for one in self.docs(self.alice, "streams").values() if one.get("teamCard")])

    def test_a_change_the_hub_refused_for_good_is_not_sent_again(self):
        store = mock.Mock(docs={"streams": {"w1": {"id": "w1", "data": {"no": 1, "title": "Shop", "state": "running", "teamCard": {"id": "card-1", "link": "work-1"}}}}}, lock=mock.MagicMock())
        link = mock.Mock(store=store)
        link.private_unread.return_value = False
        link.view.return_value, link.read_outbox.return_value = {"cards": {"w1": {}}}, []
        cards = board_links.WorkCards(mock.Mock(link=link, was_backlog=lambda _: False, cards={"card-1": {"card": {"kind": "discussion", "links": [{"id": "work-1", "state": "idle", "private": True}]}}}))
        with mock.patch.object(cards, "queue") as queue, mock.patch.object(cards, "told", return_value={"state": "running", "private": True}) as told:
            cards.follow()
            self.assertEqual(queue.call_count, 1)
            cards.answered({"path": board_links.LINK, "body": {"card": "card-1", "link": "work-1", "clientId": "p", "state": "running", "private": True}}, 400)
            cards.follow(), cards.follow()
            self.assertEqual(queue.call_count, 1)
            told.return_value = {"state": "done", "private": True}  # another state is another change
            cards.follow()
            self.assertEqual(queue.call_count, 2)

    def test_a_card_made_of_a_teammates_note_is_no_work_card(self):
        note = "note-" + self.team(self.blake, "send", to=["alice"], text="Please look at the prices.")["note"]
        self.until(lambda: note in self.docs(self.alice, "streams"))
        self.acts(self.alice, "link", 409, work=note)
        self.team(self.alice, "take", card=note)
        self.assertEqual(self.acts(self.alice, "link", 409, work=note)["error"], "a team card is no work card")

    def test_an_archived_card_that_becomes_private_loses_its_title_and_so_does_a_deleted_one(self):
        self.linked()
        self.write(self.alice, "streams", "w12", op="update", archived=True)
        self.stands("done", private=False, title="Web shop")
        self.write(self.alice, "streams", "w12", op="update", private=True)
        self.stands("done", private=True, title=None, label=None, card=None)
        self.alice.call("POST", "/api/write", {"writes": [{"op": "delete", "collection": "streams", "doc_id": "w12"}], "page": True})
        self.until(lambda: self.links() == [])

    def test_a_link_whose_answer_was_lost_goes_and_comes_again_on_a_real_hub(self):
        """Between her board and the hub stands one that swallows the answer to the first link."""
        import http.server, threading, urllib.error, urllib.request
        lost, port = [], self.hub.port

        class Between(http.server.BaseHTTPRequestHandler):
            def pass_on(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
                request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, self.path), data=body, method=self.command, headers={key: value for key, value in self.headers.items() if key.lower() not in ("host", "content-length", "connection")})
                try:
                    with urllib.request.urlopen(request, timeout=20) as answer:
                        status, said = answer.status, answer.read()
                except urllib.error.HTTPError as refusal:
                    status, said = refusal.code, refusal.read()
                if self.path == "/api/shared/link" and not lost:
                    lost.append(True)
                    self.connection.close()
                    return
                self.send_response(status)
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)
            do_POST = do_GET = pass_on

            def log_message(self, *_):
                pass
        between = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Between)
        threading.Thread(target=between.serve_forever, daemon=True).start()
        self.addCleanup(between.server_close)
        self.addCleanup(between.shutdown)
        path, once = self.alice.board_dir / "team.json", press()
        self.alice.stop()
        team = json.loads(path.read_text())
        path.write_text(json.dumps(dict(team, hub="http://127.0.0.1:%d" % between.server_port)))
        self.alice.start()
        self.until(lambda: self.card in self.rows(self.alice))
        self.acts(self.alice, "link", 502, work="w12", press=once)
        self.assertTrue(lost)
        self.assertIsNone(self.alice.card("w12").get("teamCard"))
        # The hub had taken it. Her board takes it off again, once it reaches the hub.
        self.alice.stop()
        path.write_text(json.dumps(team))
        self.alice.start()
        self.until(lambda: self.links() == [] and not [entry for entry in json.loads((self.alice.board_dir / "outbox.json").read_text())], 20)
        self.acts(self.alice, "link", work="w12", press=once)
        self.stands("idle", title="Web shop")

    def test_the_answer_to_the_sharing_question_tells_the_work_cards_too(self):
        cara = self.joined("Cara")
        self.write(cara, "streams", "c1", no=1, title="Menu for spring", state="idle")
        self.reaches(cara, self.card)
        self.acts(cara, "link", work="c1")
        self.until(lambda: [link["title"] for link in self.links()] == [None])
        self.team(cara, "share", answer="all")
        self.until(lambda: [link["title"] for link in self.links()] == ["Menu for spring"])
        self.team(cara, "share", answer="new-only")
        self.until(lambda: cara.card("c1").get("private") is True and [link["title"] for link in self.links()] == [None])

    def test_a_link_whose_answer_was_lost_leaves_nothing_there_and_can_be_made_again(self):
        """The hub has it, the board does not know, and nobody would follow it: its title would stay for good."""
        shared = mock.Mock(kind_of=lambda _: "discussion")
        cards, store = board_links.WorkCards(shared), mock.Mock(lock=mock.MagicMock())
        shared.link.store, doc = store, {"id": "w1", "data": {"no": 1, "title": "Shop", "state": "idle"}}
        store.get.return_value, store.docs = doc, {"streams": {"w1": doc}}
        shared.held.return_value, shared.press_of.return_value = {"card": {"id": "card-1"}}, "p" * 24
        body, sent = {"card": "card-1", "work": "w1", "press": "p" * 24}, []
        with mock.patch.object(cards, "told", return_value={"state": "idle", "private": True}), mock.patch.object(cards, "queue") as queue:
            shared.to_hub.side_effect = board_shared.Refused(502, board_shared.AWAY)
            with self.assertRaises(board_shared.Refused):
                cards.link(body)
            (path, ref), = [call[0] for call in queue.call_args_list]
            self.assertEqual((path, ref["id"]), (board_links.UNLINK, "card-1"))
            store.write.assert_not_called()
            shared.to_hub.side_effect = lambda act, press, **fields: sent.append((press, fields["link"]))
            cards.link(body), cards.link(body)
        self.assertEqual({link for _, link in sent}, {ref["link"]})
        self.assertEqual(len({press for press, _ in sent}), 2)  # for the hub these are two presses, since the first was undone in between

    def test_what_cannot_be_a_work_card(self):
        self.write(self.alice, "streams", "gone", no=23, title="Old", state="done", archived=True)
        self.write(self.alice, "streams", "repeats", no=24, title="Daily", state="idle", repeat={"every": "daily", "at": "08:00", "tz": "Europe/London", "instructions": "x"})
        for work in ("nothing", None, "gone", "repeats"):
            self.acts(self.alice, "link", 409, work=work)
        self.linked()
        self.assertTrue(self.acts(self.alice, "link", work="w12")["again"])
        other = self.opened(self.alice, "Prices", "Net?")
        self.acts(self.alice, "link", 409, card=other, work="w12")

    def test_no_session_ties_a_card_or_unties_it_and_none_loses_the_tie(self):
        self.write(self.alice, "streams", "other", no=22, title="Other", state="idle")
        refused = lambda *args: self.assertIn("only the person does that", self.alice.cli(*args).stderr, args)
        refused("update", "streams", "other", "--data", json.dumps({"teamCard": {"id": self.card, "link": "work-0123456789"}}))
        refused("set", "streams", "new", "--data", json.dumps({"title": "New", "state": "idle", "teamCard": {"id": self.card, "link": "work-0123456789"}}))
        link = self.linked()
        tie = self.alice.card("w12")["teamCard"]
        refused("update", "streams", "w12", "--data", '{"teamCard": null}')
        refused("update", "streams", "w12", "--data", '{"teamCard": {"id": "another"}}')
        # A session that writes the card whole, from a copy made before.
        self.assertEqual(self.alice.cli("set", "streams", "w12", "--data", json.dumps({"no": 12, "title": "Web shop", "state": "running"})).returncode, 0)
        self.assertEqual((self.alice.card("w12")["teamCard"], link["id"]), (tie, tie["link"]))
        self.stands("running")


class OlderHubTest(TwoBoards):
    """The team's server is still 0.58.0, taken from this repository's history."""

    def setUp(self):
        old = subprocess.run(["git", "-C", str(test_hub.HUB.parent), "show", "dcaf0fa:./river_hub.py"], capture_output=True)
        self.assertEqual(old.returncode, 0, old.stderr)
        folder = Path(tempfile.mkdtemp(prefix="hub-0580-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "river_hub.py").write_bytes(old.stdout)
        older = mock.patch.object(test_hub, "HUB", folder / "river_hub.py")
        older.start()
        self.addCleanup(older.stop)
        super().setUp()

    def test_all_but_no_thanks_works(self):
        self.assertFalse(self.ask_board(self.alice, "list")["declines"])
        self.acts(self.blake, "suggest", text="The calm one.", version=1)
        self.until(lambda: self.whole(self.alice)["suggestions"])
        one = self.whole(self.alice)["suggestions"][0]
        self.acts(self.alice, "decline", 404, suggestion=one["id"])
        self.acts(self.alice, "accept", suggestion=one["id"], version=1)
        self.acts(self.alice, "link", work="w12")
        self.write(self.alice, "streams", "w12", op="update", state="running")
        self.until(lambda: [link["state"] for link in self.whole(self.blake)["links"]] == ["running"])

    def test_who_leaves_takes_the_titles_along_though_this_hub_does_not(self):
        self.team(self.blake, "share", answer="all")
        self.write(self.blake, "streams", "b1", no=1, title="Menu for spring", state="idle")
        self.acts(self.blake, "link", work="b1")
        self.until(lambda: [link["title"] for link in self.whole(self.alice)["links"]] == ["Menu for spring"])
        self.team(self.blake, "leave")
        self.until(lambda: [(link["member"]["name"], link["state"], link["title"], link["label"]) for link in self.whole(self.alice)["links"]] == [("Blake", "idle", None, None)])


if __name__ == "__main__":
    unittest.main()
