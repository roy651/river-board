"""A form of an agent whose question is the title of a field, not the form's message (the adapter's DRIVE_FORM_FIELDS), as asks of
one question each (board_driver.py). A field named like another one with "_other" behind it is that one's place for words.

Each question becomes an ask of its own, all at once, so that the person answers them in one go. The agent waits for one answer to
its form: Form keeps the answers until the last one is there."""

OTHER = "_other"


class Form:
    """What is known of a form with its questions on the card."""

    def __init__(self, count):
        self.count = count      # how many questions it has
        self.contents = []      # the answers so far, as the form takes them
        self.said = []          # the same for the agent's eyes: (question, answer)
        self.over = False       # the agent has its answer

    def take(self, result):
        """The answer for the agent, or None while a question is open. One that ends without an answer ends the form."""
        if self.over:
            return None
        if result.get("action") != "accept":
            self.over = True
            return result
        self.contents.append(result["content"])
        self.over = len(self.contents) == self.count
        return {"action": "accept", "content": {key: value for content in self.contents for key, value in content.items()}} if self.over else None


def questions_of(params):
    """The params of a form as those of one form per question, each with the question as its message."""
    schema = params.get("requestedSchema") if isinstance(params.get("requestedSchema"), dict) else {}
    fields = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    questions = []
    for key, field in fields.items():
        if key.endswith(OTHER) and key[:-len(OTHER)] in fields:
            continue
        own = {name: fields[name] for name in (key, key + OTHER) if name in fields}
        title = field.get("title") if isinstance(field, dict) else None
        needed = [name for name in schema.get("required") or [] if name in own]
        questions.append(dict(params, message=title or params.get("message"), requestedSchema=dict(schema, properties=own, required=needed)))
    return questions


def split(request):
    """The request as one per question, which share the Form that collects their answers. One question needs none."""
    questions = questions_of(request.get("params") or {})
    shared = {"form": Form(len(questions))} if len(questions) > 1 else {}
    return [dict(request, params=params, **shared) for params in questions]
