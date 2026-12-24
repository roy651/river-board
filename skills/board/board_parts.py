"""Whose part of an agent's last message is whose. A turn the board runs can serve several cards (board_driver.py), and each card
gets only what is about it, as if an agent of its own had written it.

The prompt asks for one part per card, each after a line with only the card's number in brackets, such as [W3]. In a message with
such a line nothing else starts a part. Without one, a line that goes on after the bracket does, and in a message without either, an
agent that heads its parts another way ("W3: ...", "**W3**", "- W3: ...") is understood. What stands under no card's number goes, paragraph
by paragraph, to the cards it names, and to all of them when it names none, so that nothing is lost."""

import re

RULE = ("Write only about this card, as if another agent did the others. Name another card only when it matters for this one, for example "
        "\"This waits until W3 is done\" or \"My commit is blocked by W3\". Write no heading with the card's own number.")


def rule(labels):
    """What the prompt says of the last message, for a turn on the cards of these labels."""
    if len(labels) < 2:
        return "Your last message goes on this card only. " + RULE
    return ("The replies are on " + str(len(labels)) + " cards: " + ", ".join(labels) + ". Each card gets only its own part of your last message: start each part with "
            "a line that holds only the card's number in brackets, such as [" + labels[0] + "], and write nothing before the first. In each part: " + RULE)


def names_of(labels):
    return "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))


def bracketed(labels, alone=False):
    """Matches a line that starts a card's part the way the prompt asks for: its number in brackets, and what may follow, or
    with `alone` nothing. Not a list item, nor a link."""
    return re.compile(r"\s*(?:#{1,6}\s+)?[*_`]*\[(" + names_of(labels) + r")\](?!\()[*_`]*(?:\s*[:–—][*_]*)?\s*" + ("" if alone else r"(\S.*)?"), re.IGNORECASE)


def heading(labels):
    """Matches a line that starts a card's part in another way: its number, alone or before a colon, a dash or a full stop."""
    names = names_of(labels)
    return re.compile(r"\s*(?:#{1,6}\s+|[-*+•]\s+|\d+[.)]\s+)?[*_`\[(]*(" + names + r")[*_`\])]*(?:\s*|\s*[:–—][*_]*\s*(\S.*)?|\s+-\s+(\S.*)|\.[*_]*\s+(\S.*))", re.IGNORECASE)


def paragraphs(lines):
    """The lines in groups, split at the empty ones outside a code block."""
    groups, fenced = [[]], False
    for line in lines:
        fenced ^= line.lstrip().startswith("```")
        if line.strip() or fenced:
            groups[-1].append(line)
        elif groups[-1]:
            groups.append([])
    return ["\n".join(group) for group in groups if group]


def outside_code(text):
    """(line, whether it stands outside a code block) for each line of the text."""
    lines, fenced = [], False
    for line in text.split("\n"):
        lines.append((line, not fenced))
        fenced ^= line.lstrip().startswith("```")
    return lines


def parts(text, labels):
    """{label: its part of the text, "" when there is none}."""
    if not labels:
        return {}
    lines, before, own = outside_code(text), [], {label: [] for label in labels}
    asked_for = (bracketed(labels, alone=True), bracketed(labels))
    starts = next((form for form in asked_for if any(outside and form.fullmatch(line) for line, outside in lines)), heading(labels))
    named = {label.lower(): label for label in labels}
    current = before
    for line, outside in lines:
        found = starts.fullmatch(line) if outside else None
        if found:
            current = own[named[found.group(1).lower()]]
            rest = next((words for words in found.groups()[1:] if words), "")
            line = rest[:-2].rstrip() if rest.endswith("**") and rest.count("**") % 2 else rest  # "**W3: Done**"
            current.append("")
        current.append(line)

    def names(paragraph, label):
        return re.search(r"(?<![\w.-])" + re.escape(label) + r"(?!\w|\.\d)", paragraph, re.IGNORECASE)

    result = {}
    for label in labels:
        shared = [paragraph for paragraph in paragraphs(before) if names(paragraph, label) or not any(names(paragraph, other) for other in labels)]
        result[label] = "\n\n".join(part for part in shared + ["\n".join(own[label]).strip()] if part).strip()
    return result
