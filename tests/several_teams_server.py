"""The board's server with the presses of the builds to come, which no page has yet: test_several_teams_0600.py runs its boards on it. Beside that it is the server itself.

POST /test/beside {link, opening}: the board joins one more team. /test/set {board, key}: who sees a board, confirmed with what is so now, or with `confirmed`. /test/folders: the files
move. /test/write {writes, seenBy}: a press that names the team. /test/seen: the settings, the folders, and who sees each card."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "board"))
import board_memberships  # noqa: E402
import board_server  # noqa: E402


class Handler(board_server.Handler):
    def route_post(self, url):
        if not url.path.startswith("/test/"):
            super().route_post(url)
            return
        body, teams, store = self.read_json(), self.server.teams, self.server.store
        act = url.path[len("/test/"):]
        if act == "beside":
            answer = teams.join_beside(body["link"], opening=body.get("opening"))
        elif act == "set":
            teams.set_board(body["board"], body["key"], body.get("confirmed", {"team": body["key"], "people": teams.people(body["key"])}))
            answer = {}
        elif act == "folders":
            teams.into_folders()
            answer = {}
        elif act == "write":
            answer = {"results": store.write(body["writes"], seen_by=body.get("seenBy", ""))}
        else:
            with store.lock:
                answer = {"settings": teams.settings, "keys": teams.keys(), "folders": [str(folder) for folder in board_memberships.folders(teams.board_dir)],
                          "cards": {card_id: teams.seer(card_id) for card_id in store.docs["streams"]}}
        self.send_json(200, answer)


if __name__ == "__main__":
    board_server.Handler = Handler
    board_server.main()
