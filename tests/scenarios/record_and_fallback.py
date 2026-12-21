"""A conversation opens a board; its record names it; board.py finds that board from a folder with no board, and stops
with exit code 5 in a folder whose board does not know the conversation.

1. t1 in proj-a: /river-board:board open. The board exists, its record holds t1's conversation id and folder, and
   board.py sessions lists proj-a as listening, with t1's resume command.
2. board.py status as t1 from loose (no board there or above): it uses proj-a and says so, exit 0.
3. A second board, proj-b, opened without a conversation. board.py status as t1 from proj-b: exit 5, with the
   --project command for each board.
"""

NAME = "record-and-fallback"
OBJECTIVES = ["O1", "O2"]
COVERS = ["skills/board/board.py", "skills/board/board_server.py", "skills/board/board_doctor.py", "skills/board/agent*.py",
          "skills/board/board_hooks.py", "skills/board/SKILL.md"]
TURNS = 1
MINUTES = 4


def run(box):
    proj_a, proj_b, loose = box.folder("proj-a"), box.folder("proj-b"), box.folder("loose")

    t1 = box.start("t1", proj_a)
    box.say("t1", "/river-board:board open")
    box.require("board opened in proj-a", (proj_a / ".claude" / "board.json").exists())
    record = box.session_record(proj_a).get(t1.sid, {})
    box.check("the record holds t1's conversation and folder", record.get("folder") == str(proj_a), str(record))
    sessions = box.cli(proj_a, "sessions").stdout
    line = next((row for row in sessions.splitlines() if t1.sid in row), "")
    box.check("board.py sessions: t1 listening, with its resume command", "listening" in line and "--resume " + t1.sid in line, sessions.strip())

    status = box.cli(loose, "status", as_label="t1")
    box.check("from a folder with no board: proj-a is used, and said", status.returncode == 0 and "No board here or above: using" in status.stderr
              and str(proj_a) in status.stderr, "exit " + str(status.returncode) + ": " + status.stderr.strip())

    opened = box.open_board(proj_b)   # with no conversation behind it
    if opened.returncode != 0:
        box.skip("exit 5 on another conversation's board", "could not open proj-b's board: " + opened.stderr.strip())
    else:
        wrong = box.cli(proj_b, "status", as_label="t1")
        box.check("on a board without t1's record: exit 5 with both --project commands",
                  wrong.returncode == 5 and wrong.stderr.count("--project") >= 2, "exit " + str(wrong.returncode) + ": " + wrong.stderr.strip())

    box.check_own_copy("t1")
