"""A second conversation joins a board under its own name; a card moved to it wakes it; its record outlives it.

1. t1 in proj-a: /river-board:board open (home session proj-a).
2. t2 in proj-a: "Work on the board as bee.", then /river-board:board. board.py sessions lists proj-a first, then bee
   listening, each with its own conversation's resume command.
3. A card of the home session is moved to bee, as the page's "Move to session..." does. t2 wakes by itself, reads the
   `moved` item (its seenAt is stamped) and the card's owner is bee.
4. t2 ends (/exit). board.py sessions still lists bee, no longer listening, with its resume command.
"""

import json
import time

NAME = "second-session-and-move"
OBJECTIVES = ["O2", "O3", "O4"]
COVERS = ["skills/board/board.py", "skills/board/board_server.py", "skills/board/board_cards.py", "skills/board/board_doctor.py",
          "skills/board/board_hooks.py", "skills/board/board.html", "skills/board/SKILL.md"]
TURNS = 4
MINUTES = 8


def run(box):
    proj_a = box.folder("proj-a")

    t1 = box.start("t1", proj_a)
    box.say("t1", "/river-board:board open")
    box.require("board opened in proj-a", (proj_a / ".claude" / "board.json").exists())
    box.check_server_code(proj_a)

    t2 = box.start("t2", proj_a)
    box.say("t2", "Work on the board as bee.")
    box.say("t2", "/river-board:board")
    rows = box.cli(proj_a, "sessions").stdout.strip().splitlines()
    bee = next((row for row in rows if row.startswith("bee ")), "")
    box.check("sessions: the home session first", bool(rows) and rows[0].startswith("proj-a ") and t1.sid in rows[0], "\n".join(rows))
    box.check("sessions: bee listening, with t2's resume command", "listening" in bee and "--resume " + t2.sid in bee, bee)

    made = box.cli(proj_a, "new-card", "moved-card", "A card for bee")
    box.require("a home card to move", made.returncode == 0, made.stderr.strip())
    box.api(proj_a, "POST", "/api/move-session", {"card": "moved-card", "session": "bee"})
    woke = box.wait_busy("t2", 120)
    box.check("t2 woke by itself for the moved card", woke)
    if woke:
        box.wait_idle("t2", 420, first_pause=1)
    items = [json.loads(line) for line in box.cli(proj_a, "query", "items", "stream=moved-card").stdout.splitlines() if line.strip()]
    moved = [item for item in items if item["data"].get("kind") == "moved"]
    box.check("t2 read the moved item", bool(moved) and all(item["data"].get("seenAt") for item in moved), str([m["data"] for m in moved]))
    owner = json.loads(box.cli(proj_a, "get", "streams", "moved-card").stdout or "{}").get("data", {}).get("owner")
    box.check("the card is bee's", owner == "bee", "owner " + str(owner))

    box.end("t2")
    time.sleep(3)
    bee = next((row for row in box.cli(proj_a, "sessions").stdout.splitlines() if row.startswith("bee ")), "")
    box.check("after t2 ended: bee kept, not listening, with its resume command",
              "listening" not in bee and "last heard" in bee and "--resume " + t2.sid in bee, bee)

    box.check_own_copy("t1")
    box.check_own_copy("t2")

