"""What a page on which nothing was drawn says of itself (guard.js), in .claude/board/not_drawn.jsonl: a line each, the newest KEPT of them.

It holds the text of the error, versions, sizes and counts, and no text of a card. Nothing sends it anywhere."""

import json
import threading
from datetime import datetime, timezone

from board_cards import Refused

FILE, KEPT, LONGEST = "not_drawn.jsonl", 20, 8000
lock = threading.Lock()


def note(board_dir, told, version, browser):
    line = json.dumps({"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "version": version, "browser": str(browser or "")[:300], "page": told}, ensure_ascii=False)
    if len(line) > LONGEST:
        raise Refused(413, "too long")
    path = board_dir / FILE
    with lock:
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        path.write_text("\n".join([*lines, line][-KEPT:]) + "\n", encoding="utf-8")
