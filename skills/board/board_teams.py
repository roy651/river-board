"""Several teams on one server, from a board: opening a team with a one-time link of the server's owner, the owner's
list of teams, and the team's name (river_hub.py, "Several teams on one server"). `link` is the board's
board_team.TeamLink, which asks the hub."""

from board_cards import Refused

TOO_OLD = "the hub is older than 0.48.0"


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


def make_pass(link, body):
    """POST /api/team/pass: a one-time link that opens a new team."""
    return link.ask_hub("POST", "/api/passes", {})


def close_team(link, body):
    """POST /api/team/close {team, name}: the owner closes a team, whose name says that it is meant."""
    return link.ask_hub("POST", "/api/teams/close", {"team": body.get("team"), "name": body.get("name")})


ACTIONS = {"open": open_team, "rename": rename, "pass": make_pass, "close": close_team}
