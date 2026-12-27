"""Tests for the cards of a team on the hub (river_hub.py, 0.55.0): discussions, backlog and knowledge, who may do what, the
limits, what is on the disk after a stop, the events, and the notes' `thread` and `ended`. On loopback, standard library only.

Run from the plugin folder:
  python3 -m unittest tests.test_hub_shared_0550
"""

import contextlib
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hub  # noqa: E402
from test_hub import HUB, HubFixture, iso, river_hub, wait_until  # noqa: E402

OLD_HUB = "e1691b3"  # river-board 0.54.0, whose hub knows no team cards
ENTRY = "---\nname: closed-names-are-free\ndescription: The name of a closed session can be used again.\nmetadata:\n  tags: sessions, names\n---\nBecause it is gone.\n"
NEW_BOARD = "cards,shared,thread,ended"


def blocks(text):
    return [{"t": "p", "v": text}]


class SharedTest(unittest.TestCase):
    """Avery (admin), Blake and Casey on one team, on a hub in this process."""

    serve = test_hub.InProcessHubTest.serve

    def setUp(self):
        self.server = self.serve()
        self.presses = itertools.count(1)
        self.tokens = {}
        for name, role in (("Avery", "admin"), ("Blake", "member"), ("Casey", "member")):
            self.join(name, role)

    def join(self, name, role="member"):
        _, token = river_hub.new_invite(self.hub.data, name, role)
        status, answer = self.hub.call("POST", "/join/" + token, {})
        self.assertEqual(status, 200, answer)
        self.tokens[name.lower()] = answer["token"]

    def act(self, who, act, press=None, **body):
        """(status, answer) of one press on a team card."""
        body["clientId"] = press or "press-%06d" % next(self.presses)
        return self.hub.call("POST", "/api/shared/" + act, body, token=self.tokens[who])

    def ok(self, who, act, press=None, **body):
        status, answer = self.act(who, act, press, **body)
        self.assertEqual(status, 200, (who, act, answer))
        return answer

    def refused(self, status, who, act, **body):
        """The answer of a press that is refused with this status, and changed nothing."""
        before = self.files()
        got, answer = self.act(who, act, **body)
        self.assertEqual(got, status, (who, act, answer))
        self.assertEqual(self.files(), before)
        self.assertTrue(answer["error"])
        return answer

    def files(self):
        return {path.name: path.read_bytes() for path in sorted((self.hub.data / "shared").glob("*"))}

    def discussion(self, who="avery", **more):
        return self.ok(who, "create", kind="discussion", title="Names on the page", blocks=blocks("What do we call it?"), **more)["card"]

    def backlog(self, who="avery", state="ready"):
        return self.ok(who, "create", kind="backlog", title="Faster web-shop", blocks=[], state=state)["card"]

    def entry(self, sort="rule", who="avery"):
        return self.ok(who, "create", kind="knowledge", sort=sort, title="Closed names are free", text=ENTRY)["card"]

    def answer(self, card, who="avery", **query):
        path = "/api/shared/card?id=" + card + "".join("&" + key + "=" + str(value) for key, value in query.items())
        status, answer = self.hub.call("GET", path, token=self.tokens[who])
        self.assertEqual(status, 200, answer)
        return answer

    def read(self, card, who="avery"):
        return self.answer(card, who)["card"]

    def listed(self, who="avery"):
        status, answer = self.hub.call("GET", "/api/shared", token=self.tokens[who])
        self.assertEqual(status, 200, answer)
        return {card["id"]: card for card in answer["cards"]}

    def restart(self):
        self.server.hub = river_hub.Hub(self.hub.data)

    def silent(self, card, days):
        """Puts the owner's last sign on the card this many days back."""
        self.server.hub.shared.cards[card]["ownerAt"] = iso(datetime.now(timezone.utc) - timedelta(days=days))

    def leave(self, who):
        self.assertEqual(self.hub.call("POST", "/api/leave", {}, token=self.tokens[who])[0], 200)

    def events(self, member_id, kind="shared"):
        path = self.hub.data / "events" / (member_id + ".jsonl")
        found = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [event for event in found if event["type"] == kind]


class DiscussionTest(SharedTest):
    def test_open_write_close_and_open_again(self):
        card = self.discussion()
        made = self.read(card, "blake")
        self.assertEqual((made["kind"], made["title"], made["state"], made["owner"], made["rev"], made["summary"]["version"], made["summary"]["blocks"]),
                         ("discussion", "Names on the page", "open", {"id": "avery", "name": "Avery"}, 1, 1, blocks("What do we call it?")))
        said = self.ok("blake", "line", card=card, text="Tab, I would say", names=["avery", "avery"])
        self.assertEqual((said["n"], said["rev"]), (1, 2))
        self.ok("casey", "line", card=card, text="Or view")
        self.ok("avery", "state", card=card, state="closed", outcome="We call it  a tab.")
        closed = self.answer(card)
        self.assertEqual((closed["card"]["state"], closed["card"]["outcome"], closed["card"]["lines"]), ("closed", "We call it a tab.", 2))
        self.assertEqual([(line["n"], line["by"]["name"], line["text"], line["names"]) for line in closed["lines"]],
                         [(1, "Blake", "Tab, I would say", ["avery"]), (2, "Casey", "Or view", [])])
        self.ok("casey", "line", card=card, text="Good")  # the chat goes on
        self.ok("casey", "state", card=card, state="open")  # anybody opens it again
        self.assertEqual((self.read(card)["state"], self.read(card)["rev"]), ("open", 6))

    def test_closing_takes_one_sentence(self):
        card = self.discussion()
        for outcome in (None, "", "  ", 5, "x" * 501):
            self.refused(400, "avery", "state", card=card, state="closed", outcome=outcome)
        self.refused(409, "avery", "state", card=card, state="open")  # it is open
        for state in ("ready", "in use", "done", None, ["open"]):
            self.refused(400, "avery", "state", card=card, state=state)
        for act in ("take", "giveback", "done"):
            self.refused(409, "avery", act, card=card)

    def test_lines_from_a_number_on_and_what_was_withdrawn(self):
        card = self.discussion()
        for n in range(1, 6):
            self.ok("blake", "line", card=card, text="Line " + str(n))
        self.assertEqual([line["n"] for line in self.answer(card, **{"from": 4})["lines"]], [4, 5])
        self.assertEqual(self.answer(card, **{"from": 6})["lines"], [])
        self.ok("blake", "withdraw", card=card, line=2)
        self.assertEqual(self.answer(card, **{"from": 6})["withdrawn"], [2])
        for wrong in ("0", "x", "-1", "9999999"):
            self.assertEqual(self.hub.call("GET", "/api/shared/card?id=" + card + "&from=" + wrong, token=self.tokens["blake"])[0], 400, wrong)

    def test_a_long_chat_comes_in_parts(self):
        card = self.discussion()
        with mock.patch.object(river_hub, "SHARED_ANSWER_MAX", 2500):
            for n in range(5):
                self.ok("blake", "line", card=card, text="x" * 1000)
            first = self.answer(card)
            self.assertEqual(([line["n"] for line in first["lines"]], first["next"]), ([1, 2], 3))
            last = self.answer(card, **{"from": 5})
            self.assertEqual(([line["n"] for line in last["lines"]], last["next"]), ([5], None))

    def test_a_line_is_withdrawn_by_its_writer_or_an_admin(self):
        card = self.discussion("blake")
        self.ok("casey", "line", card=card, text="SECRET-WORD one", names=["blake"])
        self.ok("casey", "line", card=card, text="SECRET-WORD two")
        self.refused(403, "blake", "withdraw", card=card, line=1)  # the card's owner is not an admin
        self.ok("casey", "withdraw", card=card, line=1)
        self.ok("avery", "withdraw", card=card, line=2)
        lines = self.answer(card)["lines"]
        self.assertEqual([(line["text"], line["names"], line["by"]["id"], line["withdrawn"]["by"]["id"]) for line in lines],
                         [(None, [], "casey", "casey"), (None, [], "casey", "avery")])
        for line in (0, 3, "1", None, True):
            self.refused(404, "casey", "withdraw", card=card, line=line)
        self.restart()
        self.assertEqual(self.answer(card)["withdrawn"], [1, 2])
        for path in self.hub.data.rglob("*"):
            if path.is_file():
                self.assertNotIn("SECRET-WORD", path.read_text(encoding="utf-8"), path.name)


class OwnerTest(SharedTest):
    def test_the_summary_and_closing_are_the_owners(self):
        card = self.discussion()
        self.refused(403, "blake", "summary", card=card, version=1, blocks=blocks("Mine"))
        self.refused(403, "blake", "state", card=card, state="closed", outcome="Done.")
        self.refused(403, "blake", "owner", card=card, to="blake")
        self.ok("avery", "summary", card=card, version=1, blocks=blocks("Second"), title="Better names")
        now = self.read(card)
        self.assertEqual((now["title"], now["summary"]["version"], now["summary"]["blocks"], now["summary"]["by"]["id"]), ("Better names", 2, blocks("Second"), "avery"))

    def test_an_edit_names_the_version_it_began_from(self):
        card = self.discussion()
        self.ok("avery", "summary", card=card, version=1, blocks=blocks("Second"))
        for version in (1, 3, None, "2", True):
            answer = self.refused(409, "avery", "summary", card=card, version=version, blocks=blocks("Late"))
            self.assertEqual((answer["present"]["version"], answer["present"]["blocks"]), (2, blocks("Second")))

    def test_after_seven_days_without_a_sign_every_member_may(self):
        card = self.discussion()
        self.silent(card, 6.9)
        self.refused(403, "blake", "summary", card=card, version=1, blocks=blocks("Mine"))
        self.silent(card, 7.1)
        self.ok("blake", "summary", card=card, version=1, blocks=blocks("Mine"))
        self.assertEqual(self.read(card)["owner"]["id"], "avery")  # it stays Avery's
        self.ok("avery", "line", card=card, text="I am back")  # a sign
        self.refused(403, "blake", "summary", card=card, version=2, blocks=blocks("Mine again"))
        self.silent(card, 7.1)
        self.ok("avery", "summary", card=card, version=2, blocks=blocks("Mine"))  # another sign
        self.refused(403, "blake", "state", card=card, state="closed", outcome="A tab.")
        self.silent(card, 7.1)
        self.ok("blake", "state", card=card, state="closed", outcome="A tab.")

    def test_a_line_of_the_owner_is_a_sign_after_a_restart_too(self):
        card = self.discussion()
        self.silent(card, 9)
        self.ok("blake", "summary", card=card, version=1, blocks=blocks("Mine"))  # writes the old sign to the file
        self.ok("avery", "line", card=card, text="I am back")
        self.restart()
        self.refused(403, "blake", "summary", card=card, version=2, blocks=blocks("Mine again"))

    def test_the_ownership_is_handed_over(self):
        card = self.discussion()
        for to in ("nobody", None, ["blake"], ""):
            self.refused(400, "avery", "owner", card=card, to=to)
        self.silent(card, 6)
        self.ok("avery", "owner", card=card, to="blake")
        self.assertEqual(self.read(card)["owner"], {"id": "blake", "name": "Blake"})
        self.refused(403, "avery", "summary", card=card, version=1, blocks=[])  # an admin owns no more than others
        self.ok("blake", "summary", card=card, version=1, blocks=[])

    def test_a_card_whose_owner_left_is_everybodys(self):
        card = self.discussion("blake")
        self.ok("blake", "line", card=card, text="Bye")
        self.leave("blake")
        now = self.answer(card)
        self.assertEqual((now["card"]["owner"], now["card"]["createdBy"], now["lines"][0]["by"]), (None, {"id": "blake", "name": "Blake"}, {"id": "blake", "name": "Blake"}))
        self.ok("casey", "summary", card=card, version=1, blocks=blocks("Mine"))
        self.ok("casey", "owner", card=card, to="casey")
        self.refused(403, "avery", "summary", card=card, version=2, blocks=[])

    def test_a_suggestion_is_taken_over_by_the_owner(self):
        card = self.discussion()
        first = self.ok("blake", "suggest", card=card, version=1, blocks=blocks("Draft"))["suggestion"]
        second = self.ok("blake", "suggest", card=card, version=1, blocks=blocks("Better"), title="New title")["suggestion"]
        self.ok("casey", "suggest", card=card, version=1, blocks=blocks("Other"))
        waiting = self.read(card)["suggestions"]
        self.assertEqual([(one["by"]["id"], one["blocks"]) for one in waiting], [("blake", blocks("Better")), ("casey", blocks("Other"))])  # one each
        self.refused(404, "avery", "accept", card=card, version=1, suggestion=first)  # replaced meanwhile: never another text than the one read
        self.refused(403, "blake", "accept", card=card, version=1, suggestion=second)
        self.assertEqual(self.refused(409, "avery", "accept", card=card, version=2, suggestion=second)["present"]["version"], 1)
        self.ok("avery", "accept", card=card, version=1, suggestion=second)
        now = self.read(card)
        self.assertEqual((now["title"], now["summary"]["version"], now["summary"]["blocks"], now["summary"]["by"]["id"], now["summary"]["takenOverBy"]["id"]),
                         ("New title", 2, blocks("Better"), "blake", "avery"))
        self.assertEqual([one["by"]["id"] for one in now["suggestions"]], ["casey"])
        self.assertEqual(now["owner"]["id"], "avery")

    def test_a_suggestion_is_withdrawn_by_its_writer_or_an_admin(self):
        card = self.discussion("blake")
        for who in ("casey", "avery"):
            wanted = self.ok("casey", "suggest", card=card, version=1, blocks=blocks("SECRET-WORD"))["suggestion"]
            self.refused(403, "blake", "withdraw", card=card, suggestion=wanted)
            self.ok(who, "withdraw", card=card, suggestion=wanted)
            self.assertEqual(self.read(card)["suggestions"], [])
        self.assertNotIn(b"SECRET-WORD", b"".join(self.files().values()))
        for version in (0, 2, "1", None):
            self.refused(400, "casey", "suggest", card=card, version=version, blocks=[])


class BacklogTest(SharedTest):
    def test_idea_ready_taken_done(self):
        card = self.backlog(state="idea")
        self.refused(409, "blake", "take", card=card)
        self.ok("casey", "state", card=card, state="ready")
        answer = self.ok("blake", "take", card=card)
        self.assertEqual((answer["state"], answer["taker"]["id"]), ("taken", "blake"))
        taker = self.read(card)["taker"]
        self.assertEqual((taker["id"], taker["name"]), ("blake", "Blake"))
        refused = self.refused(409, "casey", "take", card=card)
        self.assertEqual(refused["taker"], taker)
        self.assertIn("Blake has it since " + taker["at"], refused["error"])
        for who in ("casey", "avery"):  # the owner of the card, too
            self.refused(403, who, "done", card=card)
            self.refused(403, who, "giveback", card=card)
        self.refused(409, "casey", "state", card=card, state="ready")  # no way around the taker
        self.ok("blake", "giveback", card=card)
        self.assertEqual((self.read(card)["state"], self.read(card)["taker"]), ("ready", None))
        self.ok("casey", "take", card=card)
        self.ok("casey", "done", card=card)
        self.assertEqual((self.read(card)["state"], self.read(card)["taker"]["id"]), ("done", "casey"))
        self.refused(409, "blake", "take", card=card)
        self.ok("casey", "take", card=card)  # its work card was opened again
        self.ok("casey", "done", card=card)
        self.ok("blake", "state", card=card, state="ready")
        self.assertIsNone(self.read(card)["taker"])
        self.refused(409, "blake", "done", card=card)
        self.refused(409, "blake", "giveback", card=card)

    def test_two_take_it_at_the_same_moment(self):
        card, answers = self.backlog(), []
        press = threading.Barrier(2)

        def take(who):
            press.wait()
            answers.append((self.act(who, "take", card=card)[0], who))
        both = [threading.Thread(target=take, args=(who,)) for who in ("blake", "casey")]
        for one in both:
            one.start()
        for one in both:
            one.join(10)
        self.assertEqual(sorted(status for status, _ in answers), [200, 409])
        self.assertEqual(self.read(card)["taker"]["id"], min(answers)[1])

    def test_what_a_member_who_left_had_taken_is_ready_again(self):
        for act, state in (("done", "done"), ("giveback", "ready"), ("take", "taken")):
            with self.subTest(act):
                self.join("Devon")
                card = self.backlog()
                self.ok("devon", "take", card=card)
                self.leave("devon")
                now = self.listed()[card]
                self.assertEqual((now["state"], now["taker"]["name"]), ("ready", "Devon"))  # the name stays beside it
                self.ok("casey", act, card=card)  # anyone says that it was done after all, or takes it
                self.assertEqual(self.read(card)["state"], state)

    def test_a_removal_under_an_older_hub_counts_at_the_next_start(self):
        card, mine = self.backlog(), self.discussion("blake")
        self.ok("blake", "take", card=card)
        river_hub.remove_member(self.hub.data, "blake")
        path = self.hub.data / "removed" / "blake.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), settled=True)))  # as the older hub leaves it
        self.restart()
        self.assertEqual((self.read(card)["state"], self.read(mine)["owner"]), ("ready", None))

    def test_a_work_card_is_linked_by_its_own_board(self):
        card = self.backlog()
        self.refused(403, "blake", "link", card=card, link="link-000001", workCard="w12", label="W12", title="Faster", state="running")
        self.ok("blake", "take", card=card)
        self.ok("blake", "link", card=card, link="link-000001", workCard="w12", label="W12", title="Faster", state="running")
        self.ok("blake", "link", card=card, link="link-000001", workCard="w12", label="W12", title="Faster still", state="done")
        [link] = self.read(card)["links"]
        self.assertEqual({key: link[key] for key in ("id", "member", "card", "label", "title", "state", "private")},
                         {"id": "link-000001", "member": {"id": "blake", "name": "Blake"}, "card": "w12", "label": "W12", "title": "Faster still", "state": "done", "private": False})
        self.refused(403, "casey", "link", card=card, link="link-000001", state="idle", private=True)  # not theirs
        self.ok("blake", "giveback", card=card)
        self.ok("blake", "link", card=card, link="link-000001", state="idle", private=True)  # one's own goes on
        for bad in ({"state": 5}, {"state": "x" * 21}, {"label": "x" * 21}, {"title": None}, {"workCard": "../x"}, {"link": "short"}, {"link": None}, {"private": "yes"}):
            self.refused(400, "blake", "link", **dict({"card": card, "link": "link-000001", "workCard": "w12", "label": "W12", "title": "T", "state": "done"}, **bad))

    def test_a_private_work_card_shows_its_state_alone(self):
        card = self.discussion()
        for private in (False, True):
            self.ok("blake", "link", card=card, link="link-000001", workCard="SECRET-WORD-id", label="SECRET-WORD", title="SECRET-WORD", state="running", private=private)
        [link] = self.read(card)["links"]
        self.assertEqual((link["card"], link["label"], link["title"], link["state"], link["private"]), (None, None, None, "running", True))
        self.assertNotIn(b"SECRET-WORD", b"".join(self.files().values()))


class KnowledgeTest(SharedTest):
    def test_a_rule_waits_for_a_second_yes(self):
        card = self.entry()
        now = self.read(card)
        self.assertEqual((now["sort"], now["state"], now["inUse"], now["summary"]["text"]), ("rule", "waiting", None, ENTRY))
        self.refused(403, "avery", "state", card=card, state="in use", version=1)  # its author
        for version in (None, 2, "1"):  # a yes to another text than the present one
            self.assertEqual(self.refused(409, "blake", "state", card=card, state="in use", version=version)["present"]["text"], ENTRY)
        self.ok("blake", "state", card=card, state="in use", version=1)
        now = self.read(card)
        self.assertEqual((now["state"], now["inUse"], now["summary"]["yes"]["id"]), ("in use", 1, "blake"))

    def test_a_new_version_of_a_rule_waits_again_and_the_old_one_stays_in_use(self):
        card = self.entry()
        self.ok("blake", "state", card=card, state="in use", version=1)
        wanted = self.ok("blake", "suggest", card=card, version=1, text=ENTRY + "More.\n")["suggestion"]
        self.ok("avery", "accept", card=card, version=1, suggestion=wanted)
        now = self.answer(card, version=1)
        self.assertEqual((now["card"]["state"], now["card"]["inUse"], now["card"]["summary"]["version"]), ("waiting", 1, 2))
        self.assertEqual((now["version"]["text"], now["version"]["yes"]["id"]), (ENTRY, "blake"))
        self.refused(403, "blake", "state", card=card, state="in use", version=2)  # Blake wrote this version
        self.ok("avery", "state", card=card, state="in use", version=2)
        self.assertEqual((self.read(card)["state"], self.read(card)["inUse"]), ("in use", 2))

    def test_the_other_sorts_are_in_use_at_once(self):
        for sort in ("decision", "recipe", "finding"):
            card = self.entry(sort)
            self.assertEqual((self.read(card)["state"], self.read(card)["inUse"]), ("in use", 1))
            self.ok("avery", "summary", card=card, version=1, text=ENTRY + sort)
            self.assertEqual((self.read(card)["state"], self.read(card)["inUse"]), ("in use", 2))

    def test_old_and_back(self):
        rule, finding = self.entry(), self.entry("finding")
        self.refused(403, "blake", "state", card=finding, state="old")
        for card in (rule, finding):
            self.ok("avery", "state", card=card, state="old")
            self.assertEqual(self.read(card)["state"], "old")
        self.refused(409, "blake", "state", card=rule, state="in use", version=1)  # a yes does not bring an old one back
        self.refused(403, "blake", "state", card=finding, state="in use")
        self.ok("avery", "state", card=finding, state="in use")
        self.ok("avery", "state", card=rule, state="waiting")
        self.ok("blake", "state", card=rule, state="in use", version=1)
        self.ok("avery", "state", card=rule, state="old")
        self.ok("avery", "state", card=rule, state="in use")  # this version has its second yes
        self.refused(409, "avery", "state", card=finding, state="waiting")

    def test_every_version_of_an_entry_stays_and_twenty_of_a_summary(self):
        entry, card = self.entry("decision"), self.discussion()
        for n in range(1, 25):
            self.ok("avery", "summary", card=entry, version=n, text="Version " + str(n + 1))
            self.ok("avery", "summary", card=card, version=n, blocks=blocks("Version " + str(n + 1)))
        self.restart()
        self.assertEqual([one["version"] for one in self.read(entry)["versions"]], list(range(1, 25)))
        self.assertEqual([one["version"] for one in self.read(card)["versions"]], list(range(5, 25)))
        self.assertEqual(self.answer(entry, version=1)["version"]["text"], ENTRY)
        self.assertEqual(self.answer(entry, version=25)["version"]["text"], "Version 25")
        self.assertNotIn("text", self.read(entry)["versions"][0])  # their texts one at a time
        self.assertNotIn("presses", self.read(entry))
        for card_id, wrong in ((card, "4"), (entry, "26"), (entry, "0")):
            self.assertEqual(self.hub.call("GET", "/api/shared/card?id=" + card_id + "&version=" + wrong, token=self.tokens["blake"])[0], 404)

    def test_what_an_entry_needs(self):
        good = {"kind": "knowledge", "sort": "rule", "title": "T", "text": ENTRY}
        for bad in ({"sort": None}, {"sort": "law"}, {"sort": ["rule"]}, {"text": ""}, {"text": None}, {"text": blocks("x")}, {"title": " "}, {"title": 5}, {"title": "x" * 501}, {"kind": "note"}, {"kind": {}}):
            self.refused(400, "avery", "create", **dict(good, **bad))
        for bad in ({"blocks": "x"}, {"blocks": [{"t": "script", "v": "x"}]}, {"blocks": [{"t": "p"}]}, {"blocks": blocks("x") * 201}, {"sort": "rule"}, {"state": "closed"}):
            self.refused(400, "avery", "create", **dict({"kind": "discussion", "title": "T", "blocks": []}, **bad))
        self.refused(400, "avery", "create", kind="backlog", title="T", blocks=[], state="done")


class LimitTest(SharedTest):
    def test_a_card_with_its_summary(self):
        big, room = blocks("x" * 60000), blocks("x" * 70000)
        self.refused(413, "avery", "create", kind="discussion", title="T", blocks=room)
        card = self.ok("avery", "create", kind="discussion", title="T", blocks=big)["card"]
        self.assertIn("at most 64 KB", self.refused(413, "avery", "summary", card=card, version=1, blocks=room)["error"])
        self.refused(413, "blake", "suggest", card=card, version=1, blocks=room)
        for n in range(200):
            status, answer = self.act("blake", "link", card=card, link="link-%06d" % n, workCard="w" + str(n), label="W1", title="x" * 500, state="idle")
            if status != 200:
                break
        self.assertEqual((status, n > 3), (413, True), answer)
        self.ok("avery", "state", card=card, state="closed", outcome="x" * 500)  # a full card can still be closed

    def test_a_line(self):
        card = self.discussion()
        for text in ("x" * 20001, "", "  ", None, 5, "\ud800"):
            self.refused(400, "blake", "line", card=card, text=text)
        self.ok("blake", "line", card=card, text="x" * 20000)
        for names in (["nobody"], "avery", [5], [["avery"]]):
            self.refused(400, "blake", "line", card=card, text="Hi", names=names)

    def test_the_lines_of_a_card(self):
        card = self.discussion()
        with mock.patch.object(river_hub, "SHARED_LINES_MAX", 3):
            for n in range(3):
                self.ok("blake", "line", card=card, text="Line")
            self.assertIn("at most 3 lines", self.refused(409, "blake", "line", card=card, text="One more")["error"])
            self.ok("blake", "withdraw", card=card, line=1)
        self.assertEqual(river_hub.SHARED_LINES_MAX, 2000)

    def test_the_cards_of_a_team(self):
        with mock.patch.object(river_hub, "SHARED_CARDS_MAX", 2):
            self.discussion(), self.backlog()
            self.assertIn("at most 2 cards", self.refused(409, "blake", "create", kind="discussion", title="T", blocks=[])["error"])
        self.assertEqual(river_hub.SHARED_CARDS_MAX, 2000)

    def test_the_bytes_of_a_team(self):
        card = self.discussion()
        self.ok("blake", "line", card=card, text="x" * 5000)
        self.restart()  # counted again from the disk
        with mock.patch.object(river_hub, "SHARED_BYTES_MAX", 12000):
            self.ok("blake", "line", card=card, text="x" * 5000)
            self.assertIn("hold at most", self.refused(413, "blake", "line", card=card, text="x" * 5000)["error"])
            for act, body in (("create", {"kind": "discussion", "title": "T"}), ("summary", {"card": card, "version": 1}), ("suggest", {"card": card, "version": 1})):
                self.refused(413, "avery", act, blocks=blocks("x" * 5000), **body)
            self.ok("avery", "state", card=card, state="closed", outcome="Full.")
            self.ok("blake", "withdraw", card=card, line=1)  # makes room
            self.ok("blake", "line", card=card, text="x" * 4000)
        with mock.patch.object(river_hub, "SHARED_BYTES_MAX", 100):
            self.refused(413, "blake", "link", card=card, link="link-000001", state="idle", private=True)
        self.assertEqual(river_hub.SHARED_BYTES_MAX, 50 * 1024 * 1024)


class DiskTest(SharedTest):
    def test_a_press_that_comes_again_changes_nothing(self):
        """Once with the answer the hub kept, once as after a stop between the card's write and the answer's."""
        card, task = self.discussion(), self.backlog()
        presses = [("create", {"kind": "discussion", "title": "T", "blocks": []}), ("line", {"card": card, "text": "Hi"}), ("withdraw", {"card": card, "line": 1}),
                   ("summary", {"card": card, "version": 1, "blocks": blocks("Second")}), ("suggest", {"card": card, "version": 2, "blocks": []}), ("state", {"card": card, "state": "closed", "outcome": "So."}),
                   ("take", {"card": task}), ("link", {"card": task, "link": "link-000001", "state": "idle", "private": True}), ("done", {"card": task}), ("owner", {"card": card, "to": "blake"})]
        for n, (act, body) in enumerate(presses):
            press = "again-%04d" % n
            first = self.ok("avery", act, press, **body)
            after = self.files()
            with self.subTest(act):
                self.assertEqual(self.ok("avery", act, press, **body), first)
                (self.hub.data / "clients" / "avery.json").unlink()
                self.restart()
                self.assertEqual(self.ok("avery", act, press, **body), first)
                self.assertEqual(self.files(), after)
        # The id of another member's press gives nothing away and overwrites nothing.
        self.refused(409, "blake", "create", press="again-0000", kind="discussion", title="Mine", blocks=[])
        self.refused(409, "blake", "create", press="AGAIN-0000", kind="discussion", title="Mine", blocks=[])
        self.refused(409, "blake", "line", press="again-0001", card=card, text="Mine")

    def test_everything_is_there_after_a_restart(self):
        card, task, rule = self.discussion(), self.backlog(), self.entry()
        self.ok("blake", "line", card=card, text="Gr\u00fc\u00dfe\u2028and\u0085more\nlines", names=["avery"])
        self.ok("blake", "take", card=task)
        self.ok("casey", "line", card=task, text="Good luck")
        before = [self.listed()] + [self.answer(one) for one in (card, task, rule)]
        self.assertEqual({one["rev"] for one in before[0].values()}, {1, 2, 3})
        self.restart()
        self.assertEqual([self.listed()] + [self.answer(one) for one in (card, task, rule)], before)
        self.assertEqual(self.ok("casey", "line", card=card, text="Next")["rev"], 3)

    def test_a_write_that_fails_leaves_the_card_as_it_was(self):
        card = self.discussion()
        self.ok("blake", "line", card=card, text="First")
        before = (self.answer(card), self.files())
        for name, act, body in (("write_json", "summary", {"version": 1, "blocks": []}), ("write_lines", "withdraw", {"line": 1}), ("append_line", "line", {"text": "Second"})):
            who = "avery" if act != "line" else "blake"
            with mock.patch.object(river_hub, name, side_effect=OSError(28, "No space left on device")), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(Exception):
                    self.act(who, act, card=card, **body)
            self.assertEqual((self.answer(card), self.files()), before, act)

    def test_a_torn_append_is_taken_back(self):
        card = self.discussion()
        self.ok("blake", "line", card=card, text="First")
        path = self.hub.data / "shared" / (card + ".jsonl")
        with path.open("ab") as file:
            file.write(b'{"id": "torn-0001", "n": 2, "te')  # the machine stopped in the middle
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.restart()
        self.assertIn("skipped 1 unreadable line(s) in shared/" + card + ".jsonl", said.getvalue())
        self.assertNotIn("torn", said.getvalue())
        self.assertEqual(self.ok("blake", "line", card=card, text="Second")["n"], 2)
        with contextlib.redirect_stderr(io.StringIO()):
            self.restart()
        self.assertEqual([(line["n"], line["text"]) for line in self.answer(card)["lines"]], [(1, "First"), (2, "Second")])

    def test_a_damaged_card_stops_neither_the_hub_nor_the_others(self):
        card, other = self.discussion(), self.backlog()
        (self.hub.data / "shared" / (card + ".json")).write_text('{"id": "SECRET-WORD')
        (self.hub.data / "shared" / "strange-card.json").write_text(json.dumps(dict(self.server.hub.shared.cards[other], id="strange-card", kind="later")))
        (self.hub.data / "shared" / "short-card.json").write_text(json.dumps({"id": "short-card", "kind": "backlog"}))
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.restart()
        self.assertEqual(list(self.listed()), [other])
        self.assertIn("shared/" + card + ".json", said.getvalue())
        self.assertNotIn("SECRET-WORD", said.getvalue())
        self.refused(409, "blake", "create", press=card, kind="discussion", title="T", blocks=[])  # never written over

    def test_no_text_is_in_a_log(self):
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.server.hub.note_features("blake", ["cards", "shared"])
            card = self.ok("avery", "create", kind="discussion", title="SECRET-WORD", blocks=blocks("SECRET-WORD"))["card"]
            self.ok("avery", "line", card=card, text="SECRET-WORD")
            self.ok("avery", "suggest", card=card, version=1, blocks=blocks("SECRET-WORD"))
            self.act("avery", "summary", card=card, version=9, blocks=blocks("SECRET-WORD"))
        self.assertEqual(len(self.events("blake")), 3)
        for path in self.hub.data.rglob("*"):
            if path.is_file() and path.parent.name != "shared":
                self.assertNotIn("SECRET-WORD", path.read_text(encoding="utf-8"), path.name)
        self.assertNotIn("SECRET-WORD", said.getvalue())

    def test_a_folder_that_went_back_before_the_teams_takes_its_cards_along(self):
        """Going back to a hub before 0.48.0 moves shared/ beside team.json. The next upgrade moves it again."""
        card = self.discussion()
        root = Path(tempfile.mkdtemp(prefix="hub-back-"))
        for path in self.hub.data.iterdir():
            if path.name != ".moved":
                (shutil.copytree if path.is_dir() else shutil.copy2)(path, root / path.name)
        with contextlib.redirect_stderr(io.StringIO()):
            river_hub.move_to_teams(root)
        self.assertEqual(river_hub.Teams(root).hubs["first"].shared.cards[card]["title"], "Names on the page")

    @unittest.skipIf(os.name != "posix", "a file's size can be limited on POSIX only")
    def test_a_line_that_was_written_in_part_is_taken_back(self):
        path = Path(tempfile.mkdtemp(prefix="hub-part-")) / "chat.jsonl"
        code = ("import resource, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport river_hub\npath = Path(sys.argv[2])\nriver_hub.append_line(path, b'x' * 50)\n"
                "resource.setrlimit(resource.RLIMIT_FSIZE, (80, 80))\ntry:\n    river_hub.append_line(path, b'y' * 50)\nexcept OSError:\n    print('refused')")
        said = subprocess.run([sys.executable, "-c", code, str(HUB.parent), str(path)], capture_output=True, text=True, timeout=20)
        self.assertEqual((said.stdout.strip(), path.read_bytes()), ("refused", b"x" * 50 + b"\n"), said.stderr)


class ApartTest(SharedTest):
    """Another team on the same server, whose Avery has the same id."""

    def setUp(self):
        super().setUp()
        _, token = self.server.teams.new_pass()
        status, answer = self.hub.call("POST", "/api/teams", {"pass": token, "team": "Other", "name": "Avery"})
        self.assertEqual(status, 200, answer)
        self.tokens["other"] = answer["token"]
        self.cards = [self.discussion(), self.backlog(), self.entry()]
        self.ok("blake", "line", card=self.cards[0], text="Ours")
        self.suggestion = self.ok("blake", "suggest", card=self.cards[0], version=1, blocks=[])["suggestion"]

    ACTS = {"line": {"text": "Hi"}, "withdraw": {"line": 1}, "summary": {"version": 1, "blocks": []}, "suggest": {"version": 1, "blocks": []}, "accept": {"version": 1}, "state": {"state": "old"},
            "take": {}, "giveback": {}, "done": {}, "link": {"link": "link-000001", "state": "idle", "private": True}, "owner": {"to": "avery"}}

    def test_every_act_is_tried_here(self):
        served = {path[len("/api/shared/"):] for method, path in river_hub.ROUTES if method == "POST" and path.startswith("/api/shared/")}
        self.assertEqual(served, set(self.ACTS) | {"create"})
        self.assertEqual({river_hub.ROUTES[route] for route in river_hub.ROUTES if route[1].startswith("/api/shared")}, {"member"})

    def test_another_team_gets_the_answer_of_a_card_that_is_not_there(self):
        self.assertEqual(self.listed("other"), {})
        before = self.files()
        for act, body in self.ACTS.items():
            for card in self.cards:
                there, nowhere = self.act("other", act, card=card, suggestion=self.suggestion, **body), self.act("other", act, card="no-such-card", suggestion=self.suggestion, **body)
                self.assertEqual((there[0], there), (404, nowhere), act)
        for card in self.cards:
            for query in ("", "&from=1", "&version=1"):
                there, nowhere = (self.hub.call("GET", "/api/shared/card?id=" + one + query, token=self.tokens["other"]) for one in (card, "no-such-card"))
                self.assertEqual((there[0], there), (404, nowhere))
        self.assertEqual(self.files(), before)
        # The same press id makes a card of the other team, and says nothing of ours.
        self.assertEqual(self.ok("other", "create", press=self.cards[0], kind="discussion", title="Theirs", blocks=[])["card"], self.cards[0])
        self.assertEqual(self.read(self.cards[0])["title"], "Names on the page")

    def test_without_a_token_or_with_a_revoked_one(self):
        self.leave("casey")
        for token in (None, "made-up", self.tokens["casey"]):
            for act in list(self.ACTS) + ["create"]:
                self.assertEqual(self.hub.call("POST", "/api/shared/" + act, {"clientId": "press-stranger", "card": self.cards[0]}, token=token)[0], 401, act)
            for path in ("/api/shared", "/api/shared/card?id=" + self.cards[0]):
                self.assertEqual(self.hub.call("GET", path, token=token)[0], 401)

    def test_a_press_racing_the_removal_is_refused(self):
        member = next(m for m in river_hub.members(self.hub.data) if m["id"] == "casey")
        river_hub.remove_member(self.hub.data, "casey")
        with self.assertRaises(river_hub.Refused) as refusal:
            self.server.hub.shared.press(member, "line", {"clientId": "press-late-1", "card": self.cards[0], "text": "Late"})
        self.assertEqual(refusal.exception.status, 401)

    def test_ids_that_are_no_ids(self):
        for card in ("../../first/team", "", None, 5, ["x"], {}, "x" * 5000):
            for act, body in self.ACTS.items():
                self.refused(404, "avery", act, card=card, **body)
        for press in ("../../evil-id", "a/b/c/d/e", "short", 5, None, "x" * 65, "with.dots.in.it"):
            self.assertEqual(self.hub.call("POST", "/api/shared/create", {"clientId": press, "kind": "discussion", "title": "T", "blocks": []}, token=self.tokens["avery"])[0], 400, press)
        self.assertEqual(self.hub.call("GET", "/api/shared/card?id=..%2F..%2Ffirst%2Fteam", token=self.tokens["avery"])[0], 404)
        self.assertEqual(self.hub.call("POST", "/api/shared/drop", {}, token=self.tokens["avery"])[0], 404)


class EventTest(SharedTest):
    def test_only_boards_that_know_the_kind_are_told(self):
        new, _ = self.hub.stream(self.tokens["blake"], features=NEW_BOARD)
        old, _ = self.hub.stream(self.tokens["casey"], features="cards")
        self.assertTrue(wait_until(lambda: river_hub.has_features(self.hub.data, "blake", "shared") and river_hub.has_features(self.hub.data, "casey"), 5))
        card = self.discussion()
        self.ok("avery", "line", card=card, text="Hi")
        self.hub.call("POST", "/api/send", {"clientId": "a-note-0001", "to": "all", "text": "The end"}, token=self.tokens["avery"])
        self.assertTrue(wait_until(lambda: new and old and new[-1]["type"] == old[-1]["type"] == "note", 5))
        self.assertEqual([{key: event[key] for key in event if key not in ("at", "seq")} for event in new[:-1]],
                         [{"type": "shared", "card": card, "rev": 1}, {"type": "shared", "card": card, "rev": 2}])
        self.assertEqual([event["type"] for event in old], ["note"])
        self.assertEqual((self.events("casey"), self.events("avery")), ([], []))  # nor kept for later: a board lists the cards when it connects

    def test_a_board_that_went_back_is_not_sent_what_waited(self):
        self.server.hub.note_features("blake", ["cards", "shared"])
        self.discussion()
        self.assertEqual(len(self.events("blake")), 1)
        old, _ = self.hub.stream(self.tokens["blake"], last=0, features="cards")
        self.assertTrue(wait_until(lambda: not river_hub.has_features(self.hub.data, "blake", "shared"), 5))
        self.discussion()
        self.assertEqual(len(self.events("blake")), 1)
        time.sleep(0.2)
        self.assertEqual(old, [])

    def test_a_board_that_was_updated_is_told_from_then_on(self):
        for features, noted in (("cards", ["cards"]), (NEW_BOARD + ",later", ["cards", "shared", "thread", "ended"]), ("cards", ["cards"])):
            self.hub.stream(self.tokens["blake"], features=features)
            self.assertTrue(wait_until(lambda: river_hub.read_json(self.hub.data / "features" / "blake.json") == noted, 5), features)

    def test_a_member_who_leaves_changes_the_revs(self):
        self.server.hub.note_features("casey", ["cards", "shared"])
        card = self.discussion("blake")
        self.leave("blake")
        self.listed()
        self.assertEqual([event["rev"] for event in self.events("casey") if event["card"] == card], [1, 2])

    def test_hello_says_what_the_hub_can(self):
        answer = self.hub.call("GET", "/api/hello")[1]
        self.assertEqual(answer["can"], ["shared", "thread", "ended"])
        self.assertEqual(answer["fields"], ["deadline", "area", "blockedBy", "work", "decisionIds"])


class NoteTest(SharedTest):
    def send(self, who, press, **body):
        return self.hub.call("POST", "/api/send", dict({"clientId": press, "text": "Hi"}, **body), token=self.tokens[who])

    def note(self, press):
        return json.loads((self.hub.data / "notes" / (press + ".json")).read_text())

    def test_the_thread_goes_along(self):
        self.send("avery", "note-first", to=["blake"])
        self.send("avery", "note-second", to=["blake"], thread="note-first")
        self.send("blake", "note-third", to=["avery"], thread="note-second")  # an exchange has one first note
        self.assertEqual([self.note(press).get("thread") for press in ("note-first", "note-second", "note-third")], [None, "note-first", "note-first"])
        for who, thread in (("casey", "note-first"), ("avery", "no-such-note"), ("avery", ["note-first"]), ("avery", 5)):
            press = "note-odd-" + str(next(self.presses))
            self.assertEqual(self.send(who, press, to=["blake"], thread=thread)[0], 200)  # the note goes, without it
            self.assertNotIn("thread", self.note(press))
        new, _ = self.hub.stream(self.tokens["blake"], last=0, features=NEW_BOARD)
        self.assertTrue(wait_until(lambda: len(new) == 6, 5))
        self.assertEqual([event["note"].get("thread") for event in new[:2]], [None, "note-first"])

    def test_an_older_board_sees_todays_note(self):
        old, _ = self.hub.stream(self.tokens["blake"], features="cards")
        self.send("avery", "note-first", to=["blake"])
        self.send("avery", "note-second", to=["blake"], thread="note-first")
        self.ended("avery", "note-first")
        self.send("avery", "note-last", to=["blake"])
        self.assertTrue(wait_until(lambda: len(old) == 3, 5))
        self.assertEqual([(event["type"], sorted(event["note"])) for event in old], [("note", ["at", "from", "fyi", "id", "text", "to"])] * 3)
        again, _ = self.hub.stream(self.tokens["blake"], last=0, features="cards")  # the same from the log
        self.assertTrue(wait_until(lambda: len(again) == 3, 5))
        self.assertEqual(again, old)

    def ended(self, who, note, press=None, **body):
        return self.hub.call("POST", "/api/ended", dict({"clientId": press or "press-%06d" % next(self.presses), "noteId": note}, **body), token=self.tokens[who])

    def test_the_asking_side_says_that_it_waits_no_more(self):
        self.send("avery", "note-first", to=["blake", "casey"])
        self.assertEqual(self.ended("avery", "note-first", to=["blake"]), (200, {"ok": True}))
        told = self.events("blake", "ended")
        self.assertEqual([{key: event[key] for key in ("noteId", "from")} for event in told], [{"noteId": "note-first", "from": {"id": "avery", "name": "Avery"}}])
        self.assertEqual(self.events("casey", "ended"), [])
        self.assertEqual(self.ended("avery", "note-first")[0], 200)  # the rest
        self.assertEqual((len(self.events("blake", "ended")), len(self.events("casey", "ended"))), (1, 1))
        self.assertEqual(sorted(self.note("note-first")["ended"]), ["blake", "casey"])
        # The receiver may still answer, and what the sender is told has nothing new in it.
        self.assertEqual(self.hub.call("POST", "/api/done", {"clientId": "press-done", "noteId": "note-first", "text": "Yes"}, token=self.tokens["blake"])[0], 200)
        self.assertEqual(set(self.events("avery", "status")[0]["statuses"]["blake"]), {"taken", "takenAt", "answered", "answer", "done", "doneAt"})

    def test_only_the_sender_ends_the_wait(self):
        self.send("avery", "note-first", to=["blake"])
        nowhere = self.ended("casey", "no-such-note")
        self.assertEqual(nowhere[0], 404)
        for who in ("blake", "casey"):
            self.assertEqual(self.ended(who, "note-first"), nowhere)
        for note in (None, 5, ["note-first"], "../team"):
            self.assertEqual(self.ended("avery", note), nowhere)
        for to in ("blake", ["casey"], [], [5], [["blake"]]):
            self.assertEqual(self.ended("avery", "note-first", to=to)[0], 400, to)
        self.assertEqual(self.events("blake", "ended"), [])


class OlderHubTest(unittest.TestCase):
    def test_an_older_hub_starts_on_the_folder_and_this_one_after_it(self):
        old = subprocess.run(["git", "-C", str(HUB.parent), "show", OLD_HUB + ":./river_hub.py"], capture_output=True)
        if old.returncode:
            self.skipTest("git has no " + OLD_HUB + " here")
        older = Path(tempfile.mkdtemp(prefix="hub-old-")) / "river_hub.py"
        older.write_bytes(old.stdout)
        with mock.patch.object(test_hub, "HUB", older):  # a data folder an older hub made
            hub = HubFixture(self).start()
            token, blake = hub.member("Avery", "admin")[1], hub.member("Blake")[1]
            hub.stop()
        hub.start()
        call = lambda act, **body: hub.call("POST", "/api/shared/" + act, body, token=token)
        self.assertEqual(call("create", clientId="card-000001", kind="backlog", title="T", blocks=[], state="ready"), (200, {"card": "card-000001", "rev": 1}))
        self.assertEqual(call("line", clientId="press-line-1", card="card-000001", text="Hi")[0], 200)
        self.assertEqual(hub.call("POST", "/api/shared/take", {"clientId": "press-take-1", "card": "card-000001"}, token=blake)[0], 200)
        before = hub.call("GET", "/api/shared/card?id=card-000001", token=token)
        hub.stop()
        with mock.patch.object(test_hub, "HUB", older):
            hub.start()
            self.assertEqual(hub.call("GET", "/api/shared", token=token)[0], 404)
            self.assertEqual(hub.call("POST", "/api/send", {"clientId": "note-000001", "to": "all", "text": "Hi"}, token=token)[0], 200)
            hub.stop()
        hub.start()
        self.assertEqual(hub.call("GET", "/api/shared/card?id=card-000001", token=token), before)


if __name__ == "__main__":
    unittest.main()
