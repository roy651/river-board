"""The board's server, which notes in which order its threads take its locks: it is started as board_server.py is, by test_lock_order.py. Each pair of locks, the second taken by a thread that
held the first, goes once as a line of JSON into the file that LOCK_ORDERS names: [first, second, where the second was taken]. A lock is called by its class and the line that makes it."""

import json
import os
import runpy
import sys
import threading
import traceback
from pathlib import Path

BOARD = Path(__file__).resolve().parents[1] / "skills" / "board"
ours, seen = threading.local(), set()   # ours.held: the locks that this thread holds, in their order


def called(frame):
    owner = frame.f_locals.get("self")
    return (type(owner).__name__ + " " if owner is not None else "") + Path(frame.f_code.co_filename).name + ":" + str(frame.f_lineno)


class Watched:
    def __init__(self, lock, name):
        self.lock, self.name = lock, name

    def acquire(self, blocking=True, timeout=-1):
        held = ours.__dict__.setdefault("held", [])
        waits = blocking and timeout == -1 and self not in held   # not for one that the thread has already, nor when it gives up
        for other in held if waits else []:
            if other.name != self.name and (other.name, self.name) not in seen:
                seen.add((other.name, self.name))
                where = [Path(call.filename).name + ":" + str(call.lineno) + " " + call.name for call in traceback.extract_stack()[:-1] if str(BOARD) in call.filename]
                with open(os.environ["LOCK_ORDERS"], "a") as file:
                    file.write(json.dumps([other.name, self.name, where[-6:]]) + "\n")
        taken = self.lock.acquire(blocking, timeout)
        if taken:
            held.append(self)
        return taken

    def release(self):
        held = ours.held
        del held[len(held) - 1 - held[::-1].index(self)]
        self.lock.release()

    def locked(self):
        return self.lock.locked()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *error):
        self.release()


def watching(real):
    def make():
        frame = sys._getframe(1)
        return Watched(real(), called(frame)) if str(BOARD) in frame.f_code.co_filename else real()
    return make


if __name__ == "__main__":
    threading.Lock, threading.RLock = watching(threading.Lock), watching(threading.RLock)
    sys.path[0] = str(BOARD)
    runpy.run_path(str(BOARD / "board_server.py"), run_name="__main__")
