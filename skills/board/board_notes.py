"""The words of a tracking card: what the person's note to teammates waits for, and how it ended. Pure functions over the
card's `team`: `to` [{id, name}], `status` {member id: {name, taken, answered, done, left, answer, endedAt}}, `fyi`, `all`,
and `expects`, what ends the wait: "answer" (a reply is enough), "done" (they mark it done, also when absent) or "read"
(they saw it: the note is an FYI)."""

EXPECTS = ("answer", "done", "read")
ON_ITS_WAY = "On its way: the hub has not taken it yet"
SENT = "Sent, not opened yet"


def has_ended(entry, expects):
    """Whether this recipient owes nothing more. One who left the team, or was removed, owes nothing."""
    if entry.get("done") or entry.get("left"):
        return True
    return bool(entry.get("answered")) if expects == "answer" else bool(entry.get("taken") or entry.get("answered")) if expects == "read" else False


def line_of(entry, expects):
    """Where one recipient stands, as a line of its own on a card with one recipient."""
    name = entry["name"]
    if entry.get("done") and not entry.get("answered"):
        return ("Read by " if expects == "read" else "Marked done by ") + name + ("" if expects == "read" else ", without an answer")
    if entry.get("left") and not entry.get("answered"):
        return name + " left the team"
    if entry.get("answered"):
        return "Answered" + ("" if has_ended(entry, expects) else ", not done yet")
    if entry.get("taken"):
        return "Read by " + name if expects == "read" else "Taken by " + name + (", not done yet" if expects == "done" else ", no answer yet")
    return SENT


def lines_of(to, status, expects):
    """The card's line, and with several recipients one line for each, the name first."""
    entries = [dict(status.get(member["id"]) or {}, name=member["name"]) for member in to]
    if len(entries) == 1:
        return line_of(entries[0], expects)
    def short(entry):
        words = line_of(entry, expects).replace(" by " + entry["name"], "").replace(entry["name"] + " ", "")
        return entry["name"] + ": " + words[:1].lower() + words[1:]
    return "\n".join(short(entry) for entry in entries)


def ending(entry, expects):
    """How it ended with one recipient, one sentence."""
    name, at = entry["name"], entry.get("endedAt")
    when = " at " + at[11:16] + " UTC" if isinstance(at, str) else ""
    if entry.get("left") and not entry.get("done"):
        return name + " left the team" + ("" if entry.get("answered") else " without an answer") + "."
    if expects == "read":
        return name + " read it" + when + "."
    if not entry.get("done"):
        return name + " answered" + when + "."
    if entry.get("answer"):
        return name + " marked it done" + when + ": " + entry["answer"]
    return name + " marked it done" + when + ", " + ("after an answer." if entry.get("answered") else "without an answer.")


def progress(to, status, data):
    """A tracking card's fields that follow its recipients: blocked with where each stands, then done with how it ended."""
    to = to or [{"id": key, "name": value.get("name", key)} for key, value in status.items()]
    expects = (data.get("team") or {}).get("expects")
    waiting = [member for member in to if not has_ended(status.get(member["id"]) or {}, expects)]
    fields = {"state": "blocked" if waiting else "done", "blocked": lines_of(to, status, expects) if waiting else None}
    if data.get("blocks"):
        fields["blocks"] = None  # the table of recipients on a card made before 0.43.0
    if not waiting and data.get("state") != "done":
        fields["summary"] = " ".join(ending(dict(status.get(member["id"]) or {}, name=member["name"]), expects) for member in to)
    return fields
