"""Tests that a card the person made private leaves the team and stays away, and that a shared one stays: puts and removals that cross each other,
and cards whose private parent goes. The board's team link alone, with a real store and a stand-in for the team's server.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_private_stays_0590.py
"""

import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "board"))
import board_cards  # noqa: E402
import board_server  # noqa: E402
import board_share  # noqa: E402
import board_team  # noqa: E402


class LinkCase(unittest.TestCase):
    """`cards` is what the team's server holds, `posts` each put and drop it took. `during` runs once, while the next POST of cards is on its way;
    an error it raises is an answer that got lost, and `late` keeps the body, for the test to let it arrive after all."""

    def setUp(self):
        self.board_dir = Path(tempfile.mkdtemp(prefix="private-stays-"))
        self.addCleanup(shutil.rmtree, self.board_dir, ignore_errors=True)
        self.joins()
        self.store = board_server.Store(self.board_dir / "data", self.board_dir / "board.json")
        self.link = board_team.TeamLink(self.store, self.board_dir, lambda: 0)
        self.cards, self.posts, self.asked, self.during, self.late, self.fails = {}, [], [], None, None, {}
        for patched in (mock.patch.object(board_team, "hub_request", self.request), mock.patch.object(board_team, "QUIET_SECONDS", 0)):
            patched.start()
            self.addCleanup(patched.stop)

    def joins(self, token="member-token"):
        (self.board_dir / "team.json").write_text(json.dumps({"hub": "http://127.0.0.1:9", "token": token, "memberId": "a", "name": "A", "role": "member"}))
        (self.board_dir / "team_state.json").write_text(json.dumps({"lastSeq": 0, "visibility": "public", "sharing": {"answer": "all", "at": "x"}}))

    def request(self, hub, token, method, path, body=None, timeout=10):
        self.asked.append(path)
        if path in self.fails:
            return self.fails.pop(path), {"error": "not now"}
        if path == "/api/members":
            return 200, {"team": {"visibility": self.link.visibility()}}
        if path == "/api/cards/mine":
            return 200, {"cards": {card_id: board_share.form_hash(card) for card_id, card in self.cards.items()}}
        if path != "/api/cards" or body.get("reconciled"):
            return 200, {}
        during, self.during = self.during, None
        if during:
            try:
                during()
            except OSError:
                self.late = body
                raise
        return 200, self.takes(body)

    def takes(self, body):
        put = {entry["id"]: entry["card"] for entry in body.get("put", [])}
        self.posts.append((sorted(put), sorted(body["drop"])))
        for card_id in body["drop"]:
            self.cards.pop(card_id, None)
        self.cards.update(put)
        return {"hashes": {card_id: board_share.form_hash(card) for card_id, card in put.items()}, "refused": {}}

    def write(self, card_id, op="update", restore=False, **data):
        self.store.write([{"op": op, "collection": "streams", "doc_id": card_id, "data": data}], restore=restore, by_page=not restore)

    def tick(self, private, card_id="w1"):
        self.write(card_id, private=private)

    def cycle(self):
        """As send_loop runs it."""
        self.link.wake.clear()
        try:
            self.link.send_removals(self.link.team())
            self.link.sync_cards(self.link.team())
        except OSError:
            pass

    def shared(self, *ids):
        """The board has these cards, and the server holds them."""
        for n, card_id in enumerate(ids or ("w1",), 1):
            self.write(card_id, "set", no=n, title=card_id)
        self.link.reconcile_due = True
        self.cycle()
        self.assertEqual(sorted(self.cards), sorted(ids or ("w1",)))
        self.posts.clear()

    def removals(self):
        return self.link.removals()


class CrossingTest(LinkCase):
    def test_a_private_tick_during_the_first_put_holds_against_a_restore(self):
        """The server knows nothing of the card yet, so only the put on its way says that it will be there."""
        def meanwhile():
            self.tick(True)
            self.write("w1", restore=True, private=False)
        self.write("w1", "set", no=1, title="One")
        self.during, self.link.reconcile_due = meanwhile, True
        self.cycle()
        self.assertEqual((sorted(self.cards), self.link.sharing_on()), (["w1"], False))
        self.cycle()
        self.assertEqual(self.cards, {})

    def test_a_put_that_arrives_after_its_removal_goes_at_the_compare_some_minutes_later(self):
        def lost():
            raise TimeoutError("timed out")
        self.write("w1", "set", no=1, title="One")
        self.during = lost
        self.cycle()
        self.tick(True)
        self.cycle()
        self.cycle()
        self.takes(self.late)  # the bytes of the put, after all
        self.cycle()
        self.assertEqual(sorted(self.cards), ["w1"])
        now = board_team.time.monotonic()
        with mock.patch.object(board_team.time, "monotonic", lambda: now + board_team.COMPARE_LATER_SECONDS + 1):
            for _ in range(2):
                self.cycle()
            self.assertEqual(self.cards, {})
            self.asked.clear()
            self.cycle()
            self.assertNotIn("/api/cards/mine", self.asked)  # one more, not one each time

    def test_private_on_and_off_leaves_the_card_with_the_team(self):
        self.shared()
        self.tick(True)
        self.assertEqual(self.removals(), ["w1"])
        self.link.dirty = {}  # as a full compare leaves it that had begun before the ticks
        self.tick(False)
        self.link.dirty = {}
        self.cycle()
        self.assertEqual((sorted(self.cards), self.removals(), self.posts), (["w1"], [], []))

    def test_private_on_and_off_during_the_first_put_does_not_take_the_card_away(self):
        def meanwhile():
            self.tick(True)
            self.tick(False)
        self.write("w1", "set", no=1, title="One")
        self.during = meanwhile
        for _ in range(3):
            self.cycle()
        self.assertEqual((sorted(self.cards), self.removals()), (["w1"], []))
        self.assertEqual([drops for _, drops in self.posts if drops], [])

    def test_private_on_and_off_with_a_change_goes_out_changed(self):
        self.shared()
        self.tick(True)
        self.write("w1", private=False, title="Changed")
        self.link.dirty = {}
        for _ in range(2):
            self.cycle()
        self.assertEqual(self.cards["w1"]["title"], "Changed")

    def test_with_the_question_open_a_card_ticked_off_again_goes_all_the_same(self):
        self.shared()
        self.tick(True)
        self.write("w1", restore=True, title="Restored")
        self.tick(False)
        self.cycle()
        self.assertEqual(self.cards, {})
        self.link.share({"answer": "all"})
        for _ in range(2):
            self.cycle()
        self.assertEqual(sorted(self.cards), ["w1"])

    def test_a_removal_goes_out_between_two_batches_of_a_long_upload(self):
        ids = ["w1", "w2", "w3"]
        for n, card_id in enumerate(ids, 1):
            self.write(card_id, "set", no=n, title=card_id)
        self.during = lambda: self.tick(True)
        with mock.patch.object(board_team, "POST_CARDS_MAX", 1):  # a batch for each card
            self.cycle()
        self.assertEqual(self.posts, [(["w1"], []), ([], ["w1"]), (["w2"], []), (["w3"], [])])
        self.assertEqual(self.link.ledger().get("w1", {}).get("hash"), None)
        self.tick(False)  # the board knows that it is gone, and puts it again
        self.cycle()
        self.assertEqual(sorted(self.cards), ids)

    def test_a_card_that_is_gone_from_the_server_is_not_taken_away_again(self):
        self.shared()
        self.tick(True)
        self.cycle()
        self.write("w1", title="Another title")
        self.assertEqual((self.cards, self.removals()), ({}, []))


class OpenQuestionTest(LinkCase):
    """A restore opened the sharing question, and the server holds a card that is private by now, which the ledger does not know."""

    def setUp(self):
        super().setUp()
        self.shared()
        self.write("w9", "set", restore=True, no=9, title="Nine")
        self.link.ledger = lambda: {}  # nothing is queued by the tick
        self.tick(True)
        del self.link.ledger
        self.link.reconcile_due = True
        self.assertEqual((self.removals(), self.link.sharing_on()), ([], False))

    def test_the_removal_goes_out_at_once_and_not_at_the_senders_next_look(self):
        self.cycle()
        self.assertEqual((self.removals(), self.link.wake.is_set()), (["w1"], True))
        self.cycle()
        self.assertEqual(self.cards, {})

    def test_a_compare_that_failed_is_made_again(self):
        for status in (503, 500):
            self.fails["/api/cards/mine"] = status
            self.cycle()
            self.assertEqual(sorted(self.cards), ["w1"])
        for _ in range(2):
            self.cycle()
        self.assertEqual(self.cards, {})

    def test_a_team_left_meanwhile_is_not_asked(self):
        team = self.link.team()
        self.joins("token-of-the-next-team")
        self.link.update_state(sharing=None, ask="join")
        self.asked.clear()
        self.link.sync_cards(team)
        self.assertNotIn("/api/cards/mine", self.asked)


class NextTeamTest(LinkCase):
    def test_the_next_team_hears_nothing_of_a_put_to_the_last(self):
        def lost():
            raise TimeoutError("timed out")
        self.write("w1", "set", no=1, title="One")
        self.during = lost
        self.cycle()
        with self.link.link_lock:
            self.link.forget()
        self.joins("token-of-the-next-team")
        self.tick(True)
        self.assertEqual((self.removals(), self.link.compare_later), ([], None))


class TwoThreadsTest(LinkCase):
    def test_a_switch_of_the_team_and_a_restore_at_one_moment_both_end(self):
        """The admin's switch reads the cards, and the restore writes the state of the team: each holds one lock and wants the other's."""
        self.write("w1", "set", no=1, title="One", private=False)
        self.link.update_state(sharing=None, ask="join", joining=True)
        reads, writes = threading.Event(), threading.Event()
        ticked, asks = self.link.ticked_public, self.link.ask_after_restore

        def reading():
            reads.set()
            writes.wait(3)
            return ticked()

        def writing():
            writes.set()
            reads.wait(3)
            return asks()
        with mock.patch.object(self.link, "ticked_public", reading), mock.patch.object(self.link, "ask_after_restore", writing):
            both = [threading.Thread(target=self.link.visibility_changed, args=("private",), daemon=True),
                    threading.Thread(target=self.write, args=("w2", "set", True), kwargs={"no": 2, "title": "Two"}, daemon=True)]
            for thread in both:
                thread.start()
            for thread in both:
                thread.join(8)
            self.assertEqual([thread.is_alive() for thread in both], [False, False])
        self.assertTrue(reads.is_set() and writes.is_set())
        self.assertEqual((self.link.visibility(), self.link.sharing_on()), ("private", False))


class ParentGoneTest(LinkCase):
    """w50 is private, w51 lies under it with no tick of its own, and w52 under w51."""

    def setUp(self):
        super().setUp()
        self.write("w50", "set", no=50, title="Fifty", private=True)
        self.write("w51", "set", no=50, sub=1, parent="w50", title="Under it")
        self.write("w52", "set", no=50, sub=2, parent="w51", title="Under that", private=False)

    def delete(self, *ids):
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": card_id} for card_id in ids])

    def card(self, card_id):
        return self.store.get("streams", card_id)["data"]

    def said(self, card_id):
        return [(doc["data"]["who"], doc["data"]["text"]) for doc in self.store.docs["talk"].values() if doc["data"]["stream"] == card_id]

    def upload(self):
        self.link.reconcile_due = True
        for _ in range(2):
            self.cycle()
        return sorted(self.cards)

    def test_a_card_under_a_deleted_private_card_stays_private_and_says_so(self):
        self.write("w60", "set", no=60, title="Another")
        self.delete("w50")
        self.assertEqual((self.card("w51")["private"], self.card("w52")["private"]), (True, False))  # w52 is private through w51
        self.assertEqual((self.said("w51"), self.said("w52")), ([("board", "It was private through W50, which was deleted. It stays private.")], []))
        self.assertEqual(self.upload(), ["w60"])

    def test_a_card_of_the_middle_deleted_leaves_no_line_when_the_one_above_goes_too(self):
        self.delete("w50", "w51")
        self.assertEqual((self.card("w52")["private"], [text for _, text in self.said("w52")]), (True, ["It was private through W50, which was deleted. It stays private."]))
        self.assertEqual(self.upload(), [])

    def test_the_card_between_deleted_alone(self):
        self.delete("w51")
        self.assertEqual((self.card("w52")["private"], self.said("w52")), (True, [("board", "It was private through W50, and it is no longer under that card. It stays private.")]))

    def test_moved_out_or_under_another_card(self):
        self.write("w60", "set", no=60, title="Another")
        writes, _ = board_cards.move_out_writes(self.store.docs["streams"], self.store.get("meta", "board"), "w51")
        self.store.write(writes)
        self.assertEqual((self.card("w51").get("parent"), self.card("w51")["private"], len(self.said("w51"))), (None, True, 1))
        self.tick(False, "w51")  # the person shares it: it is not taken back by the next move
        writes, _ = board_cards.move_under_writes(self.store.docs["streams"], "w51", "w60")
        self.store.write(writes)
        self.assertEqual((self.card("w51")["private"], len(self.said("w51"))), (False, 1))
        self.assertEqual(self.upload(), ["w51", "w52", "w60"])

    def test_what_the_person_shares_on_purpose_is_shared(self):
        self.tick(False, "w50")
        self.delete("w50")
        self.assertEqual((self.card("w51").get("private"), self.said("w51")), (None, []))
        self.assertEqual(self.upload(), ["w51", "w52"])

    def test_made_public_in_the_batch_that_deletes_another_card(self):
        self.write("w60", "set", no=60, title="Another")
        self.store.write([{"op": "update", "collection": "streams", "doc_id": "w50", "data": {"private": False}}, {"op": "delete", "collection": "streams", "doc_id": "w60"}], by_page=True)
        self.assertEqual((self.card("w51").get("private"), self.said("w51")), (None, []))

    def test_a_card_with_its_own_tick_and_a_public_parent_get_nothing(self):
        self.tick(True, "w51")
        self.write("w60", "set", no=60, title="Open")
        self.write("w61", "set", no=60, sub=1, parent="w60", title="Under it")
        self.delete("w50", "w60")
        self.assertEqual((self.said("w51"), self.said("w61"), self.card("w61").get("private")), ([], [], None))

    def test_on_a_private_team_a_card_ticked_public_under_one_with_no_tick(self):
        self.link.update_state(visibility="private")
        self.write("w70", "set", no=70, title="No tick")
        self.write("w71", "set", no=70, sub=1, parent="w70", title="Public", private=False)
        self.delete("w70")
        self.assertEqual((self.card("w71")["private"], len(self.said("w71"))), (True, 1))
        self.assertEqual(self.upload(), [])

    def test_a_restore_keeps_the_snapshots_cards_as_they_were(self):
        """It asks what to share anyway."""
        self.store.write([{"op": "delete", "collection": "streams", "doc_id": "w50"}], restore=True)
        self.assertEqual((self.card("w51").get("private"), self.link.sharing_on()), (None, False))


if __name__ == "__main__":
    unittest.main()
