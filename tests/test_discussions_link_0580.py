"""Tests of the boards behind the discussions of 0.58.0 (board_shared.py): the copy each board keeps, what the page may ask, the way of a
chat line through the outbox, read marks, following and muting, who is named, and what an agent sees of it all. Two or three boards and a hub on loopback.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_discussions_link_0580.py
"""

import http.client
import json
import os
import secrets
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from test_hub import wait_until
from test_notes_clear_0550 import SECRET, NotesCase
import board
import board_shared
import board_team

WORD = "marmalade"  # stands in every text of a colleague here: it must reach no agent


def press():
    return secrets.token_hex(12)


class DiscussionCase(NotesCase):
    def joined(self, name):
        """A member whose board has heard that the hub keeps discussions."""
        member = super().joined(name)
        self.until(lambda: self.ask_board(member, "list")["can"])
        return member

    def ask_board(self, member, act, status=200, origin=True, **body):
        """What the page of this member's board gets for an act on discussions. A browser names the page's address in Origin."""
        connection = http.client.HTTPConnection("127.0.0.1", member.info["port"], timeout=30)
        headers = {"Content-Type": "application/json", "X-Board-Token": member.info["token"]}
        if origin:
            headers["Origin"] = "http://127.0.0.1:" + str(member.info["port"])
        connection.request("POST", "/api/shared/" + act, body=json.dumps(dict({"page": True}, **body)), headers=headers)
        response = connection.getresponse()
        answer = json.loads(response.read())
        connection.close()
        self.assertEqual(response.status, status, answer)
        return answer

    def rows(self, member):
        return {row["id"]: row for row in self.ask_board(member, "list")["cards"]}

    def opened(self, member, title="Which look for the web shop?", text="Two drafts are ready.", **body):
        """The id of a discussion this member opens, once its first line is on every board that runs."""
        card = self.ask_board(member, "create", title=title, text=text, press=press(), **body)["card"]
        if text:
            self.until(lambda: self.rows(member)[card]["lines"] == 1)
        return card

    def reaches(self, member, card, lines=1):
        self.until(lambda: self.rows(member).get(card, {}).get("lines") == lines)
        return self.rows(member)[card]

    def says(self, member, card, text, **body):
        return self.ask_board(member, "line", card=card, text=text, press=press(), **body)

    def texts(self, member, card):
        return [(line["by"]["name"], line["text"]) for line in self.ask_board(member, "read", card=card)["lines"]]


class CopyTest(DiscussionCase):
    def test_a_line_of_one_is_on_the_board_of_the_other(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        row = self.reaches(blake, card)
        self.assertEqual((row["title"], row["state"], row["owner"], row["new"], row["follows"]), ("Which look for the web shop?", "open", {"id": "alice", "name": "Alice"}, 0, False))
        self.says(blake, card, "The second one.")
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.texts(self.alice, card), [("Alice", "Two drafts are ready."), ("Blake", "The second one.")])

    def test_the_copy_is_beside_the_teams_and_is_read_again_at_the_start(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        kept = blake.board_dir / "data" / "team_cards" / (card + ".json")
        self.assertTrue(kept.exists())
        self.assertEqual(kept.stat().st_mode & 0o077, 0)
        self.hub.stop()
        self.restarted(blake)
        answer = self.ask_board(blake, "list")
        self.assertEqual((answer["can"], answer["hubOk"], [row["id"] for row in answer["cards"]]), (True, False, [card]))
        self.assertTrue(answer["fetchedAt"])
        self.assertEqual(self.texts(blake, card), [("Alice", "Two drafts are ready.")])

    def test_what_changed_while_the_board_was_away_is_there_at_the_connect(self):
        blake = self.joined("Blake")
        first, second = self.opened(self.alice), self.opened(self.alice, "Prices", "Net or gross?")
        self.reaches(blake, first), self.reaches(blake, second)
        blake.stop()
        self.says(self.alice, first, "A third draft came.")
        self.ask_board(self.alice, "delete", card=second, press=press())
        self.reaches(self.alice, first, 2)
        blake.start()
        self.reaches(blake, first, 2)
        self.until(lambda: second not in self.rows(blake))
        self.assertFalse((blake.board_dir / "data" / "team_cards" / (second + ".json")).exists())

    def test_only_the_new_lines_are_read_and_after_a_restored_backup_all(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.says(self.alice, card, "One more.")
        self.reaches(blake, card, 2)
        # The hub's data as it was before: other lines stand under the same numbers.
        blake.stop(), self.alice.stop(), self.hub.stop()
        chat = self.hub.data / "shared" / (card + ".jsonl")
        lines = [json.loads(line) for line in chat.read_text().splitlines()]
        lines[1].update(text="Another one.", stamp="another-stamp")
        chat.write_text("".join(json.dumps(line) + "\n" for line in lines))
        self.hub.restart()
        blake.start(), self.alice.start()
        self.until(lambda: ("Alice", "Another one.") in self.texts(blake, card))
        self.assertEqual(len(self.texts(blake, card)), 2)

    def test_a_line_taken_back_loses_its_text_on_every_board_and_only_its_writer_may(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.says(self.alice, card, "And a third.")
        self.reaches(blake, card, 2)
        self.ask_board(blake, "withdraw", 403, card=card, line=1, press=press())
        self.ask_board(self.alice, "withdraw", card=card, line=1, press=press())
        self.until(lambda: self.texts(blake, card)[0] == ("Alice", None))
        self.assertEqual((self.texts(self.alice, card)[0], self.texts(blake, card)[1]), (("Alice", None), ("Alice", "And a third.")))

    def hub_as_before(self, card, lines):
        """The hub's data goes back to a copy in which this chat had so many lines."""
        self.hub.stop()
        chat = self.hub.data / "shared" / (card + ".jsonl")
        chat.write_text("".join(line + "\n" for line in chat.read_text().splitlines()[:lines]))
        self.hub.restart()

    def test_after_a_restored_backup_the_read_mark_is_on_the_last_line_that_is_the_same(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(blake, "mark", card=card, follow=True)
        for n in range(2, 6):
            self.says(self.alice, card, "@Blake, line " + str(n), names=["blake"])
            self.reaches(blake, card, n)
        self.ask_board(blake, "mark", card=card, read=5, names=[2, 3, 4, 5])
        self.assertEqual((self.rows(blake)[card]["read"], self.rows(blake)[card]["named"]), (5, []))
        self.hub_as_before(card, 1)
        self.reaches(blake, card, 1), self.reaches(self.alice, card, 1)
        self.assertEqual(self.rows(blake)[card]["read"], 1)
        self.says(self.alice, card, "@Blake, after it", names=["blake"])
        self.reaches(blake, card, 2)
        row = self.rows(blake)[card]
        self.assertEqual((row["read"], row["new"], row["named"]), (1, 1, [2]))
        self.until(lambda: len((self.docs(blake, "meta").get(board_shared.NAMED) or {}).get("lines") or []) == 1)

    def test_other_lines_under_the_numbers_one_had_read_are_new(self):
        """As when the board heard nothing between the hub's return to a copy and the lines after it."""
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(blake, "mark", card=card, follow=True)
        for n in (2, 3):
            self.says(self.alice, card, "Line " + str(n))
            self.reaches(blake, card, n)
        self.ask_board(blake, "mark", card=card, read=3)
        blake.stop()
        self.hub_as_before(card, 1)
        self.reaches(self.alice, card, 1)
        for n in (2, 3):
            self.says(self.alice, card, "Another line " + str(n))
            self.reaches(self.alice, card, n)
        blake.start()
        self.until(lambda: self.texts(blake, card)[2:] == [("Alice", "Another line 3")])
        self.assertEqual((self.rows(blake)[card]["read"], self.rows(blake)[card]["new"]), (1, 2))

    def test_a_line_taken_back_leaves_the_mark_where_it_is(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.says(self.alice, card, "Two.")
        self.reaches(blake, card, 2)
        self.ask_board(blake, "mark", card=card, read=2)
        self.ask_board(self.alice, "withdraw", card=card, line=2, press=press())
        self.until(lambda: self.texts(blake, card)[1] == ("Alice", None))
        self.assertEqual(self.rows(blake)[card]["read"], 2)

    def test_what_a_deleted_one_leaves_is_who_deleted_it(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(self.alice, "delete", card=card, press=press())
        self.until(lambda: card not in self.rows(blake))
        self.assertEqual(self.ask_board(blake, "list")["gone"], {card: "Alice"})
        self.restarted(blake)
        self.assertEqual(self.ask_board(blake, "list")["gone"], {card: "Alice"})

    def test_a_resync_compares_all_of_them_again(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        link, asked = board_shared.SharedCards.__new__(board_shared.SharedCards), []
        link.compare_all = lambda: asked.append("all")
        team = mock.Mock(shared=link)
        board_team.TeamLink.apply(team, {"type": "resync"})
        self.assertEqual(asked, ["all"])

    def test_what_was_read_of_a_team_the_board_left_meanwhile_is_not_kept(self):
        card = self.opened(self.alice)
        self.reaches(self.alice, card)
        folder = self.alice.board_dir / "data"
        kept = json.loads((folder / "team_cards" / (card + ".json")).read_text())
        link = mock.Mock(board_dir=Path(tempfile.mkdtemp(prefix="left-")), store=None, cache_generation=1)
        shared = board_shared.SharedCards(link)

        def answer(method, path):
            link.cache_generation = 2  # the leave, while the hub answers
            return {"card": kept["card"], "lines": kept["lines"], "next": None, "withdrawn": []} if "card?" in path else {"can": ["shared"], "cards": []}
        link.ask_hub = answer
        for read in (lambda: shared.fetch(card, 1), lambda: shared.read_all(1)):
            link.cache_generation = 1
            with self.assertRaises(board_team.Refused):
                read()
        self.assertEqual((shared.cards, shared.can, list(link.board_dir.rglob("*.json"))), ({}, False, []))

    def test_a_hub_that_cannot_and_a_board_without_a_team_show_nothing(self):
        lone = self.ask_board(self.alice, "list")
        self.assertTrue(lone["can"])
        self.assertFalse(board_shared.hub_can({"hub": "river-hub", "fields": []}))
        self.assertTrue(board_shared.hub_can({"can": ["shared", "thread"]}))
        self.team(self.alice, "leave")
        self.assertEqual(self.ask_board(self.alice, "list")["can"], False)

    def test_a_card_of_another_kind_says_what_it_is(self):
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        made = {}
        for kind, body in (("backlog", {"blocks": []}), ("knowledge", {"sort": "finding", "text": "Searches are slow."})):
            status, made[kind] = self.hub.call("POST", "/api/shared/create", dict({"clientId": press(), "kind": kind, "title": "Faster search"}, **body), token)
            self.assertEqual(status, 200, made[kind])
        card = self.opened(self.alice)
        self.until(lambda: {made["backlog"]["card"], made["knowledge"]["card"]} <= set(self.rows(self.alice)))
        self.assertEqual({card_id: row["kind"] for card_id, row in self.rows(self.alice).items()}, {card: "discussion", made["backlog"]["card"]: "backlog", made["knowledge"]["card"]: "knowledge"})


class PostTest(DiscussionCase):
    def test_the_page_can_have_the_members_read_again(self):
        """The hub tells a board of nobody who joins, and the board reads its members once a minute."""
        self.joined("Blake")
        slow = mock.patch.dict(os.environ, {"RIVER_BOARD_TEAM_POLL_SECONDS": "3600", "RIVER_BOARD_TEAM_POLL_TEAM_SECONDS": "3600"})
        with slow:
            self.restarted(self.alice)
        self.until(lambda: self.alice.team_state() == "connected")
        known = lambda: [one["name"] for one in self.alice.call("GET", "/api/team")[1]["members"] or []]
        self.until(lambda: len(known()) == 2)
        time.sleep(0.5)  # what the connect reads is over
        self.hub.member("Avery")
        self.assertEqual(known(), ["Alice", "Blake"])
        self.assertEqual([one["name"] for one in self.ask_board(self.alice, "people")["members"]], ["Alice", "Avery", "Blake"])
        self.hub.stop()
        self.assertEqual(len(self.ask_board(self.alice, "people")["members"]), 3)  # what the board knows, when the hub is away

    def test_a_title_corrected_after_an_answer_that_was_lost_makes_no_second_card(self):
        once = press()
        first = self.ask_board(self.alice, "create", title="Prises", text="Net or gros?", press=once)["card"]
        again = self.ask_board(self.alice, "create", title="Prices", text="Net or gross?", press=once)["card"]
        self.assertEqual(first, again)
        row = self.reaches(self.alice, first, 2)  # the first line was out already, so the corrected one stands after it
        self.assertEqual((set(self.rows(self.alice)), row["title"]), ({first}, "Prices"))

    def test_a_line_the_hub_took_shows_until_the_copy_has_it(self):
        link = mock.Mock(board_dir=Path(tempfile.mkdtemp(prefix="landed-")), store=None, cache_lock=threading.RLock(), cache={"members": []})
        link.read_outbox.return_value, link.removed.return_value, link.leaving.return_value = [], False, False
        shared = board_shared.SharedCards(link)
        card = {"id": "card-0123", "title": "Prices", "owner": None, "stamp": "one", "createdBy": {"id": "alice", "name": "Alice"}, "createdAt": "2026-12-01T10:00:00Z",
                "summary": {"version": 1, "title": "Prices", "blocks": [], "by": {"id": "alice", "name": "Alice"}, "at": "2026-12-01T10:00:00Z"}}
        shared.cards = {"card-0123": {"card": card, "lines": []}}
        line = {"clientId": press(), "card": "card-0123", "text": "On its way", "names": []}
        shared.took({"clientId": line["clientId"], "path": board_shared.LINE, "body": line})
        self.assertEqual([one["text"] for one in shared.one({"card": "card-0123"})["pending"]], ["On its way"])
        landed = {"id": line["clientId"], "n": 1, "stamp": "two", "by": {"id": "alice", "name": "Alice"}, "at": "2026-12-01T10:00:00Z", "text": "On its way", "names": []}
        link.ask_hub.return_value = {"card": dict(card, kind="discussion", stamp="two"), "lines": [landed], "next": None, "withdrawn": []}
        shared.fetch("card-0123", link.cache_generation)
        found = shared.one({"card": "card-0123"})
        self.assertEqual((found["pending"], len(found["lines"]), shared.landed), ([], 1, {}))

    def test_a_late_answer_to_ones_own_line_does_not_hide_the_next_line_of_another(self):
        """The hub's answer to Alice's line comes after the event of Blake's: before her copy is read again, and while it is."""
        alice, blake = {"id": "alice", "name": "Alice"}, {"id": "blake", "name": "Blake"}
        at, own = "2026-12-01T10:00:00Z", press()
        lines = [{"id": own, "n": 1, "stamp": "one", "by": alice, "at": at, "text": "Two drafts.", "names": []}, {"id": press(), "n": 2, "stamp": "two", "by": blake, "at": at, "text": "The calm one.", "names": []}]
        entry = {"clientId": own, "path": board_shared.LINE, "body": {"clientId": own, "card": "card-0123", "text": "Two drafts.", "names": []}}

        def held(count):
            """The discussion as it was with its first `count` lines."""
            card = {"id": "card-0123", "kind": "discussion", "title": "Prices", "owner": None, "stamp": (["none"] + [line["stamp"] for line in lines])[count], "createdBy": alice, "createdAt": at,
                    "summary": {"version": 1, "title": "Prices", "blocks": [], "by": alice, "at": at}}
            return {"card": card, "lines": lines[:count], "next": None, "withdrawn": []}

        for name, has in (("the copy has her line", 1), ("the copy is being read", 0)):
            with self.subTest(name):
                link = mock.Mock(board_dir=Path(tempfile.mkdtemp(prefix="late-")), store=None, cache_generation=1)
                shared, reads = board_shared.SharedCards(link), []
                shared.cards, shared.all_due = {"card-0123": {key: held(has)[key] for key in ("card", "lines")}}, False
                later = lambda: (shared.heard({"card": "card-0123", "stamp": "two"}), shared.took(entry))

                def answer(method, path):
                    reads.append(path)
                    if has or len(reads) > 1:
                        whole = held(2)
                        return dict(whole, lines=whole["lines"][int(path.partition("&from=")[2] or 1) - 1:])
                    later()  # both arrive while the hub's answer, with her line alone, is on its way
                    return held(1)
                link.ask_hub = answer
                if has:
                    later()
                else:
                    shared.heard({"card": "card-0123", "stamp": "one"})
                shared.follow_hub()
                self.assertEqual([line["text"] for line in shared.cards["card-0123"]["lines"]], ["Two drafts.", "The calm one."])

    def test_the_same_press_makes_one_line_and_one_card(self):
        once = press()
        body = {"title": "Prices", "text": "Net or gross?", "press": once}
        self.assertEqual(self.ask_board(self.alice, "create", **body)["card"], self.ask_board(self.alice, "create", **body)["card"])
        [card] = self.rows(self.alice)
        self.reaches(self.alice, card)
        again = press()
        for _ in range(2):
            self.ask_board(self.alice, "line", card=card, text="Gross.", press=again)
        self.reaches(self.alice, card, 2)
        time.sleep(0.5)
        self.assertEqual([text for _, text in self.texts(self.alice, card)], ["Net or gross?", "Gross."])

    def test_a_line_waits_for_a_hub_that_is_away_and_goes_out_once(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.hub.stop()
        once = press()
        for _ in range(2):
            self.ask_board(self.alice, "line", card=card, text="Written on the train.", press=once)
        shown = self.ask_board(self.alice, "read", card=card)
        self.assertEqual(([line["text"] for line in shown["pending"]], self.rows(self.alice)[card]["pending"], len(shown["lines"])), (["Written on the train."], 1, 1))
        self.restarted(self.alice)
        self.hub.restart()
        self.reaches(blake, card, 2)
        self.until(lambda: self.rows(self.alice)[card]["pending"] == 0)
        self.assertEqual(self.texts(self.alice, card)[1:], [("Alice", "Written on the train.")])

    def test_what_needs_the_hub_at_once_says_so_while_it_is_away(self):
        card = self.opened(self.alice)
        self.hub.stop()
        for act, body in (("summary", {"version": 1, "text": "Two drafts."}), ("close", {"outcome": "The second."}), ("delete", {}), ("withdraw", {"line": 1}), ("create", {"title": "More", "text": "x"})):
            answer = self.ask_board(self.alice, act, 502, card=card, press=press(), **body)
            self.assertEqual(answer["error"], "the team's server does not answer", act)
        self.assertEqual(self.rows(self.alice)[card]["state"], "open")

    def test_a_line_the_hub_refuses_for_good_comes_back_with_its_words(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        # Blake's board is off while the card is deleted, and he writes on it before it hears of that.
        blake.stop()
        self.ask_board(self.alice, "delete", card=card, press=press())
        self.hub.stop()
        blake.start()
        self.says(blake, card, "I like the first.")
        self.hub.restart()
        self.until(lambda: self.ask_board(blake, "list")["refused"])
        [refused] = self.ask_board(blake, "list")["refused"]
        self.assertEqual((refused["text"], refused["title"], "no such team card" in refused["why"]), ("I like the first.", "Which look for the web shop?", True))
        self.until(lambda: card not in self.rows(blake))
        self.ask_board(blake, "drop", press=refused["press"])
        self.assertEqual(self.ask_board(blake, "list")["refused"], [])

    def test_a_line_that_names_somebody_who_left_goes_out_without_the_name(self):
        cara, blake = self.joined("Cara"), self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.hub.stop()
        self.says(blake, card, "@Cara and @Alice, look", names=["cara", "alice"])
        cara.stop()
        self.hub.command("remove", "cara")
        self.hub.restart()
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["lines"][1]["names"], ["alice"])

    def test_a_text_with_a_secret_is_held_until_the_person_says_post_anyway(self):
        card = self.opened(self.alice)
        held = [("line", {"card": card, "text": "The key is " + SECRET}), ("create", {"title": "Keys", "text": SECRET}), ("create", {"title": SECRET, "text": "x"}),
                ("summary", {"card": card, "version": 1, "text": "Use " + SECRET}), ("summary", {"card": card, "version": 1, "text": "x", "title": "Use " + SECRET}), ("close", {"card": card, "outcome": "We use " + SECRET})]
        for act, body in held:
            answer = self.ask_board(self.alice, act, 409, press=press(), **body)
            self.assertTrue(answer["error"].startswith("Not posted: the text looks like it holds "), answer)
            self.assertTrue(answer["held"])
        self.assertEqual((len(self.rows(self.alice)), self.rows(self.alice)[card]["lines"]), (1, 1))
        act, body = held[0]
        answer = self.ask_board(self.alice, act, 409, press=press(), **body)
        self.ask_board(self.alice, act, press=press(), sendAnyway=answer["held"], **body)
        self.reaches(self.alice, card, 2)

    def test_the_boards_own_tokens_never_go_out(self):
        card = self.opened(self.alice)
        token = json.loads((self.alice.board_dir / "team.json").read_text())["token"]
        for secret in (token, self.alice.info["token"]):
            answer = self.ask_board(self.alice, "line", 409, card=card, text="Try " + secret, press=press(), sendAnyway=["anything"])
            self.assertNotIn("held", answer)
            self.assertIn("would let others in", answer["error"])


class OwnerTest(DiscussionCase):
    def test_the_owner_edits_the_summary_and_closes_and_anybody_opens_again(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.assertEqual((self.reaches(blake, card)["leads"], self.rows(self.alice)[card]["leads"]), (False, True))
        self.ask_board(blake, "summary", 403, card=card, version=1, text="Mine.", press=press())
        self.ask_board(blake, "close", 403, card=card, outcome="Mine.", press=press())
        self.ask_board(self.alice, "summary", card=card, version=1, text="Two drafts.\n\n- calm\n- loud", title="The look of the web shop", press=press())
        self.ask_board(self.alice, "close", card=card, outcome="We take the calm one.", press=press())
        self.until(lambda: self.rows(blake)[card]["state"] == "closed")
        row, shown = self.rows(blake)[card], self.ask_board(blake, "read", card=card)["card"]
        self.assertEqual((row["title"], row["outcome"]), ("The look of the web shop", "We take the calm one."))
        self.assertEqual((shown["summary"]["blocks"], shown["summary"]["version"]), ([{"t": "p", "v": "Two drafts.\n\n- calm\n- loud"}], 2))
        # Everybody writes on a closed one too.
        self.says(blake, card, "Fine with me.")
        self.reaches(self.alice, card, 2)
        self.ask_board(blake, "open", card=card, press=press())
        self.until(lambda: self.rows(self.alice)[card]["state"] == "open")

    def test_closing_takes_a_sentence(self):
        card = self.opened(self.alice)
        self.ask_board(self.alice, "close", 400, card=card, outcome="  ", press=press())
        self.assertEqual(self.rows(self.alice)[card]["state"], "open")

    def test_after_a_week_without_the_owner_anybody_may(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.hub.stop()
        record = self.hub.data / "shared" / (card + ".json")
        long_ago = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat(timespec="seconds").replace("+00:00", "Z")
        record.write_text(json.dumps(dict(json.loads(record.read_text()), ownerAt=long_ago)))
        chat = self.hub.data / "shared" / (card + ".jsonl")
        chat.write_text(json.dumps(dict(json.loads(chat.read_text()), at=long_ago, stamp="a-week-later")) + "\n")
        self.hub.restart()
        self.until(lambda: self.rows(blake)[card]["leads"])
        self.ask_board(blake, "close", card=card, outcome="Nobody minds.", press=press())
        self.until(lambda: self.rows(self.alice)[card]["state"] == "closed")

    def test_the_second_of_two_edits_comes_back_with_the_present_text(self):
        card = self.opened(self.alice)
        self.ask_board(self.alice, "summary", card=card, version=1, text="First.", press=press())
        answer = self.ask_board(self.alice, "summary", 409, card=card, version=1, text="Second.", press=press())
        self.assertEqual((answer["present"]["version"], answer["present"]["blocks"], answer["present"]["by"]["name"]), (2, [{"t": "p", "v": "First."}], "Alice"))
        self.ask_board(self.alice, "summary", card=card, version=2, text="First and second.", press=press())
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["card"]["summary"]["version"], 3)

    def test_only_the_owner_or_an_admin_deletes(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.assertEqual((self.reaches(blake, card)["mayDelete"], self.rows(self.alice)[card]["mayDelete"]), (False, True))
        self.says(blake, card, "Me too.")
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.rows(self.alice)[card]["writers"], ["Alice", "Blake"])  # whom the question names
        self.ask_board(blake, "delete", 403, card=card, press=press())
        self.ask_board(self.alice, "delete", card=card, press=press())
        self.until(lambda: self.rows(blake) == {} and self.rows(self.alice) == {})


class MarkTest(DiscussionCase):
    def test_lines_are_new_on_a_card_one_started_wrote_on_or_was_named_in(self):
        cara, blake = self.joined("Cara"), self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.says(blake, card, "The calm one. @Cara?", names=["cara"])
        for member in (self.alice, blake, cara):
            self.reaches(member, card, 2)
        self.assertEqual([(row["follows"], row["new"], row["named"]) for row in (self.rows(one)[card] for one in (self.alice, blake, cara))], [(True, 1, []), (True, 0, []), (True, 1, [2])])
        # Read up to the second line. What comes after it is new again, and one's own line never is.
        self.ask_board(cara, "mark", card=card, read=2, names=[2])
        self.assertEqual((self.rows(cara)[card]["new"], self.rows(cara)[card]["named"]), (0, []))
        self.says(cara, card, "Calm.")
        self.says(blake, card, "Done then.")
        self.reaches(cara, card, 4)
        self.assertEqual((self.rows(cara)[card]["new"], self.rows(cara)[card]["read"]), (1, 2))
        self.restarted(cara)
        self.assertEqual(self.rows(cara)[card]["new"], 1)

    def test_a_card_of_others_has_no_mark_until_one_follows_it(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.assertEqual((self.reaches(blake, card)["new"], self.rows(blake)[card]["follows"]), (0, False))
        self.ask_board(blake, "mark", card=card, follow=True)
        self.assertEqual((self.rows(blake)[card]["new"], self.rows(blake)[card]["follows"]), (0, True))  # what was there before is not news
        self.says(self.alice, card, "A third draft.")
        self.reaches(blake, card, 2)
        self.assertEqual(self.rows(blake)[card]["new"], 1)

    def test_a_line_that_names_one_is_read_alone(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice, text="@Blake?", names=["blake"])
        for n in (2, 3):
            self.says(self.alice, card, "More.")
        self.reaches(blake, card, 3)
        self.ask_board(blake, "mark", card=card, read=3)
        row = self.rows(blake)[card]
        self.assertEqual((row["new"], row["named"]), (0, [1]))
        self.restarted(blake)
        self.ask_board(blake, "mark", card=card, names=[1, 2, 77, "x"])
        self.assertEqual(self.rows(blake)[card]["named"], [])

    def test_a_line_taken_back_is_not_new(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.says(blake, card, "@Alice, one.", names=["alice"])
        self.reaches(self.alice, card, 2)
        self.assertEqual((self.rows(self.alice)[card]["new"], self.rows(self.alice)[card]["named"]), (1, [2]))
        self.reaches(blake, card, 2)  # the page offers it on a line that its own board has
        self.ask_board(blake, "withdraw", card=card, line=2, press=press())
        self.until(lambda: self.rows(self.alice)[card]["new"] == 0)
        self.assertEqual(self.rows(self.alice)[card]["named"], [])

    def test_mute_stops_the_marks_but_not_a_line_that_names_one(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(self.alice, "mark", card=card, mute=True)
        self.says(blake, card, "One.")
        self.reaches(self.alice, card, 2)
        self.assertEqual((self.rows(self.alice)[card]["new"], self.rows(self.alice)[card]["muted"]), (0, True))
        self.says(blake, card, "@Alice, which one?", names=["alice"])
        self.reaches(self.alice, card, 3)
        self.assertEqual((self.rows(self.alice)[card]["new"], self.rows(self.alice)[card]["named"]), (0, [3]))
        self.ask_board(self.alice, "mark", card=card, mute=False)
        self.assertEqual(self.rows(self.alice)[card]["new"], 2)

    def test_a_read_mark_never_goes_back_nor_past_the_last_line(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(blake, "mark", card=card, read=50)
        self.ask_board(blake, "mark", card=card, read=0)
        self.assertEqual(self.rows(blake)[card]["read"], 1)

    def test_one_names_only_people_of_the_team_and_not_oneself(self):
        self.joined("Blake")
        card = self.opened(self.alice)
        self.says(self.alice, card, "@Alice @Blake @Nobody", names=["alice", "blake", "nobody", 7])
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.ask_board(self.alice, "read", card=card)["lines"][1]["names"], ["blake"])


class PhoneTest(DiscussionCase):
    def named(self, member):
        return (self.docs(member, "meta").get(board_shared.NAMED) or {}).get("lines") or []

    def test_a_line_that_names_one_goes_to_the_phone_without_a_word_of_it(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice, text=WORD)
        self.reaches(blake, card)
        self.says(blake, card, WORD)
        self.reaches(self.alice, card, 2)
        self.assertEqual(self.named(self.alice), [])  # a new line alone does not
        self.says(blake, card, "@Alice " + WORD, names=["alice"])
        self.until(lambda: self.named(self.alice))
        [line] = self.named(self.alice)
        self.assertEqual((line["by"], line["told"], set(line)), ("Blake", False, {"id", "by", "at", "told", "pushed"}))
        self.assertEqual(self.alice.cli("push-text", "--named").stdout, "Blake named you in a discussion\n")
        # Once: a later line of somebody else names that one alone.
        self.assertEqual(self.alice.cli("push-text", "--named").stdout, "")
        self.write(self.alice, "meta", "settings", pushNumbersOnly=True)
        self.says(blake, card, "@Alice again " + WORD, names=["alice"])
        self.until(lambda: len(self.named(self.alice)) == 2)
        self.assertEqual(self.alice.cli("push-text", "--named").stdout, "You were named in a discussion\n")
        # Read on the page meanwhile, there is nothing to say.
        self.ask_board(self.alice, "mark", card=card, read=4, names=[3, 4])
        self.assertEqual((self.named(self.alice), self.alice.cli("push-text", "--named").stdout), ([], ""))

    def test_the_line_for_the_phone_names_nobody_it_told_of_before(self):
        cara, blake = self.joined("Cara"), self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card), self.reaches(cara, card)
        self.says(blake, card, "@Alice", names=["alice"])
        self.until(lambda: self.named(self.alice))
        self.assertEqual(self.alice.cli("push-text", "--named").stdout, "Blake named you in a discussion\n")
        self.says(cara, card, "@Alice", names=["alice"])
        self.until(lambda: len(self.named(self.alice)) == 2)
        self.assertEqual(self.alice.cli("push-text", "--named").stdout, "Cara named you in a discussion\n")
        old = {"id": board_shared.NAMED, "lines": [{"id": "a", "by": "Blake", "at": "2026-01-01T00:00:00Z", "told": False, "pushed": False}]}
        self.assertEqual(board_shared.push_line([old]), "")

    def test_a_muted_card_still_tells_the_one_named(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(self.alice, "mark", card=card, mute=True)
        self.says(blake, card, "@Alice?", names=["alice"])
        self.until(lambda: self.named(self.alice))

    def test_the_home_sessions_waiter_wakes_once_and_not_while_the_person_is_at_the_board(self):
        meta = [{"id": board_shared.NAMED, "lines": [{"id": "card-3", "by": "Blake", "at": board_shared.now_text(), "told": False}]}]
        data = {"meta": meta, "streams": [], "items": [], "reads": []}
        woken = board.waiter_wake(data, "home", "home", {})
        self.assertEqual([line["by"] for line in woken[-1]], ["Blake"])
        self.assertIsNone(board.waiter_wake(data, "review", "home", {}))
        self.assertIsNone(board.waiter_wake(data, "home", "home", {}, active=True))
        self.assertIsNone(board.waiter_wake(data, "home", "home", {}, pushes=lambda: False))
        told = board_shared.stamped(meta[0]["lines"], woken[-1], "told")
        self.assertIsNone(board.waiter_wake(dict(data, meta=[dict(meta[0], lines=told)]), "home", "home", {}))
        old = [dict(meta[0], lines=[dict(meta[0]["lines"][0], at="2026-01-01T00:00:00Z")])]
        self.assertIsNone(board.waiter_wake(dict(data, meta=old), "home", "home", {}))

    def test_the_wake_line_names_who_and_nothing_else(self):
        blake = self.joined("Blake")
        waiter = self.waiter(self.alice)
        card = self.opened(self.alice, title=WORD, text=WORD)
        self.reaches(blake, card)
        self.says(blake, card, "@Alice " + WORD, names=["alice"])
        said = waiter.communicate(timeout=30)[0]
        self.assertIn("The person was named in a discussion of the team.", said)
        self.assertIn("push-text --named", said)
        self.assertNotIn(WORD, said)
        self.assertTrue(self.named(self.alice)[0]["told"])

    def waiter(self, member):
        import subprocess, sys
        from test_team import CLI
        process = subprocess.Popen([sys.executable, str(CLI), "--project", str(member.project), "wait", "--session", "home"], stdout=subprocess.PIPE, text=True, env=member.environment())
        self.addCleanup(lambda: (process.poll() is None and process.kill(), process.stdout.close(), process.wait()))
        self.until(lambda: "home" in member.call("GET", "/api/ping")[1]["sessions"])
        return process


class AgentTest(DiscussionCase):
    def test_no_command_and_no_address_for_agents_shows_a_word(self):
        blake = self.joined("Blake")
        card = self.opened(blake, title=WORD, text=WORD)
        self.reaches(self.alice, card)
        self.says(blake, card, "@Alice " + WORD, names=["alice"])
        self.ask_board(blake, "summary", card=card, version=1, text=WORD, press=press())
        self.until(lambda: self.rows(self.alice)[card]["lines"] == 2 and self.ask_board(self.alice, "read", card=card)["card"]["summary"]["version"] == 2)
        for command in (["status"], ["check"], ["list", "streams"], ["snapshot"], ["push-text", "--named"], ["team", "status"], ["doctor"]):
            result = self.alice.cli(*command)
            self.assertNotIn(WORD, result.stdout + result.stderr, command)
        for collection in ("streams", "items", "talk", "meta", "log", "pins", "reads"):
            self.assertNotIn(WORD, json.dumps(self.alice.call("GET", "/api/docs/" + collection + "?whole=1")[1]), collection)
        for path in ("/api/ping", "/api/team", "/api/team/cards", "/api/work", "/api/sessions"):
            self.assertNotIn(WORD, json.dumps(self.alice.call("GET", path)[1]), path)

    def test_nothing_but_the_page_reads_or_posts(self):
        card = self.opened(self.alice, text=WORD)
        for act, body in (("list", {}), ("read", {"card": card}), ("line", {"card": card, "text": "From an agent", "press": press()}), ("create", {"title": "From an agent", "text": "x", "press": press()}), ("mark", {"card": card, "read": 1})):
            for how in ({"origin": False}, {"page": None}):
                answer = self.ask_board(self.alice, act, 403, **dict(body, **how))
                self.assertNotIn(WORD, json.dumps(answer))
        self.assertEqual(self.rows(self.alice)[card]["lines"], 1)
        self.assertEqual(self.alice.call("GET", "/api/shared/list")[0], 404)

    def test_what_the_page_hears_of_a_change_has_no_word_of_it(self):
        blake = self.joined("Blake")
        connection = http.client.HTTPConnection("127.0.0.1", self.alice.info["port"], timeout=10)
        connection.request("GET", "/events?role=page&token=" + self.alice.info["token"])
        response = connection.getresponse()
        self.opened(blake, title=WORD, text=WORD)
        seen = ""
        while "event: shared" not in seen:
            seen += response.readline().decode()
        seen += response.readline().decode()
        connection.close()
        self.assertNotIn(WORD, seen)


class TeamTest(DiscussionCase):
    def test_leaving_takes_the_copy_and_the_marks_away(self):
        blake = self.joined("Blake")
        card = self.opened(self.alice)
        self.reaches(blake, card)
        self.ask_board(blake, "mark", card=card, read=1, follow=True)
        self.team(blake, "leave")
        answer = self.ask_board(blake, "list")
        self.assertEqual((answer["can"], answer["cards"]), (False, []))
        self.assertFalse((blake.board_dir / "data" / "team_cards").exists())
        self.assertFalse((blake.board_dir / board_shared.MARKS_FILE).exists())
        self.ask_board(blake, "line", 409, card=card, text="x", press=press())

    def test_lines_that_were_never_posted_can_be_copied_after_leaving(self):
        card = self.opened(self.alice)
        self.until(lambda: not json.loads((self.alice.board_dir / "outbox.json").read_text()))   # else its first line counts as not posted
        self.alice.stop()
        (self.alice.board_dir / board_shared.MARKS_FILE).write_text(json.dumps({"cards": {}, "refused": [
            {"press": "press-refused", "card": card, "title": "Prices", "text": "One too many", "why": "a card holds at most 2000 lines", "at": "2026-12-01T10:00:00Z"}]}))
        self.alice.start()
        self.until(lambda: self.alice.team_state() == "connected")
        self.hub.stop()
        self.says(self.alice, card, "Still here.")
        self.team(self.alice, "leave")
        left = lambda: self.ask_board(self.alice, "list")["left"]
        self.assertEqual([(one["title"], one["text"]) for one in left()], [("Prices", "One too many"), ("Which look for the web shop?", "Still here.")])
        self.hub.restart()
        self.until(lambda: self.alice.team_state() == "not joined", 40)
        self.restarted(self.alice)
        self.assertEqual(len(left()), 2)
        self.ask_board(self.alice, "drop", press="press-refused")
        self.assertEqual([one["text"] for one in left()], ["Still here."])

    def test_a_line_on_its_way_is_counted_before_one_leaves(self):
        card = self.opened(self.alice)
        self.hub.stop()
        self.says(self.alice, card, "Still here.")
        link = self.alice.call("GET", "/api/team")[1]["link"]
        self.assertEqual((link["posts"], link["unsent"]), (1, 0))
        self.team(self.alice, "leave")  # the hub does not answer: nothing breaks on the way out
        self.assertEqual(self.ask_board(self.alice, "list")["cards"], [])

    def test_the_roster_says_whose_board_shows_discussions(self):
        self.joined("Blake")
        knows = lambda: {one["name"]: one.get("shared") for one in self.alice.call("GET", "/api/team")[1]["members"]}
        self.until(lambda: knows() == {"Alice": True, "Blake": True})
        cara, token = self.hub.member("Cara")
        self.hub.member("Avery")
        self.hub.stream(token, features="cards")  # a board of 0.57
        self.until(lambda: knows() == {"Alice": True, "Blake": True, "Cara": False, "Avery": None})
        self.hub.restart()
        self.until(lambda: knows()["Blake"] is True and knows()["Cara"] is None)  # not heard of since the hub started

    def test_a_board_that_does_not_know_discussions_gets_no_event_of_them(self):
        cara, token = self.hub.member("Cara")
        events, _ = self.hub.stream(token, features="cards")
        self.opened(self.alice)
        time.sleep(0.5)
        self.assertEqual([event for event in events if "shared" in json.dumps(event)], [])


if __name__ == "__main__":
    unittest.main()
