"""Whose the board's home session is, for an agent that has a session name of its own and worked as the home session before it had one
(Codex, the adapter's WAS_THE_HOME_SESSION and DRIVE_ONLY_ITS_NAME).

A card with no owner is the home session's, and so are most cards of a board that Claude Code opened. A note there is for the one who
works there, and costs a turn of another agent when it goes astray. So such an agent counts as the home session only on a board that was
always its: a conversation of it is known there, and none of any other agent, neither by the session record, nor by the waiters, nor by what is
written on the cards. A record that forgot the conversation behind a line leaves it out too.
"""

CLAUDE = "claude"   # the agent of a record from before river-board named one, and of every waiter


def always_its(adapter, home, records, waiters, lines):
    """`records` is the session record, `waiters` the session names a waiter ever listened under, `lines` the chat lines."""
    if not home or home in waiters:
        return False
    here = [entry for entry in records.values() if entry.get("folderSession") == home or home in (entry.get("names") or {})]
    if not here or any((entry.get("agent") or CLAUDE) != adapter.NAME for entry in here):
        return False
    wrote = {line.get("sid") for line in lines if line.get("sid")}
    return all((records.get(sid) or {}).get("agent") == adapter.NAME for sid in wrote)


def may_run(store, name, adapter):
    """Whether the board may run this agent for the session `name`, whose newest conversation is the agent's. The caller holds the
    store's lock."""
    if not getattr(adapter, "DRIVE_ONLY_ITS_NAME", False) or name == adapter.SESSION_NAME:
        return True
    return name == store.home_session() and always_its(adapter, name, store.records, store.claude_ids, [doc["data"] for doc in store.docs["talk"].values()])
