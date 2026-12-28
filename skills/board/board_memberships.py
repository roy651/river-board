"""The teams a board is on: where the files of each lie, which board is seen by which, and what is done once for all of them. `Teams` holds one board_team.TeamLink per
team. A board on no team has one link too, which is not joined.

**Where the files lie.** While the board is on one team and no board of it has a setting, they are in .claude/board/ (the old place), so that an older version of River Board goes
on with them. From the first private board or the second team on, each team has a folder of its own, .claude/board/teams/<team key>/, with the same names in it
(board_team.py). An older version finds no team then, and shares nothing. `into_folders` moves them, once and for good: `team.json` last in and first out, so that a stop on
the way leaves the team in one of the two places, whole. `settle` puts right at a start what a stop, or an older version meanwhile, left.

**Which team sees which board** is in .claude/board/team_boards.json (board_seen_by.py has its form and its rules). It is no document of the store: an agent can write those, and an older version refuses
a field it does not know. `seer` is not asked while the files are in the old place and there are no settings: all is as before then.

**What a write means for the teams.** The store asks this file, and each link hears of the write afterwards (`written`). What belongs to no single team runs once, before that. A
card that would come into another team's sight by a write that nobody confirmed gets the private tick, and a line in its chat (`with_sight_kept`).

Locks are taken in this order: link_lock, the store's, then outbox_lock, state_lock, share_lock, cache_lock, last SharedCards.lock. No lock of one link is asked for by a thread that
holds a lock of another across its writes (`Held`): that link is told later, by its own sender (TeamLink.catch_up)."""

import contextlib
import http.client
import re
import shutil
import sys
import threading

import board_areas
import board_platform
import board_seen_by
import board_share
import board_shared
import board_team
from board_cards import Refused

FOLDER = "teams"
BOARDS_FILE = "team_boards.json"
KEY = re.compile(r"[0-9a-f]{12}")   # what TeamLink.team_key makes, and the name of a team's folder
TEAMS_MOST = 5
WHICH_TEAM = "this board is on several teams: say which team you mean. Reload the page first"
TWICE = "this board is on that team already"
# What a press on a card of a team that was left still does, all of it on this board alone, and what names no team at all.
ON_THIS_BOARD = ("done", "stopwaiting", "keepwaiting", "untrack", "unblock", "passon")


# The folders, also without the server.

def files_in(folder, name):
    """The path of one of a team's files under its folder."""
    return folder / "data" / name if name in board_team.IN_DATA else folder / name


def folders(board_dir):
    """The folders with the files of a team this board is on: the old place first, then one per team."""
    try:
        own = sorted(path for path in (board_dir / FOLDER).iterdir() if KEY.fullmatch(path.name))
    except OSError:
        own = []
    return [folder for folder in [board_dir] + own if (folder / board_team.TEAM_FILE).exists()]


def tokens(board_dir):
    """The member tokens of all teams, for what no text may hold."""
    found = []
    for folder in folders(board_dir):
        try:
            team = board_team.read_file(folder / board_team.TEAM_FILE, None)
        except OSError:
            continue
        if isinstance(team, dict) and isinstance(team.get("token"), str) and team["token"]:
            found.append(team["token"])
    return found


def caches(board_dir):
    """The copies of the teams the board is on, as their files have them, for the digest and the overview without the server. None of a team that took this board out, or that was not
    read yet. One from before 0.37.0 has no memberId until the first roster poll: team.json's stands in."""
    def read(path):
        try:
            data = board_team.read_file(path, None)
        except OSError:
            return None
        return data if isinstance(data, dict) else None

    found = []
    for folder in dict.fromkeys([board_dir] + folders(board_dir)):   # in the old place a copy goes with the team
        cache = read(files_in(folder, board_team.CACHE_FILE))
        if cache is None or (read(folder / board_team.STATE_FILE) or {}).get("removed") is True:
            continue
        found.append(dict(cache, memberId=cache.get("memberId") or (read(folder / board_team.TEAM_FILE) or {}).get("memberId")))
    return found


# The locks of a link.

LOCKED = threading.local()   # .links: the links of which this thread holds a Held lock


class Held:
    """A lock of a link that is held across writes of the store, which other links hear of. It says whose this thread holds."""

    def __init__(self, link):
        self.link, self.lock = link, threading.Lock()

    def acquire(self, *how, **more):
        got = self.lock.acquire(*how, **more)
        if got:
            LOCKED.links = getattr(LOCKED, "links", []) + [self.link]
        return got

    def release(self):
        LOCKED.links.remove(self.link)
        self.lock.release()

    def locked(self):
        return self.lock.locked()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *error):
        self.release()


def another_is_held(link):
    """Whether this thread holds a lock of another link."""
    return any(one is not link for one in getattr(LOCKED, "links", []))


class Teams:
    """`link`: a TeamLink that was made by itself, which has this object around it."""

    def __init__(self, store, board_dir, pages, link=None):
        self.store, self.board_dir, self.pages = store, board_dir, pages
        self.tokens_of_board = []
        self.joining = threading.Lock()   # one press at a time that changes on which teams the board is, or moves their files
        self.settings, self.has_settings = None, False
        self.read_settings()
        if store is not None:
            store.team_key = self.key_for_draft
            store.on_card_done = self.card_done
            store.on_card_deleted = self.card_deleted
            store.on_write = self.written
            store.busy = self.pending
            store.team_visibility = self.visibility_in
            store.with_sight_kept = self.with_sight_kept
            store.on_home = self.follow_home
        if link is not None:
            self.all = [link]
            return
        self.all = [self.made(folder) for folder in folders(board_dir)] or [self.made(None)]
        self.all.sort(key=self.since)
        self.settle()

    def made(self, folder):
        link = board_team.TeamLink(self.store, self.board_dir, self.pages, folder, self)
        link.own_tokens = self.tokens_of_board
        return link

    @staticmethod
    def since(link):
        try:
            return str((link.team() or {}).get("joinedAt") or "")
        except board_team.LocalFile:
            return ""

    # Which link.

    def links(self):
        return list(self.all)

    def first(self):
        return self.all[0]

    def of(self, key):
        """The link of this team, or None."""
        return next((link for link in self.links() if key and link.key_now() == key), None)

    def only(self):
        links = self.links()
        if len(links) > 1:
            raise Refused(409, WHICH_TEAM)
        return links[0]

    def named(self, body, action=""):
        """The link that a press or a question of the page means: the team it names (`inTeam`), else the only one there is. One link looks itself whether the name is its own."""
        key = body.get("inTeam")
        found = self.of(key) if isinstance(key, str) else None
        if found or len(self.all) == 1:
            return found or self.first()
        local = action in ON_THIS_BOARD and isinstance(key, str) or action == "unblock" or action == "blockedby" and body.get("member") is None
        if local:
            return self.first()
        raise Refused(409, board_team.BEGUN_ELSEWHERE if isinstance(key, str) and key else WHICH_TEAM)

    def keys(self):
        """The keys of the teams the board is on."""
        return [key for key in (link.key_now() for link in self.links()) if key]

    def joined(self):
        return [link for link in self.links() if link.key_now()]

    @property
    def own_tokens(self):
        return self.tokens_of_board

    @own_tokens.setter
    def own_tokens(self, found):
        self.tokens_of_board = found
        for link in self.links():
            link.own_tokens = found

    def member_tokens(self):
        """The member tokens of all teams the board is on."""
        return [str(team["token"]) for team in (link.team() for link in self.links()) if team]

    def listed(self):
        """What the page is told of each team beside the first one's state: {key, name, state}."""
        return [{"key": link.key_now(), "name": str(link.team_name()), "state": link.info_for_ping()["state"]} for link in self.joined()]

    def people(self, key):
        """The names of the colleagues who see what this team sees, or None while the board has not read them."""
        link = self.of(key)
        with link.cache_lock if link else contextlib.nullcontext():
            members, me = (link.cache["members"], link.cache["memberId"]) if link else (None, None)
        return None if members is None else sorted(member["name"] for member in members if member["id"] != me)

    def start(self):
        try:
            self.settle_drafts()
        except board_team.LocalFile as error:
            print("The drafts for teammates wait for the next start: " + str(error), file=sys.stderr, flush=True)
        for link in self.links():
            link.start(joined=True)

    def pending(self):
        return any([link.pending() for link in self.links()])

    # The settings.

    def boards_path(self):
        return self.board_dir / BOARDS_FILE

    def read_settings(self):
        """Settings that are there and cannot be read stand for nobody everywhere."""
        try:
            data = board_team.read_file(self.boards_path(), None)
        except board_team.LocalFile:
            data = None
        self.has_settings = self.boards_path().exists()
        self.settings = board_seen_by.settings_of(data)

    def keep_settings(self, settings):
        """Writes them, or takes the file away (None). Called with the store's lock."""
        if settings is None:
            self.boards_path().unlink(missing_ok=True)
        else:
            board_team.private_write(self.boards_path(), settings)
        self.settings, self.has_settings = settings, settings is not None

    def divided(self):
        """Whether the boards can be seen by different teams, or by nobody, so that `seer` is asked."""
        return self.has_settings or len(self.all) > 1 or any(link.folder != self.board_dir for link in self.all)

    def sight(self, cards, entries=None):
        """What `seer` goes by for these cards ({id: fields}), or None while all of them are the one team's. Called with the store's lock."""
        if not self.divided():
            return None
        return board_seen_by.Sight(cards, self.store.areas() if entries is None else entries, self.store.home_session(), self.settings, frozenset(self.keys()))

    def sight_now(self):
        return self.sight({card_id: doc["data"] for card_id, doc in self.store.docs["streams"].items()})

    def seer(self, card_id):
        """The key of the team that sees this card, but for its private tick, or ""."""
        with self.store.lock:
            sight = self.sight_now()
            if sight is None:
                return self.first().key_now() if self.store.get("streams", card_id) else ""
            return board_seen_by.seer(card_id, sight)

    def places(self):
        """Every board there is: the areas, and each session with a tab or a card, also an archived one. Called with the store's lock."""
        cards = [doc["data"] for doc in self.store.docs["streams"].values()]
        owners = {card["owner"] for card in cards if isinstance(card.get("owner"), str) and card["owner"]}
        sessions = {self.store.home_session()} | owners | set(self.store.tabs()) | {entry["session"] for entry in self.store.areas()}
        return ["a:" + entry["id"] for entry in self.store.areas()] + sorted("s:" + session for session in sessions)

    def written_down(self, settings):
        """These settings with one of its own for every board there is, as it is now."""
        return dict(settings, boards={**settings["boards"], **{place: board_seen_by.setting_of(place, settings) for place in self.places()}})

    def fresh(self, default=board_seen_by.NOBODY):
        return {"default": default, "home": self.store.home_session(), "boards": {}}

    def follow_home(self):
        """The home session has another name: its own board keeps its setting under that. Cards of a session that had the name before are on the same board now, so when the two were
        seen by different teams, nobody sees them. Until this ran nobody sees the home session's own board (board_seen_by.own_seer)."""
        with self.store.lock:
            home = self.store.home_session()
            if self.settings is None or not home or self.settings["home"] == home:
                return
            old, new, boards = "s:" + self.settings["home"], "s:" + home, dict(self.settings["boards"])
            was = board_seen_by.setting_of(old, self.settings)
            theirs = new in boards or any(doc["data"].get("owner") == home for doc in self.store.docs["streams"].values())
            boards.update({old: was, new: was if not theirs or board_seen_by.setting_of(new, self.settings) == was else board_seen_by.NOBODY})
            self.keep_settings(dict(self.settings, home=home, boards=boards))
            self.tell(list(self.store.docs["streams"]))

    def change_settings(self, after, confirmed=board_seen_by.NOBODY):
        """Writes these settings in place of those there are. The cards that another team sees by them lose what was given for the one before, first: `confirmed` is the team
        the press named. Called with the store's lock."""
        cards = {card_id: doc["data"] for card_id, doc in self.store.docs["streams"].items()}
        before = self.sight(cards) or board_seen_by.Sight(cards, self.store.areas(), self.store.home_session(), None, frozenset(self.keys()))
        now = before._replace(settings=after)
        others = board_seen_by.changed(before, now)
        planned = self.kept_private(others, confirmed, self.store.docs["streams"], now)
        writes = [{"op": "set", "collection": collection, "doc_id": doc_id, "data": doc["data"]} for (collection, doc_id), doc in planned.items()]
        if writes:
            self.store.write(writes)
        self.keep_settings(after)
        self.tell(list(others))

    def set_board(self, board, key, confirmed=None):
        """{board: "a:<area id>" or "s:<session>"} is seen by the team `key` from now on, or by nobody (""). `confirmed` is what the page showed at the press, {team, people}: it is refused when
        that is not so any more, as when somebody joined since."""
        if key:
            link = self.of(key)
            if link is None:
                raise Refused(409, board_team.BEGUN_ELSEWHERE)
            link.require_link()
            people = self.people(key)
            if people is None:
                raise Refused(409, "who is on this team has not been read yet: try again in a moment")
            if not isinstance(confirmed, dict) or confirmed.get("team") != key or sorted(map(str, confirmed.get("people") or [])) != people:
                raise Refused(409, "look again at who would see it: " + (", ".join(people) or "nobody else so far"))
        with self.joining:
            with self.store.lock:
                if board not in self.places():
                    raise Refused(404, "no such board")
            self.move_in()
            with self.store.lock:
                self.follow_home()
                settings = self.settings or self.fresh(board_seen_by.NOBODY if self.has_settings else board_seen_by.default_for(self.keys()))
                self.change_settings(dict(settings, boards=dict(settings["boards"], **{board: key})), key)

    # What the store asks.

    def key_for_draft(self, card_id=None, cards=None):
        """The team a draft for a teammate on this card is for: the one that sees the card. `cards`: the documents of the store as the batch leaves them so far."""
        if not self.divided():
            return self.first().team_key()
        docs = self.store.docs["streams"] if cards is None else cards
        return board_seen_by.seer(card_id, self.sight({doc_id: doc["data"] for doc_id, doc in docs.items()})) if isinstance(card_id, str) else ""

    def visibility_in(self, cards, entries):
        """The default of the team that sees each of these cards, as a function of the card's id: what a card without a tick is. "public" for one that nobody sees, so that a tick it gets is kept."""
        if not self.divided():
            only = self.first().careful_visibility()
            return lambda card_id: only
        sight, links = self.sight(cards, entries), {link.key_now(): link for link in self.links()}
        kinds = {key: link.careful_visibility() for key, link in links.items() if key}
        return lambda card_id: kinds.get(board_seen_by.seer(card_id, sight), "public")

    def with_sight_kept(self, planned, seen_by="", restore=False):
        """The batch, in which no card comes into another team's sight by nobody's word. `seen_by` is the team that the press named. A card that another team would see
        otherwise gets the private tick, with a line in its chat that says why, and what was given for the team before stays behind (board_seen_by.GIVEN)."""
        if not self.divided():
            return planned
        store, written = self.store, {doc_id: doc for collection, doc_id, doc in planned if collection == "streams"}
        areas = [doc for collection, doc_id, doc in planned if collection == "meta" and doc_id == board_areas.DOCUMENT]
        held = store.docs["streams"]
        moves = lambda doc_id, doc: doc is None or doc_id not in held or any(doc["data"].get(field) != held[doc_id]["data"].get(field) for field in ("owner", "area", "parent", "teamCard"))
        if not areas and not restore and not any(moves(doc_id, doc) for doc_id, doc in written.items()):
            return planned
        try:
            self.follow_home()
        except board_team.LocalFile as error:   # what the home session's boards are is not known then
            raise Refused(500, "the batch was not applied: " + str(error)) from error
        docs = {doc_id: doc for doc_id, doc in dict(held, **written).items() if doc is not None}
        before = self.sight({doc_id: doc["data"] for doc_id, doc in held.items()})
        after = self.sight({doc_id: doc["data"] for doc_id, doc in docs.items()}, board_areas.entries_of(areas[0]) if areas else None)
        kept = self.kept_private(board_seen_by.changed(before, after), seen_by, docs, after)
        for doc_id, doc in written.items() if restore else ():
            # A snapshot does not say for which team a tick or a "Share anyway" in it was given.
            now, then = kept.get(("streams", doc_id), doc), held[doc_id]["data"] if doc_id in held else {}
            if now is not None and any(now["data"].get(field) != then.get(field) for field in board_seen_by.GIVEN + ("private",)):
                kept["streams", doc_id] = dict(now, data=board_seen_by.without_given(now["data"]))
        for key, doc in kept.items():
            if key[0] == "streams" and key[1] not in written:
                kept[key] = dict(doc, version=doc["version"] + 1)
        merged = [(collection, doc_id, kept.pop((collection, doc_id), doc)) for collection, doc_id, doc in planned]
        return merged + [(collection, doc_id, doc) for (collection, doc_id), doc in kept.items()]

    def kept_private(self, others, confirmed, docs, after):
        """{(collection, id): document} for the cards that another team sees now (`others`, board_seen_by.changed): without what was given for the team before, and private when nobody
        confirmed the new one. Only the highest of them get the tick, since those under one are private through it."""
        found, ticked = {}, set()
        unconfirmed = {card_id for card_id, now in others.items() if now != board_seen_by.NOBODY and now != confirmed and docs[card_id]["data"].get("team") is None and not board_share.is_run_result(docs[card_id]["data"])}
        for card_id in others:
            data, doc = board_seen_by.without_given(docs[card_id]["data"]), docs[card_id]
            above = board_share.private_above(card_id, after.cards, "public")
            if card_id in unconfirmed and data.get("private") is not True and above[1] is None and not unconfirmed & set(above[0]):
                data["private"] = True
                ticked.add(card_id)
            if data != doc["data"]:
                found["streams", card_id] = dict(doc, data=data)
        for card_id in ticked:
            link = self.of(others[card_id])
            who = str(link.team_name()) if link else "a team"
            line = board_team.talk(card_id, "board", "update", "It came onto a board that " + who + " sees, and nobody confirmed that they may see this card. It is private now.", board_team.now_text())
            line_id = self.store.new_id("talk")
            found["talk", line_id] = {"id": line_id, "data": line["data"], "version": 1}
        return found

    # After a write.

    def written(self, card_ids, restore=False):
        """The store's hook after each batch, with the cards it touched (TeamLink.cards_written). What fails at one team holds up no other. Called with the store's lock held, so no file is waited for."""
        failed = None
        for link in self.links():
            link.restore_unasked = link.restore_unasked or restore   # from here on nothing goes out before the person was asked
        try:
            with board_team.files_once():
                if restore:
                    self.settle_drafts(restored=True)
                else:
                    self.first().release_blocked(card_ids)
        except Exception as error:
            failed = error
        failed = self.tell(card_ids, restore) or failed
        if failed:
            raise failed

    def tell(self, card_ids, restore=False):
        """Each link looks at these cards. Gives the first failure. Called with the store's lock."""
        failed = None
        for link in self.links():
            try:
                if another_is_held(link):
                    link.look_later(card_ids)
                else:
                    link.cards_written(card_ids, restore)
            except Exception as error:
                failed = failed or error
        return failed

    def card_done(self, doc):
        """Called by the store when a card enters done, through any write: the cards the person blocked by it wake. That is no team's, so the first link does it for all."""
        self.first().card_done(doc)

    def card_deleted(self, doc):
        for link in self.links():
            link.card_deleted(doc)

    def untrack(self, named, track, target):
        """Drops the hub's track of a colleague's card ({member, card}) into one of the person's (`target`), at the team that `named` says. Of a team that was left there is nothing to drop."""
        link = next((link for link in self.links() if link.is_ours(named)), None)
        if link is not None:
            link.queue_untrack(track["member"], track["card"], target)

    def settle_drafts(self, restored=False):
        """A draft for a teammate that does not say which team it is for (TeamLink.settle_drafts) is the one team's. On several, nobody knows."""
        self.first().settle_drafts(restored or self.divided() and len(self.all) > 1)

    def ask_quiet_waits(self):
        self.first().ask_quiet_waits()

    # The move of the files.

    def into_folders(self):
        """Moves the files of the team in the old place into a folder of its own. Again after a stop: it ends when nothing of the team is left there. Raises LocalFile when a file is in use, and can be called
        again then."""
        with self.joining:
            self.move_in()

    def move_in(self):
        for link in self.links():
            if link.folder == self.board_dir and link.team() is not None:
                self.move_link(link)
        for link in self.links():
            if link.folder != self.board_dir:
                self.clear_old_place(link)

    def move_link(self, link):
        """The documents say their team first, then the settings are there, and what they say is what was so without them. A flush or an upload under way ends before the files go (link_lock)."""
        key = link.team_key()
        self.stamp(key)
        with self.store.lock:
            if not self.has_settings:
                self.keep_settings(self.fresh(key))
        board_team.ignore_team_files(self.board_dir)

        def move():
            with link.link_lock, self.store.lock:
                if link.team_key() != key:
                    raise Refused(409, "the board left the team meanwhile")
                self.stamp(key)   # what came between
                with link.outbox_lock, link.state_lock, link.share_lock, link.cache_lock, link.shared.lock:
                    link.turn_to(self.copied(link, key))
        board_team.files_tried(move)

    def stamp(self, key):
        """Writes on every document that names a team's people and does not say which team that is: `key`, or "" on one of a team that was left before."""
        with self.store.lock:
            writes = stamps(self.store.docs, key)
            if writes:
                self.store.write(writes)

    def new_folder(self, key):
        (self.board_dir / FOLDER).mkdir(mode=0o700, exist_ok=True)
        folder = self.board_dir / FOLDER / key
        folder.mkdir(mode=0o700, exist_ok=True)
        (folder / "data").mkdir(mode=0o700, exist_ok=True)
        return folder

    def copied(self, link, key):
        """The folder with a copy of all files the link has, team.json last. What a stop before left there goes first, but for lines the person never posted."""
        folder = self.board_dir / FOLDER / key
        left = [line for line in self.lines_in(folder) if not (folder / board_team.TEAM_FILE).exists()]
        if folder.exists():
            if (folder / board_team.TEAM_FILE).exists():
                put_aside(folder)
            else:
                shutil.rmtree(folder)
        folder = self.new_folder(key)
        for name in board_team.FILE_NAMES:
            copy(files_in(link.folder, name), files_in(folder, name))
        if left:
            marks = link.shared.marks()
            known = {line["press"] for line in marks["refused"] + marks["left"]}
            board_team.private_write(files_in(folder, board_team.MARKS_FILE), dict(marks, left=marks["left"] + [line for line in left if line["press"] not in known]))
        copy(link.folder / board_team.TEAM_FILE, folder / board_team.TEAM_FILE)
        return folder

    def clear_old_place(self, link):
        """Takes away in the old place what this link has in its folder, team.json first: until it is gone an older version would go on with the team, so when it cannot go this fails."""
        path = self.board_dir / board_team.TEAM_FILE
        team = board_team.read_file(path, None)
        if team is None or (link.team() or {}).get("token") != team.get("token"):
            return
        try:
            board_platform.patiently(path.unlink, missing_ok=True)
        except OSError as error:
            raise board_team.LocalFile(path, error) from error
        self.clear_leftovers()

    def clear_leftovers(self):
        """The other files of the old place, where no team is any more. What a team left there that the board was on before stays: lines that were never posted, and the events that failed."""
        known = {line["press"] for link in self.links() for line in self.lines_in(link.folder)}
        keep = [board_team.MARKS_FILE] if any(line["press"] not in known for line in self.lines_in(self.board_dir)) else []
        keep += [] if any((link.folder / board_team.QUARANTINE_FILE).exists() for link in self.links()) else [board_team.QUARANTINE_FILE]
        clear(self.board_dir, keep)

    def settle(self):
        """At the start, before anything runs: a stop in the middle of a move, what an older version did meanwhile, and settings for a team the board is on no more."""
        for folder in self.half_gone():
            clear(folder, keep=(board_team.MARKS_FILE, board_team.QUARANTINE_FILE))
        try:
            old = next((link for link in self.all if link.folder == self.board_dir and link.team() is not None), None)
            if old is not None and (len(self.all) > 1 or self.has_settings):
                self.settle_old_place(old)
            elif old is None and self.all[0].folder != self.board_dir:
                self.clear_leftovers()
            self.settle_settings()
        except (OSError, Refused) as error:
            print("The files of a team stay where they are until the next start: " + str(error), file=sys.stderr, flush=True)

    def settle_settings(self):
        if self.settings is None:
            return
        keys = self.keys()
        with self.store.lock:
            settings = dict(self.settings, boards={place: key if key in keys else "" for place, key in self.settings["boards"].items()}, default=self.settings["default"] if self.settings["default"] in keys else "")
            if len(keys) > 1 and settings["default"]:
                settings = dict(self.written_down(settings), default=board_seen_by.default_for(keys))
            if settings != self.settings:
                self.keep_settings(settings)
            self.follow_home()

    def settle_old_place(self, old):
        """There is a team in the old place, and folders or settings beside it: a move that was stopped, or a team that the person joined in an older version since."""
        key, token = old.team_key(), old.team()["token"]
        same = next((link for link in self.all if link is not old and link.folder.name == key), None)
        others = [link for link in self.all if link not in (old, same)]
        if same is not None and (same.team() or {}).get("token") == token:   # the copy was whole
            self.all.remove(old)
            self.clear_old_place(same)
            return
        if not others and same is None and self.settings == self.fresh(key):   # stopped before the copy was whole: as if the move had not begun
            shutil.rmtree(self.board_dir / FOLDER / key, ignore_errors=True)
            self.keep_settings(None)
            return
        if same is not None:   # left and joined again in the older version: that membership is the one that counts, and the boards are seen as they were
            self.all.remove(same)
        elif others:
            with self.store.lock:
                self.keep_settings(dict(self.written_down(self.settings or self.fresh()), default=board_seen_by.default_for(self.keys())))
            old.update_state(sharing={"answer": "boards", "at": board_team.now_text()}, ask=None, joining=False)
        elif self.settings is not None:
            with self.store.lock:
                self.keep_settings(dict(self.nobodys(self.settings), default=key))
        self.move_link(old)
        self.clear_old_place(old)

    def half_gone(self):
        """The folders of teams the board has left: without a team.json."""
        try:
            return [path for path in (self.board_dir / FOLDER).iterdir() if path.is_dir() and not (path / board_team.TEAM_FILE).exists()]
        except OSError:
            return []

    # The person's lines that were never posted, of teams that were left.

    @staticmethod
    def lines_in(folder):
        """Those that the marks in this folder keep, to be copied."""
        marks = board_shared.SharedCards.read(folder / board_team.MARKS_FILE)
        return [line for name in ("refused", "left") for line in (marks[name] if isinstance(marks.get(name), list) else []) if isinstance(line, dict) and line.get("press")]

    def left_folders(self, link):
        """The folders of no team that have such lines, for the page of the first link."""
        if link is not self.first():
            return []
        in_use = [one.folder for one in self.links()]
        return [folder for folder in [self.board_dir] + self.half_gone() if folder not in in_use and not (folder / board_team.TEAM_FILE).exists()]

    def left_behind(self, link):
        return [line for folder in self.left_folders(link) for line in self.lines_in(folder)]

    def drop_left(self, link, press):
        for folder in self.left_folders(link):
            lines = self.lines_in(folder)
            kept = [line for line in lines if line["press"] != press]
            if len(kept) != len(lines):
                board_team.files_tried(lambda: board_team.private_write(folder / board_team.MARKS_FILE, {"cards": {}, "refused": [], "left": kept}))

    # Joining and leaving.

    def join(self, link_text, zone=None, opening=None):
        """The board joins its first team, as before there were several. A board on a team is refused: leave first."""
        with self.joining:
            if self.joined():
                raise Refused(409, board_team.ON_A_TEAM)
            return self.first().join(link_text, zone, opening)

    def place_for(self, key):
        """Where the files of a team go that the board joins as its only one: into a folder at once when a board of nobody is there, since an older version would show it. Then the team
        sees every board that is not nobody's, once the person answered the sharing question."""
        if not self.has_settings:
            return self.board_dir
        board_team.ignore_team_files(self.board_dir)
        folder = self.new_folder(key)
        with self.store.lock:
            self.stamp("")   # of teams before
            self.keep_settings(dict(self.settings or self.fresh(), default=key if self.settings else ""))
        return folder

    def join_beside(self, link_text, zone=None, opening=None):
        """The board joins another team beside those it is on. Every board there is stays with who sees it now, and nobody sees a later one, until the person says so. So no sharing question comes."""
        with self.joining:
            if not self.joined():
                return self.first().join(link_text, zone, opening)
            if len(self.all) >= TEAMS_MOST:
                raise Refused(409, "a board is on " + str(TEAMS_MOST) + " teams at most: leave one first")
            board_team.hub_of(link_text, opening)   # refuses what is no link, before anything moves
            self.move_in()
            team, visibility = board_team.traded(link_text, zone, opening)
            key = board_team.key_of(team)
            if self.of(key) is not None:
                self.off_again(team)
                raise Refused(409, TWICE)
            with self.store.lock:
                self.follow_home()
                self.keep_settings(dict(self.written_down(self.settings or self.fresh()), default=board_seen_by.default_for(self.keys() + [key])))
            try:
                link = self.made(self.new_folder(key))
                link.settle_in(team, visibility, {"answer": "boards", "at": board_team.now_text()})
            except OSError:
                self.off_again(team)
                raise
            with self.store.lock:
                self.all = self.all + [link]
            link.start(joined=True)
            return dict(board_team.public(team), key=key)

    @staticmethod
    def off_again(team):
        """Leaves a membership that the board cannot keep."""
        with contextlib.suppress(OSError, http.client.HTTPException):
            board_team.hub_request(team["hub"], team["token"], "POST", "/api/leave", {})

    @staticmethod
    def nobodys(settings):
        """These settings with nothing but the boards that nobody sees."""
        return dict(settings, default="", boards={place: key for place, key in settings["boards"].items() if not key})

    def leaves(self, link):
        """The board leaves this team, and is on it still: nobody sees its boards from here on, before anything else is done. Boards that nobody saw stay so, also for a team
        that is joined later. Called with the link's link_lock."""
        if self.store is None or not self.divided():
            return
        key = link.key_now()
        with self.store.lock:
            if self.settings is None:
                return
            settings = self.written_down(self.settings)
            boards = {place: "" if seen == key else seen for place, seen in settings["boards"].items()}
            if not [one for one in self.joined() if one is not link]:
                boards = {place: "" for place, seen in settings["boards"].items() if not seen}   # the others are the next team's, once the person answered its question
            self.change_settings(dict(settings, boards=boards, default=""))

    def left(self, link):
        """The board is off this team, and its files are gone. The last link stays, for the next team."""
        folder = link.folder
        with self.store.lock if self.store is not None else contextlib.nullcontext():
            if len(self.all) > 1:
                self.all = [one for one in self.all if one is not link]
                link.end()
            else:
                link.turn_to(self.board_dir)
                if self.has_settings and self.settings is not None and not self.settings["boards"]:
                    self.keep_settings(None)
        if folder != self.board_dir and not self.lines_in(folder) and not (folder / board_team.QUARANTINE_FILE).exists():
            shutil.rmtree(folder, ignore_errors=True)


def stamps(docs, key):
    """The writes that put `inTeam` on the documents without it. A draft and an entry of knowledge say their team already (`toTeam`, `teamKey`)."""
    writes = []
    said = lambda named: isinstance(named.get("inTeam"), str)
    of = lambda named: "" if named.get("teamLeft") else key
    for card_id, doc in docs["streams"].items():
        data, fields = doc["data"], {}
        for field in ("team", "blockedBy", "teamCard"):
            named = data.get(field)
            if isinstance(named, dict) and not said(named) and (field != "blockedBy" or named.get("member")):
                fields[field] = {"inTeam": of(named)}
        told = told_before(card_id, data, docs["items"], key) if "toldOf" not in data else {}
        if told:
            fields["toldOf"] = told
        if fields:
            writes.append({"op": "update", "collection": "streams", "doc_id": card_id, "data": fields})
    for item_id, doc in docs["items"].items():
        data = doc["data"]
        if data.get("askedBy") != "team":
            continue
        named = data["note"] if isinstance(data.get("note"), dict) else data
        if not said(named):
            writes.append({"op": "update", "collection": "items", "doc_id": item_id, "data": {"note": {"inTeam": of(named)}} if named is not data else {"inTeam": key}})
    for line_id, doc in docs["talk"].items():
        if line_id.startswith("sent-") and not said(doc["data"]):
            writes.append({"op": "update", "collection": "talk", "doc_id": line_id, "data": {"inTeam": key}})
    named = docs["meta"].get(board_shared.NAMED)
    lines = (named["data"].get("lines") or []) if named else []
    if any(not said(line) for line in lines):
        writes.append({"op": "update", "collection": "meta", "doc_id": named["id"], "data": {"lines": [line if said(line) else dict(line, inTeam=key) for line in lines]}})
    return writes


OWN_IS_DONE = re.compile(r"W\d+(?:\.\d+)? is done")   # what the board writes into `news` when a card of the person's own is done (TeamLink.wake_blocked_by)


def told_before(card_id, card, items, key):
    """`toldOf` of a card from before there was one: the board's words about a colleague's card in `blocked` and `news`."""
    found, blocked_by = {}, card.get("blockedBy")
    woken = items.get(board_team.UNBLOCK_PREFIX + card_id)
    if isinstance(blocked_by, dict) and blocked_by.get("member") and card.get("blocked"):
        found["blocked"] = {"inTeam": key, "text": card["blocked"]}
    if woken and card.get("news") and card["news"] == woken["data"].get("title") and not OWN_IS_DONE.fullmatch(card["news"]):
        found["news"] = {"inTeam": key, "text": card["news"]}
    return found


# Files.

def copy(source, target):
    """A file or a folder of them, readable by the owner only. Nothing when it is not there."""
    if source.is_dir():
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for path in source.iterdir():
            if not path.name.endswith(".tmp"):
                copy(path, target / path.name)
        return
    try:
        data = source.read_bytes()
    except FileNotFoundError:
        return
    except OSError as error:
        raise board_team.LocalFile(source, error) from error
    board_team.private_bytes(target, data)


def clear(folder, keep=()):
    """Takes the files of a team out of a folder, team.json first. One that is in use stays for the next start."""
    for name in (board_team.TEAM_FILE,) + board_team.FILE_NAMES:
        path = files_in(folder, name)
        if name in keep:
            continue
        with contextlib.suppress(OSError):
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)


def put_aside(folder):
    """An older membership of the same team keeps its files under another name, without the token."""
    n = 1
    while (folder.with_name(folder.name + ".before-" + str(n))).exists():
        n += 1
    (folder / board_team.TEAM_FILE).unlink(missing_ok=True)
    folder.rename(folder.with_name(folder.name + ".before-" + str(n)))
