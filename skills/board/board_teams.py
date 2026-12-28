"""Several teams on one server, from a board: opening a team with a one-time link of the server's owner, the owner's
list of teams, and the team's name (river_hub.py, "Several teams on one server"). And what an admin does to their own team:
taking a member out, and closing it. `link` is the board's
board_team.TeamLink, which asks the hub, and `teams` its board_memberships.Teams."""

from board_cards import Refused

TOO_OLD = "the hub is older than 0.48.0"
CANNOT_CLOSE = "the team's server is older than 0.59.1: update it first"


def open_team(teams, body):
    """POST /api/team/open {link, team, name, timeZone}: opens a team; this board is its first member, and its admin."""
    opening = {}
    for key, whose in (("team", "the team"), ("name", "you")):
        opening[key] = " ".join(body[key].split()) if isinstance(body.get(key), str) else ""
        if not opening[key]:
            raise Refused(400, "a new team needs a name for " + whose)
    return teams.join(body.get("link"), body.get("timeZone"), opening)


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


def make_pass(link, body):
    """POST /api/team/pass: a one-time link that opens a new team."""
    return link.ask_hub("POST", "/api/passes", {})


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


ACTIONS = {"rename": rename, "pass": make_pass}
BY_THE_PERSON = {"remove": remove_member, "closeown": close_own, "close": close_team}
