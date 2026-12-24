"""The tabs the board keeps. A session gets a tab when its waiter listens, when a card on the board is its, or when it runs an
area; an agent whose hooks are in the project also when the board first sees them (board_driver.Driver.give_tabs). From then
on it keeps the tab, with no card, after it ended and over a restart of the server, until the person closes the tab on the page.

meta/tabs holds `{sessions: [name]}`, the home session left out: it has a tab in any case. The board's server alone writes it
(Store.keep_tabs and Store.end_waiter)."""

import board_areas

DOCUMENT = "tabs"  # in `meta`


def sessions_of(meta_doc):
    """The names in meta/tabs's document, or []."""
    names = meta_doc["data"].get("sessions") if meta_doc else None
    return [name for name in names if isinstance(name, str) and name] if isinstance(names, list) else []


def sessions_in(documents):
    """The sessions that get a tab by these documents, each (collection, id, document or None): the owners of the cards that
    are not archived, and the sessions of the areas."""
    names = set()
    for collection, doc_id, doc in documents:
        if collection == "streams" and doc and not doc["data"].get("archived"):
            names.add(doc["data"].get("owner"))
        elif collection == "meta" and doc_id == board_areas.DOCUMENT:
            names |= {entry["session"] for entry in board_areas.entries_of(doc)}
    return {name for name in names if isinstance(name, str) and name}
