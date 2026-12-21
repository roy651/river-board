"""After the conversation behind a session ends, the page marks that session "not listening" a minute later.

1. t1 in proj-a: /river-board:board open, and a card of the home session is added.
2. t1 ends (/exit). board.py sessions lists proj-a as last heard, not listening.
3. The home session's cards are set idle (a running card makes the session busy, which the page gives ten minutes,
   not one). A page opened on the board and kept open 65 seconds marks proj-a not listening, with its tooltip (needs
   Node with Playwright, else skipped).
"""

import json
import time

NAME = "not-listening"
OBJECTIVES = ["O2"]
COVERS = ["skills/board/board.html", "skills/board/board_server.py", "skills/board/board_hooks.py", "skills/board/board_doctor.py"]
TURNS = 1
MINUTES = 4


def run(box):
    proj_a = box.folder("proj-a")

    box.start("t1", proj_a)
    box.say("t1", "/river-board:board open")
    box.require("board opened in proj-a", (proj_a / ".claude" / "board.json").exists())
    box.check_server_code(proj_a)
    made = box.cli(proj_a, "new-card", "home-card", "A card of the home session")
    box.require("a home card", made.returncode == 0, made.stderr.strip())

    box.end("t1")
    time.sleep(3)
    home = next((row for row in box.cli(proj_a, "sessions").stdout.splitlines() if row.startswith("proj-a ")), "")
    box.check("after t1 ended: proj-a last heard, not listening", "listening" not in home and "last heard" in home, home)

    for line in box.cli(proj_a, "list", "streams").stdout.splitlines():
        card = json.loads(line)
        if card["data"].get("state") == "running" and (card["data"].get("owner") or "proj-a") == "proj-a":
            box.cli(proj_a, "update", "streams", card["id"], "--data", json.dumps({"state": "idle"}))
    seen = box.page_check(proj_a, "proj-a", 65)
    if seen is None:
        box.skip("the page marks proj-a not listening", "Node with Playwright not found (set NODE_PATH)")
    else:
        box.check("the page marks proj-a not listening, with its tooltip", seen["notListening"] and "proj-a" in seen["tip"], str(seen))

    box.check_own_copy("t1")
