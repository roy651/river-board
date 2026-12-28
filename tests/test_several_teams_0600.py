"""Tests of one board on several teams, 0.60.0, the storage (board_memberships.py, board_seen_by.py): no word of one team reaches the other, whatever the board does. Real boards and hubs on loopback, with a
stand-in in front of each hub that keeps what goes to it (two_teams.py). No page can do this yet: the test server has the presses.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_several_teams_0600.py
"""

import json
import unittest

import two_teams
from test_discussions_link_0580 import press
from test_notes_clear_0550 import SECRET, ago

APART = "zq"   # every planted word begins with it, so none is found by chance


class Words(dict):
    """Invented words by what they stand in: words["note"] is "zqnoteqz"."""

    def __missing__(self, where):
        self[where] = APART + where + "qz"
        return self[where]


class AsItsAgents:
    """This member's board as board.py and the other agents' ways read it: the documents without what a colleague wrote and nobody passed on (KnowledgeCase.given reads them whole)."""

    def __init__(self, member):
        self.member = member

    def __getattr__(self, name):
        return getattr(self.member, name)

    def call(self, method, path, body=None):
        if path.startswith("/api/team"):
            return 200, {}   # the page's, which has colleagues' shared cards whole, as on one team
        return self.member.call(method, path.replace("?whole=1", ""), body)


class PlantedWordsTest(two_teams.TwoTeams):
    """One word of its own in everything that Platform has, or nobody, and in what a colleague wrote. Then the look for each of them, wherever Web shop, Cara's agents and Alice's own could have them."""

    BOARDS = {"p": APART + "boardpqz", "s": "Shop front", "n": APART + "boardnqz"}

    def whole_card(self, words, name, doc_id, no, **fields):
        text = lambda field: words[name + field]
        self.write(self.alice, "streams", doc_id, **dict({"no": no, "title": text("title"), "summary": text("summary"), "news": text("news"), "next": text("next"), "state": "idle",
                                                          "blocks": [{"t": "p", "v": text("block")}, {"t": "list", "v": [text("list")]}]}, **fields))
        self.write(self.alice, "items", doc_id + "-d", stream=doc_id, kind="decision", askedBy="claude", title=text("asked"), options=["a"], choice=text("choice"), status="closed", order=1, repliedAt=ago(minutes=5))

    def press_write(self, seen_by, *writes):
        self.ok(self.alice, "POST", "/test/write", {"seenBy": seen_by, "writes": list(writes)})

    def moves(self, card_id, area, seen_by=""):
        self.press_write(seen_by, {"op": "update", "collection": "streams", "doc_id": card_id, "data": {"area": self.BOARDS[area]}})

    def plant(self):
        """(words of Platform and of nobody, words of Web shop, words of colleagues that Alice passed on to none of her agents)."""
        words, shops, theirs = Words(), Words(), []
        words["boardp"], words["boardn"]   # the names of these two boards are among them
        p, s, n = self.BOARDS["p"], self.BOARDS["s"], self.BOARDS["n"]

        def by_blake(name):
            theirs.append(words[name])
            return words[name]

        def by_cara(name):
            theirs.append(shops[name])
            return shops[name]
        self.ok(self.alice, "POST", "/api/team/rename", {"name": words["team"], "inTeam": self.platform})
        self.hub.member(words["roster"])

        # Ordinary cards.
        self.whole_card(words, "p", words["idp"], 20, area=p)
        self.whole_card(words, "n", "of-nobody", 21, area=n)
        self.whole_card(words, "private", "private-one", 22, area=s, private=True)
        self.whole_card(words, "sub", "sub-one", 20, sub=1, area=s, parent=words["idp"])
        self.whole_card(shops, "shop", "of-the-shop", 23, area=s)
        self.write(self.alice, "streams", "of-the-shop-2", no=24, title=shops["second"], state="idle", area=s)

        # Notes to Blake and to Cara, their answers, and notes of their own.
        for member, note_words, by, key, card in ((self.blake, words, by_blake, self.platform, words["idp"]), (self.cara, shops, by_cara, self.shop, "of-the-shop")):
            side, name = ("a", "blake") if member is self.blake else ("b", "cara")
            asked = self.team(self.alice, "send", inTeam=key, to=[name], text=note_words["note" + side], card=card, expects="answer")["note"]
            self.arrived(member, asked)
            self.team(member, "reply", card="note-" + asked, text=by("answer" + side))
            self.until(lambda: note_words["answer" + side] in json.dumps(self.docs(self.alice, "items")))
            fyi = self.team(self.alice, "send", inTeam=key, to=[name], text=note_words["fyi" + side], card=card, fyi=True)["note"]
            self.arrived(member, fyi)
            self.team(member, "reply", card="note-" + fyi, text=by("fyianswer" + side))
            self.until(lambda: note_words["fyianswer" + side] in json.dumps(self.docs(self.alice, "items")))
            own = self.team(member, "send", to=["alice"], text=by("ownnote" + side))["note"]
            taken = self.team(member, "send", to=["alice"], text=by("taken" + side))["note"]
            self.arrived(self.alice, own), self.arrived(self.alice, taken)
            self.team(self.alice, "take", inTeam=key, card="note-" + taken, area="s" if member is self.blake else "p")

        # A discussion there, with all that can be in one, and what Alice asked her agent about it.
        talk = self.ask_board(self.blake, "create", title=words["disctitle"], text=by_blake("discline"), press=press())["card"]
        self.until(lambda: self.rows(self.alice).get(talk, {}).get("lines") == 1)
        self.says(self.alice, talk, words["ownline"])
        self.ask_board(self.blake, "summary", card=talk, version=1, title=words["disctitle"], text=words["discsummary"], press=press())   # with the title it goes along with her question
        self.ask_board(self.alice, "suggest", card=talk, version=2, title=words["disctitle"], text=words["suggestion"], press=press())
        self.until(lambda: self.rows(self.alice)[talk]["summary"])
        along = self.ask_board(self.alice, "read", card=talk)["along"]
        asked = self.ask_board(self.alice, "ask", card=talk, text=words["question"], chat=False, version=along["version"], press=press())["asked"]
        stream = self.docs(self.alice, "items")[asked]["stream"]
        self.write(self.alice, "talk", "agents-answer", stream=stream, item=asked, who="claude", kind="answer", text=words["agentsanswer"], at=ago())
        self.ask_board(self.blake, "close", card=talk, outcome=by_blake("outcome"), press=press())

        # The backlog, and a work card on Web shop's board.
        idea = self.ask_board(self.blake, "put", title=by_blake("backlog"), text=by_blake("backlogtext"), state="ready", press=press())["card"]
        self.until(lambda: idea in self.rows(self.alice))
        self.work = self.ask_board(self.alice, "take", card=idea, press=press(), title=words["worktitle"], text=words["worknote"], give=False, area=s)["work"]

        # Knowledge: Alice's entry with an older version, and one of Blake's that she does not use.
        first = self.keeps(self.alice, title=words["know"], description=words["knowsaid"], text=words["knowold"], tags=words["tag"], kind="finding", scope="workspace")
        card = self.ask_board(self.alice, "share", name=first["name"], base=first["hash"], press=press())["card"]
        self.until(lambda: card in self.rows(self.alice))
        changed = self.changes(self.alice, first["name"], text=words["knownew"])
        self.ask_board(self.alice, "sharechange", card=card, name=first["name"], base=changed["hash"], version=1, press=press())
        his = self.keeps(self.blake, title=by_blake("hisknow"), description=by_blake("hissaid"), text=by_blake("histext"), tags="", kind="finding", scope="workspace")
        there = self.ask_board(self.blake, "share", name=his["name"], base=his["hash"], press=press())["card"]
        self.until(lambda: there in self.rows(self.alice))

        # A card of Blake's that Alice follows, and one of hers that waits on one of his and moves to Web shop's board, once woken and once not.
        self.write(self.blake, "streams", words["hisid"], no=71, title=by_blake("followed"), state="running")
        self.write(self.blake, "streams", "his-done", no=72, title=by_blake("waitedon"), state="running")
        his_card = lambda card_id: self.alice.call("GET", "/api/team/card?member=blake&id=" + card_id + "&inTeam=" + self.platform)[0] == 200
        self.until(lambda: his_card(words["hisid"]) and his_card("his-done"))
        press_team = lambda action, **body: self.ok(self.alice, "POST", "/api/team/" + action, dict(body, inTeam=self.platform))
        press_team("track", member="blake", card=words["hisid"], filter={"kind": "any"})
        for card_id, no in (("waits", 25), ("woken", 26)):
            self.write(self.alice, "streams", card_id, no=no, title=shops[card_id], state="idle", area=p)
            press_team("blockedby", card=card_id, member="blake", on=words["hisid"] if card_id == "waits" else "his-done")
        self.write(self.blake, "streams", "his-done", op="update", state="done")
        self.until(lambda: self.alice.card("woken")["state"] == "you")
        self.moves("waits", "s", self.shop), self.moves("woken", "s", self.shop)

        # A secret that Alice shares anyway, with Platform.
        self.write(self.alice, "streams", "with-secret", no=27, title=shops["secretcard"], state="idle", area=p, summary=SECRET)
        mark = lambda: self.ok(self.alice, "GET", "/api/team?inTeam=" + self.platform)["link"]["marks"].get("with-secret")
        self.until(lambda: (mark() or {}).get("findings"))
        self.write(self.alice, "streams", "with-secret", op="update", shareAnyway={"at": ago(), "findings": [mark()["findings"][0]["id"]]})
        self.until(lambda: "with-secret" in self.hub_has(self.platform))
        self.moves("with-secret", "s", self.shop)
        words["secret"] = SECRET
        return words, shops, theirs

    def hub_files(self, hub, team):
        return "\n".join(str(path.relative_to(hub.root)) + "\n" + path.read_text(errors="replace") for path in sorted((hub.root / "teams" / team).rglob("*")) if path.is_file())

    def board_files(self, member):
        return "\n".join(path.read_text(errors="replace") for path in sorted(member.board_dir.rglob("*")) if path.is_file())

    def of_the_page(self, member):
        """All that the page of this member can read."""
        texts = [json.dumps(member.call("GET", "/api/docs/" + name + "?whole=1")[1], ensure_ascii=False) for name in ("streams", "items", "talk", "meta", "log", "pins", "reads")]
        roster = self.ok(member, "GET", "/api/team")
        texts += [json.dumps(one, ensure_ascii=False) for one in (roster, self.ok(member, "GET", "/api/team/cards"), self.ok(member, "GET", "/api/team/overview"), self.ok(member, "GET", "/api/team/insights"))]
        for person, cards in self.ok(member, "GET", "/api/team/cards")["cards"].items():
            texts += [json.dumps(member.call("GET", "/api/team/card?member=" + person + "&id=" + card["id"])[1], ensure_ascii=False) for card in cards]
        listed = self.ask_board(member, "list")
        texts += [json.dumps(listed, ensure_ascii=False)] + [json.dumps(self.ask_board(member, "read", card=card["id"]), ensure_ascii=False) for card in listed["cards"]]
        return "\n".join(texts)

    def test_no_word_of_one_team_reaches_the_other(self):
        self.beside()
        words, shops, theirs = self.plant()
        there = lambda: set(self.hub_has(self.shop))
        self.until(lambda: {"of-the-shop", "of-the-shop-2", "waits", "woken"} <= there(), 20)
        self.until(lambda: {"waits", "woken", "with-secret"}.isdisjoint(self.hub_has(self.platform)), 20)
        self.until(lambda: "of-the-shop" in json.dumps(self.ok(self.cara, "GET", "/api/team/cards")), 20)
        self.until(lambda: words["ptitle"] in json.dumps(self.ok(self.blake, "GET", "/api/team/cards")), 20)

        shop_relay, platform_relay = self.shop_hub.relay, self.hub.relay
        to = lambda relay, team: "\n".join(request["path"] + "\n" + request["body"] for request in relay.sent(team))
        shop = {"the hub's files": self.hub_files(self.shop_hub, self.shop_team), "what went to the hub": to(shop_relay, self.shop_team) if self.ONE_HUB else "\n".join(one["path"] + one["body"] for one in shop_relay.requests),
                "Cara's page": self.of_the_page(self.cara), "Cara's files": self.board_files(self.cara), "Cara's agents": self.given(self.cara)}
        platform = {"the hub's files": self.hub_files(self.hub, "first"), "what went to the hub": to(platform_relay, "first"), "Blake's page": self.of_the_page(self.blake), "Blake's files": self.board_files(self.blake),
                    "Blake's agents": self.given(self.blake)}
        alices = {"Alice's page": json.dumps([self.docs(self.alice, name) for name in ("streams", "items", "talk", "meta")], ensure_ascii=False), "Alice's files": self.board_files(self.alice)}
        found = lambda where, wanted: sorted((name, word) for word in wanted.values() for name, text in where.items() if word in text)

        # Each word is where it belongs, so the look finds what is there.
        nowhere = [word for word in list(words.values()) + list(shops.values()) if not any(word in text for text in list(platform.values() if word in words.values() else shop.values()) + list(alices.values()))]
        self.assertEqual(nowhere, [])
        for name in ("ptitle", "psummary", "pnews", "pnext", "pblock", "plist", "pasked", "pchoice", "boardp", "notea", "answera", "discline", "outcome", "backlog", "know", "tag", "team"):
            self.assertIn(words[name], platform["the hub's files"], name)
        for name in ("shoptitle", "shopblock", "shopchoice", "second", "noteb", "answerb", "waits", "woken"):
            self.assertIn(shops[name], shop["the hub's files"], name)

        self.assertEqual(found(shop, words), [])
        of_the_shop = {name: word for name, word in shops.items() if name not in ("waits", "woken", "secretcard")}   # those three lay on Platform's board first
        self.assertEqual(found(platform, of_the_shop), [])
        given = self.given(AsItsAgents(self.alice))
        self.assertIn(words["ptitle"], given)
        self.assertEqual([word for word in theirs if word in given], [])
        self.assertEqual((self.hub_has(self.shop, "waits")["blocked"], self.hub_has(self.shop, "woken")["news"]), ("Waiting on somebody outside this team", None))
        self.assertNotIn("Blake", json.dumps([self.hub_has(self.shop, card_id) for card_id in self.hub_has(self.shop)]))


class PlantedWordsOnTwoServersTest(PlantedWordsTest):
    ONE_HUB = False


if __name__ == "__main__":
    unittest.main()
