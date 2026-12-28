"""Tests of 0.59.0: suggestions to the summary of a discussion, and work cards that come out of one (board_links.py): who may do what, what the hub is told of a
card and when, private ones, and what becomes of the tie when the card, the discussion or the team is gone. Boards and a hub on loopback.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_work_cards_0590.py
"""

import json
import subprocess
import unittest
from unittest import mock

import test_hub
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

    def test_while_the_hub_is_away_the_last_state_waits_and_goes_out_later(self):
        self.linked()
        self.hub.stop()
        self.until(lambda: not self.ask_board(self.alice, "list")["hubOk"], 30)
        waiting = lambda: [entry["body"]["state"] for entry in json.loads((self.alice.board_dir / "outbox.json").read_text()) if entry["path"].endswith("/link")]
        for state in ("running", "blocked", "you"):
            self.write(self.alice, "streams", "w12", op="update", state=state, blocked="Waiting on W3")
            self.until(lambda: waiting() == [state])  # one, the last
        self.write(self.alice, "streams", "other", no=22, title="Other", state="idle")
        self.acts(self.alice, "link", 502, work="other")  # a new tie needs the hub at once
        self.assertNotIn("teamCard", self.alice.card("other"))
        self.hub.restart()
        self.until(lambda: self.links() and self.links()[0]["state"] == "you", 40)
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
        import shutil, tempfile
        from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
