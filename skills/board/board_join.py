"""The installer's --join: the board of the folder joins the team of an invite link (board_install.py).

The link is a secret, since whoever has it can join in the person's place. install.sh hands it over on the standard input, so it
is an argument of no process but the shell the person typed it for, and from here it goes to the board's own server, in the body of
a request. It is never printed or written, only the server it names.
"""

import http.client
import re
import shlex
import sys
from urllib.parse import urlparse

import board_memberships
import board_team
import board_updates

LINK = re.compile(r"https?://[A-Za-z0-9.:\[\]-]+/join/[A-Za-z0-9._~-]+")   # what a line to paste into a terminal may hold
AGAIN = "Ask an admin of the team for a new link, and paste it on the board: the plus button, Join a team."


def install_line(link):
    """The line that installs River Board and joins with this link, for the invite on the team's page. None for a link that does not
    look like one: nobody should paste that into a terminal."""
    return board_updates.INSTALL_LINE + " -s -- --join " + shlex.quote(link) if isinstance(link, str) and LINK.fullmatch(link) else None


def plain(text):
    """A name the team server sent, without what a terminal would act on."""
    return "".join(letter for letter in str(text or "") if letter.isprintable())[:200]


class Join:
    """The join the person asked for with --join. `why_not` says why there is none, for a board that is on a team already."""

    def __init__(self, link, project):
        import board  # board.py imports the server, which imports this file
        self.link, self.why_not = link, ""
        self.project = board.board_folder(project)[0]  # a folder can work on the board of another one
        self.elsewhere = self.project != project.resolve()
        url = urlparse(link)
        self.server = url.scheme + "://" + url.netloc
        there = board_memberships.folders(board.board_dir(self.project))
        team = board_updates.read_json(there[0] / board_team.TEAM_FILE) if there else None
        if isinstance(team, dict):
            self.why_not = "The board is on the team \"" + plain(team.get("team")) + "\" already, so your invite link is not used. To change teams, leave that one first: the i on the team's tab, then Settings."

    def line(self):
        """What the person reads of it before the question."""
        import board_install
        which = "The board of " + board_install.tilde(self.project) + ", which this folder works on," if self.elsewhere else "The board"
        return self.why_not or (which + " joins the team of your invite link, on the team server " + self.server + ". Whoever runs that server can read the cards your team shares. "
                                "The team's tab on the board asks you which of yours to share.")

    def go(self):
        """Joins, through the board's server. Gives (whether it did, what to tell the person)."""
        import board
        import board_digest
        import board_install
        server, _ = board_install.answering_server(self.project)
        if server is None:
            return False, "The board did not join the team, since its server does not answer. Run the same line again: the link was not used."
        try:
            status, answer = board.request(server, "POST", "/api/team/join", {"link": self.link, "timeZone": board_digest.machine_zone()})
        except (OSError, ValueError, http.client.HTTPException) as error:
            return False, "The board did not join the team: " + type(error).__name__ + ". Look at the board. If it has no tab with a team's name, run the same line again."
        if status == 200:
            shares = "nothing is shared before you answer there" if "waits" in str(answer.get("sharing")) else str(answer.get("sharing"))
            return True, "The board is on the team \"" + plain(answer.get("team")) + "\" now, as " + plain(answer.get("name")) + ". Look at the team's tab on the board: " + shares + "."
        reason = plain(answer.get("error"))
        if status == 502:  # the board's server did not reach the team server
            return False, "The board did not join the team: " + reason + ". Your board works without it. Check the network or the VPN, then run the same line again."
        return False, "The board did not join the team: " + reason + ". Your board works without it. " + AGAIN


def read_link(given=None):
    """The link `given`, or from the standard input, and why it is none ("" when it is one). The words never repeat it."""
    link = (sys.stdin.readline() if given is None else given).strip()
    if urlparse(link).path.endswith(board_team.PASS_END):
        return link, "Nothing was changed: that link opens a new team. Open your board without --join, and paste the link there: the plus button, Open a new team."
    if not LINK.fullmatch(link):
        return link, "Nothing was changed: what came after --join is no invite link. One looks like http://<server>/join/<invite>. Copy the whole line from the invite again."
    return link, ""
