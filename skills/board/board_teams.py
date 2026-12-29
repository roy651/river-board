"""Several teams on one server, from a board: opening a team with a one-time link of the server's owner, the owner's
list of teams, and the team's name (river_hub.py, "Several teams on one server"). And what an admin does to their own team:
taking a member out, closing it, and the links that let somebody onto it. `link` is the board's
board_team.TeamLink, which asks the hub."""

import sys

import board_join
from board_cards import Refused

TOO_OLD = "the hub is older than 0.48.0"
CANNOT_CLOSE = "the team's server is older than 0.59.1: update it first"
CANNOT_TAKE_BACK = "the team's server is older than 0.60.1: update it first"


def open_team(link, body):
    """POST /api/team/open {link, team, name, timeZone}: opens a team; this board is its first member, and its admin."""
    opening = {}
    for key, whose in (("team", "the team"), ("name", "you")):
        opening[key] = " ".join(body[key].split()) if isinstance(body.get(key), str) else ""
        if not opening[key]:
            raise Refused(400, "a new team needs a name for " + whose)
    return link.join(body.get("link"), body.get("timeZone"), opening)


def rename(link, body):
    """POST /api/team/rename {name}: an admin's change of the team's name. Boards show it at their next roster read."""
    if link.cached_server() is None:
        raise Refused(409, TOO_OLD)
    answer = link.ask_hub("POST", "/api/team", {"name": body.get("name")})
    link.read_roster_now()
    return answer


def server(link):
    """GET /api/team/server: the teams of the server, for its owner. The hub refuses anyone else (403)."""
    return link.ask_hub("GET", "/api/teams")


def close_team(link, body):
    """POST /api/team/close {team, name}: the owner closes a team, whose name says that it is meant."""
    return link.ask_hub("POST", "/api/teams/close", {"team": body.get("team"), "name": body.get("name")})


# What the page alone asks for (board_server.team_action): a guard against an agent that does it by mistake, not against a program that means
# to. None of it waits in the outbox: without the hub's answer nothing is done.

def remove_member(link, body):
    """POST /api/team/remove {member}: an admin takes somebody out of the team. One who is out already is what was asked for."""
    try:
        link.ask_hub("POST", "/api/remove", {"member": body.get("member")})
    except Refused as refusal:
        if refusal.status != 502:  # the hub answered: the page shows who is there now
            link.read_roster_now()
        if refusal.status != 404:
            raise
    link.read_roster_now()
    return {"removed": body.get("member")}


def close_own(link, body):
    """POST /api/team/closeown {name}: an admin closes the team this board is on, whose name says that it is meant."""
    if "ownerHere" not in (link.cached_server() or {}):
        raise Refused(409, CANNOT_CLOSE)
    answer = link.ask_hub("POST", "/api/close", {"name": body.get("name")})
    link.read_roster_now()  # the hub knows this board no more, and says why
    return answer


# The links that let somebody onto the team ("invites"), or open a new one ("passes", for the owner of the server). `kind` in a body is one of the two.

def make_invite(link, body):
    """POST /api/team/invite {name, role}: a one-time link for this person."""
    return new_link(link, "invites", "/api/invites", {"name": body.get("name"), "role": body.get("role") or "member"})


def make_pass(link, body):
    """POST /api/team/pass: a one-time link that opens a new team."""
    return new_link(link, "passes", "/api/passes", {})


def new_link(link, kind, path, body):
    """What the hub answers for a new link, with the line for somebody without River Board. The board keeps the link, to show it again. When it
    cannot, the person still gets it now. A hub before 0.60.1 gives no id for a link that opens a team, and has no list to show it in."""
    team = link.team()
    made = link.ask_hub("POST", path, body)
    about = made.get("invite") or made
    if about.get("id"):
        quietly(link.keep_link, team, about["id"], kind, made["link"], about["expiresAt"])
    return dict(made, line=board_join.install_line(made["link"])) if kind == "invites" else made


def quietly(change, *given):
    """A change of the board's own file, after the hub has done its part: a disk that is full does not undo that."""
    try:
        change(*given)
    except OSError as error:
        print("The file of the links for the team was not written: " + str(error), file=sys.stderr, flush=True)


def copy_link(link, body):
    """POST /api/team/copylink {id}: a link this board made, once more. The hub is asked first whether it still works; while it does not answer, the board gives what it has."""
    link_id = str(body.get("id"))
    kept = link.kept_links().get(link_id)
    if kept:
        try:
            link.read_links(kept["kind"])
        except Refused as refusal:
            if refusal.status != 502:
                raise
        kept = link.kept_links().get(link_id)
    if not kept:
        raise Refused(404, "this link was used, has run out or was taken back")
    return dict({"link": kept["link"]}, **({"line": board_join.install_line(kept["link"])} if kept["kind"] == "invites" else {}))


def remove_link(link, body):
    """POST /api/team/removelink {kind, id}: the link stops working at once."""
    kind, link_id = kind_of(body), str(body.get("id"))
    take_back(lambda: link.ask_hub("POST", "/api/" + kind + "/remove", {"id": link_id}))
    quietly(link.drop_links, [link_id])
    return {"removed": link_id}


def renew_link(link, body):
    """POST /api/team/renewlink {kind, id}: a new link in place of this one, which stops working in the same step. Answered as a new one is."""
    kind, link_id = kind_of(body), str(body.get("id"))
    made = take_back(lambda: new_link(link, kind, "/api/" + kind + "/renew", {"id": link_id}))
    quietly(link.drop_links, [link_id])
    return made


def kind_of(body):
    if body.get("kind") not in ("invites", "passes"):
        raise Refused(400, "kind is invites or passes")
    return body["kind"]


def take_back(ask):
    try:
        return ask()
    except Refused as refusal:
        if refusal.status == 404 and str(refusal) == "no such address":
            raise Refused(409, CANNOT_TAKE_BACK)
        raise


ACTIONS = {"open": open_team, "rename": rename}
MAKES_A_LINK = {"invite": make_invite, "pass": make_pass}  # for the page alone too, but one from before 0.60.1 sends no `page`
BY_THE_PERSON = {"remove": remove_member, "closeown": close_own, "close": close_team, "copylink": copy_link, "removelink": remove_link, "renewlink": renew_link}
