"""Whose the board's home session is, for an agent that has a session name of its own and worked as the home session before it had one
(Codex, the adapter's WAS_THE_HOME_SESSION and DRIVE_ONLY_ITS_NAME).

A card with no owner is the home session's, and so are most cards of a board that Claude Code opened. A note there is for the one who
works there, and costs a turn of another agent when it goes astray. So such an agent counts as the home session only on a board that was
always its: a conversation of it is known there, and none of any other agent, neither by the session record, nor by the waiters, nor by what is
written on the cards. A record that forgot the conversation behind a line leaves it out too.

With Connect the person can give a conversation of such an agent any name (board_connect.py). The board runs the agent under that name too, but
not when another agent ever worked under it: the cards of the name may still be that one's.
"""

import board_offers

CLAUDE = "claude"   # the agent of a record from before river-board named one, and of every waiter


def always_its(adapter, home, records, waiters, lines):
    """`records` is the session record, `waiters` the session names a waiter ever listened under, `lines` the chat lines."""
    if not home:
        return False
    if not only_its(adapter, home, records, waiters):
        return False
    wrote = {line.get("sid") for line in lines if line.get("sid")}
    return all((records.get(sid) or {}).get("agent") == adapter.NAME for sid in wrote)


def only_its(adapter, name, records, waiters):
    """Whether a conversation of the agent worked under the name, and as far as known none of another."""
    here = [entry for entry in records.values() if entry.get("folderSession") == name or name in (entry.get("names") or {})]
    return bool(here) and name not in waiters and all((entry.get("agent") or CLAUDE) == adapter.NAME for entry in here)


def may_run(store, name, adapter):
    """Whether the board may run this agent for the session `name`, whose newest conversation is the agent's. The caller holds the
    store's lock."""
    if not getattr(adapter, "DRIVE_ONLY_ITS_NAME", False) or name == adapter.SESSION_NAME:
        return True
    if name != store.home_session():
        project = store.pointer_file.parent.parent
        given = {sid for sid, answer in board_offers.answers(project).items() if isinstance(answer, dict) and answer.get("answer") == "connect" and answer.get("name") == name}
        return any((store.records.get(sid) or {}).get("agent") == adapter.NAME for sid in given) and only_its(adapter, name, store.records, store.claude_ids)
    return always_its(adapter, name, store.records, store.claude_ids, [doc["data"] for doc in store.docs["talk"].values()])
