"""A client of the app server that Codex has for programs (`codex app-server`: JSON messages, one per line, on its standard input and
output). To its caller it is an AcpClient: it takes that protocol's calls and gives that protocol's messages, so
board_driver.py and board_watch.py drive both kinds of agent with the same code. The facts are in docs/agents/codex.md.

What it makes of what:
- `initialize`, `session/new`, `session/load`, `session/prompt` and `session/cancel` become the handshake, `thread/start`,
  `thread/resume` with the conversation so far, `turn/start` and `turn/interrupt`. Any other call goes out as it is.
- The items of a turn become its updates: words, thoughts, tool calls with their output, the plan. `turn/completed` ends the prompt,
  with the tokens it took.
- A request for a command, a change to files, more access or a tool of an MCP server becomes a permission request with two options: Allow
  once and Deny. Its "for the session" and "always for commands that begin so" are not offered: what they let through later is
  not plain. Questions become a form. A request this client does not know goes on as it is, and the driver refuses it.
- The person decides, always: with a writable sandbox Codex would let a model of its own answer the requests (`auto_review`), and a
  conversation set to never ask in a terminal stays so. So the reviewer, the asking and the sandbox are named at each start, resume and
  turn, and no turn starts when the server confirms anything else (check_settings).
- The program ends by itself once its input closes, and with it the commands it runs. Those are in groups of their own, so ending the program's group
  would leave them: it gets END_SECONDS, and an interrupt before.
"""

import json
import os
import re
import shlex
import threading
import time
from pathlib import Path

from acp_client import AcpClient, AgentError, AgentGone, Call

STEP_SECONDS = 50        # for one answer of the server; the caller has a deadline of its own for the whole call
HISTORY_SECONDS = 20     # to read the conversation so far, which only the window shows
ONCE_SECONDS = 10        # for a single question (ask_once)
OUTPUT_EVERY = 0.5       # seconds between two updates with the output of a command that runs
OUTPUT_KEPT = 200000     # characters of an output kept while the command runs
SIGNED_OUT, NO_SESSION = -32000, -32002   # the error codes of the other protocol
PROMPT = "prompt"        # the place of the running prompt among the open calls
REVIEWER = {"approvalsReviewer": "user"}
CLOSED = {"sandbox_workspace_write.network_access": False}   # over the person's own settings: the board's server is on the network of this machine, and its key in the project
LIMITS = ("usageLimitExceeded", "sessionBudgetExceeded", "apiKeySpendLimitExceeded", "projectSpendLimitExceeded",
          "organizationSpendLimitExceeded", "gatewaySpendLimitExceeded")
SILENT_ITEMS = ("userMessage", "hookPrompt", "agentMessage", "reasoning", "plan", "contextCompaction", "functionCallOutput",
                "enteredReviewMode", "exitedReviewMode", "sleep", "subAgentActivity")   # those that do nothing outside the conversation
STATES = {"inProgress": "in_progress", "completed": "completed", "failed": "failed", "declined": "failed"}
OPTIONS = [{"optionId": "accept", "name": "Allow once", "kind": "allow_once"}, {"optionId": "decline", "name": "Deny", "kind": "reject_once"}]
# What a request may hold. The board cannot judge one that has more, so the person sees the rest and is asked in any case.
COMMAND_KEYS = {"kind", "threadId", "turnId", "itemId", "startedAtMs", "environmentId", "reason", "command", "cwd", "commandActions", "approvalId",
                "availableDecisions", "proposedExecpolicyAmendment", "proposedNetworkPolicyAmendments", "networkApprovalContext"}
CHANGE_KEYS = {"threadId", "turnId", "itemId", "startedAtMs", "environmentId", "reason", "grantRoot"}


def plain_command(command):
    """The command without the shell Codex starts it in: `/bin/zsh -lc 'ls'` is `ls`. Any other form stays as it is."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    shell = len(parts) == 3 and Path(parts[0]).name in ("sh", "bash", "zsh") and parts[1] in ("-c", "-lc")
    return parts[2] if shell else command


def same_place(one, other):
    """The server gives a folder by its real path, which on a Mac can be another one than the caller's."""
    return os.path.realpath(str(one)) == os.path.realpath(str(other))


def inside(path, folder):
    """The path as the person knows it: without the conversation's folder when it is in there."""
    for start in (str(folder), os.path.realpath(str(folder))):
        if path.startswith(start.rstrip(os.sep) + os.sep):
            return path[len(start.rstrip(os.sep)) + 1:]
    return path


def words(text):
    return {"type": "content", "content": {"type": "text", "text": text}}


def changes_of(item):
    return [change for change in item.get("changes") or [] if isinstance(change, dict) and change.get("path")]


def tool_of(item, folder):
    """The item as a tool call of the other protocol, or None for one that is none. One of a kind not known here counts as a tool: it may
    have done something, which a turn that is cut has to know."""
    kind = item.get("type")
    if kind in SILENT_ITEMS:
        return None
    if kind == "commandExecution":
        command = plain_command(str(item.get("command") or ""))
        wanted = {"command": command}
        if item.get("cwd") and not same_place(item["cwd"], folder):
            wanted["cwd"] = item["cwd"]
        return {"title": command, "kind": "execute", "rawInput": wanted}
    if kind == "fileChange":
        return change_of(item, folder)
    if kind == "webSearch":
        return {"title": "search the web: " + str(item.get("query") or ""), "kind": "search", "rawInput": {"query": item.get("query") or ""}}
    if kind == "imageView":
        return {"title": "look at " + inside(str(item.get("path")), folder), "kind": "read", "locations": [{"path": str(item.get("path"))}]}
    if kind == "mcpToolCall":
        name = str(item.get("server")) + ": " + str(item.get("tool"))
        return {"title": name, "kind": "execute", "rawInput": {"arguments": item.get("arguments")}, "did": "used " + name}  # outside the sandbox, so the card says it
    return {"title": str(item.get("tool") or kind), "kind": "execute"}


def change_of(item, folder):
    changes = changes_of(item)
    paths = [change["path"] for change in changes]
    moved = [change["kind"]["move_path"] for change in changes if isinstance(change.get("kind"), dict) and change["kind"].get("move_path")]
    deletes = bool(changes) and all((change.get("kind") or {}).get("type") == "delete" for change in changes)
    title = ("delete " if deletes else "change ") + ", ".join(inside(path, folder) for path in paths)
    text = "\n\n".join(change["path"] + " (" + str((change.get("kind") or {}).get("type")) + ")\n" + str(change.get("diff") or "") for change in changes)
    return {"title": title, "kind": "delete" if deletes else "edit", "locations": [{"path": path} for path in paths + moved], "content": [words(text)] if text else []}


def output_of(item):
    """What the item gave, as the content of an update, or None. The change to a file is its content already."""
    if item.get("type") == "commandExecution":
        code, text = item.get("exitCode"), str(item.get("aggregatedOutput") or "")
        return [words(text + ("\n(ended with " + str(code) + ")" if code else ""))]
    if item.get("type") == "mcpToolCall" and (item.get("result") or item.get("error")):
        return [words(json.dumps(item.get("error") or item.get("result"), indent=1, ensure_ascii=False))]
    return None


def first_text(item):
    """The first text of a prompt, which is what the person or the board wrote. What the board handed over beside it is not shown again."""
    return next((str(part.get("text") or "") for part in item.get("content") or [] if isinstance(part, dict) and part.get("type") == "text"), "")


def version_in(user_agent):
    found = re.search(r"/(\d+(?:\.\d+)+)", str(user_agent or ""))
    return found.group(1) if found else None


def error_of(failed):
    """The error of a turn that failed, as the driver knows them: signed out, or in words."""
    failed = failed if isinstance(failed, dict) else {}
    kind, text = failed.get("codexErrorInfo"), str(failed.get("message") or "no reason given")
    status = next((value.get("httpStatusCode") for value in kind.values() if isinstance(value, dict)), None) if isinstance(kind, dict) else None
    if kind == "unauthorized" or status == 401:
        return AgentError({"code": SIGNED_OUT, "message": text})
    return AgentError({"message": ("Its usage limit is reached. " if kind in LIMITS else "") + text})


def input_of(block):
    """A block of the prompt as an input of a turn."""
    if block.get("type") == "image":
        return {"type": "image", "url": "data:" + block["mimeType"] + ";base64," + block["data"]}
    return {"type": "text", "text": block["resource"]["text"] if block.get("type") == "resource" else block["text"]}


class AppServerClient(AcpClient):
    END_SECONDS = 10

    def __init__(self, command, folder, environment):
        self.thread = None        # the conversation's id
        self.folder = str(folder)
        self.settings = {}        # under which each turn runs, as the server confirmed them (check_settings)
        self.turn_id = None       # of the turn that runs
        self.cancelled = False    # the caller ended the prompt before the server named its turn
        self.items = {}           # id -> the item as last told, of the tools of this turn
        self.outputs = {}         # id -> [the output so far, when it was last passed on]
        self.answers = {}         # request id -> what makes the server's answer of the driver's
        self.spoken = {"words": None, "thought": None}   # the item that spoke last, since the last tool
        self.told = set()         # the messages of which a piece was passed on
        self.before = None        # the conversation's tokens before this turn
        self.tokens = 0
        super().__init__(command, folder, environment)

    def send(self, message):
        self.outgoing.put((json.dumps(message) + "\n").encode("utf-8"))  # this protocol has no "jsonrpc" field

    # What the caller asks for.

    def begin(self, method, params):
        steps = {"initialize": self.greet, "session/new": self.open_new, "session/load": self.open_again}
        if method == "session/prompt":
            return self.prompt(params)
        if method not in steps:
            return super().begin(method, params)
        call = Call()
        threading.Thread(target=self.take_steps, args=(call, steps[method], params), daemon=True).start()
        return call

    def ask(self, method, params, seconds=STEP_SECONDS):
        call = AcpClient.begin(self, method, params)
        if not call.wait(seconds):
            raise AgentGone("no answer to " + method + " in " + str(seconds) + " seconds")
        return call.value()

    def take_steps(self, call, step, params):
        """Runs what is one call to the caller and several to the server."""
        try:
            call.finish(result=step(params))
        except (AgentError, AgentGone) as error:
            call.finish(error=error)
        except Exception as error:  # an answer in a form not known here
            call.finish(error=AgentGone("an answer the board does not understand (" + type(error).__name__ + ")"))

    def greet(self, params):
        given = self.ask("initialize", {"clientInfo": {"name": "river_board", "title": "River Board", "version": "1"}})
        AcpClient.notify(self, "initialized", {})
        return {"agentInfo": {"version": version_in(given.get("userAgent"))}}

    def check_signed_in(self):
        """Before a turn: signed out, the server would try the service ten times first."""
        account = self.ask("account/read", {"refreshToken": False})
        if account.get("requiresOpenaiAuth") and not account.get("account"):
            raise AgentError({"code": SIGNED_OUT, "message": "signed out"})

    def place_of(self, params):
        """Where and how a conversation works. All of it is named, since a conversation keeps what was chosen for it in a terminal."""
        self.folder = str(params["cwd"])
        return dict(REVIEWER, cwd=self.folder, sandbox=params["sandbox"], approvalPolicy=params["approvalPolicy"], config=CLOSED)

    def check_settings(self, opened, params):
        """The server's answer says how the conversation works now. When that is not what was asked for, such as by a rule of the person's
        company, no turn starts. What it says of the sandbox goes with each turn."""
        sandbox = opened.get("sandbox") if isinstance(opened.get("sandbox"), dict) else {}
        wrong = [name for name, asked in (("approvalPolicy", params["approvalPolicy"]), ("approvalsReviewer", REVIEWER["approvalsReviewer"])) if opened.get(name) != asked]
        roots = {os.path.realpath(str(root)) for root in list(params["sandboxRoots"]) + [self.folder]}
        if (sandbox.get("type") != {"read-only": "readOnly", "workspace-write": "workspaceWrite"}[params["sandbox"]] or sandbox.get("networkAccess") is not False
                or any(os.path.realpath(str(root)) not in roots for root in sandbox.get("writableRoots") or [])):
            wrong.append("sandbox")
        if wrong:
            raise AgentError({"message": "Codex did not take the settings under which it asks you (" + ", ".join(wrong) + "), so the board started nothing."})
        self.settings = dict(REVIEWER, approvalPolicy=params["approvalPolicy"], sandboxPolicy=sandbox)

    def open_new(self, params):
        self.check_signed_in()
        opened = self.ask("thread/start", self.place_of(params))
        self.check_settings(opened, params)
        self.thread = opened["thread"]["id"]
        return {"sessionId": self.thread}

    def open_again(self, params):
        """Opens the conversation, and passes on what was said in it before the call is over."""
        self.check_signed_in()
        self.thread = params["sessionId"]
        try:
            opened = self.ask("thread/resume", dict(self.place_of(params), threadId=self.thread, excludeTurns=True))
        except AgentError as error:
            if "no rollout found" in error.text:
                raise AgentError({"code": NO_SESSION, "message": error.text})
            raise
        self.check_settings(opened, params)
        for update in self.history():
            self.update(**update)
        return {}

    def history(self):
        """The conversation so far as updates, or none when it cannot be read whole: the window finds what is new by counting it."""
        updates, cursor, deadline = [], None, time.monotonic() + HISTORY_SECONDS
        while time.monotonic() < deadline:
            try:
                page = self.ask("thread/items/list", dict({"threadId": self.thread, "limit": 100}, **({"cursor": cursor} if cursor else {})), HISTORY_SECONDS)
            except (AgentError, AgentGone):
                return []
            for entry in page.get("data") or []:
                updates += self.past(entry.get("item") or {})
            cursor = page.get("nextCursor")
            if not cursor:
                return updates
        return []

    def past(self, item):
        if item.get("type") == "userMessage":
            return [{"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": first_text(item)}}]
        if item.get("type") == "agentMessage":
            return [{"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": str(item.get("text") or "")}}]
        tool = tool_of(item, self.folder)
        if tool is None:
            return []
        given = output_of(item)
        return [dict(tool, sessionUpdate="tool_call", toolCallId=str(item.get("id")), status=STATES.get(item.get("status"), "completed"), **({"content": given} if given else {}))]

    def prompt(self, params):
        call = Call()
        with self.lock:
            if self.gone:
                call.finish(error=AgentGone("the program ended"))
                return call
            self.calls[PROMPT] = call   # among the open calls, so that the program's end ends it
        self.turn_id, self.cancelled, self.before, self.tokens = None, False, None, 0
        self.items, self.outputs, self.told, self.spoken = {}, {}, set(), {"words": None, "thought": None}
        started = AcpClient.begin(self, "turn/start", dict(self.settings, threadId=params["sessionId"], input=[input_of(block) for block in params["prompt"]]))
        threading.Thread(target=self.watch_start, args=(started,), daemon=True).start()
        return call

    def watch_start(self, started):
        started.wait(None)
        if started.error:
            self.finish_prompt(error=started.error)
        else:
            self.runs((started.result or {}).get("turn"))

    def runs(self, turn):
        """The server names the turn: in its answer or in a message before that."""
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        with self.lock:
            first, self.turn_id = turn_id and not self.turn_id, self.turn_id or turn_id
        if first and self.cancelled:
            self.interrupt()

    def finish_prompt(self, result=None, error=None):
        with self.lock:
            call = self.calls.pop(PROMPT, None)
        if call:
            call.finish(result=result, error=error)

    def notify(self, method, params):
        if method != "session/cancel":
            super().notify(method, params)
        elif self.turn_id:
            self.interrupt()
        else:
            self.cancelled = True

    def close(self):
        """Ends the turn that runs, and closes the input behind that."""
        with self.lock:
            runs = PROMPT in self.calls and self.turn_id
        if runs:
            self.interrupt()
        super().close()

    def interrupt(self):
        AcpClient.begin(self, "turn/interrupt", {"threadId": self.thread, "turnId": self.turn_id})

    # What the server sends by itself. All of it on the reading thread, so it stays in order.

    def update(self, **update):
        self.received.put({"method": "session/update", "params": {"sessionId": self.thread, "update": update}})

    def receive(self, message):
        try:
            if "id" in message:
                self.received.put(self.request(message))
            else:
                self.hear(message["method"], message.get("params") or {})
        except Exception:
            self.received.put(message)  # in a form not known here: a request is refused by the driver, the rest says that it works

    def hear(self, method, params):
        if self.thread and params.get("threadId") not in (None, self.thread):
            self.hear_helper(method, params)
            return
        if method == "turn/started":
            self.runs(params.get("turn"))
        elif method == "turn/completed":
            self.completed(params.get("turn") or {})
        elif method == "item/started":
            self.item_started(params["item"])
        elif method == "item/completed":
            self.item_completed(params["item"])
        elif method == "item/agentMessage/delta":
            self.say("words", params["itemId"], params["delta"])
        elif method == "item/reasoning/summaryTextDelta":
            self.say("thought", params["itemId"] + str(params.get("summaryIndex")), params["delta"])
        elif method == "item/commandExecution/outputDelta":
            self.output(params["itemId"], params["delta"])
        elif method == "turn/plan/updated":
            states = {"inProgress": "in_progress", "completed": "completed"}
            self.update(sessionUpdate="plan", entries=[{"content": step.get("step"), "status": states.get(step.get("status"), "pending")} for step in params["plan"]])
        elif method == "thread/tokenUsage/updated":
            self.count(params["tokenUsage"])
        else:
            self.received.put({"method": method})  # it says nothing for the board, but that the server works

    def hear_helper(self, method, params):
        """A helper of the agent has a conversation of its own. What it says is not for the person, what it does is."""
        item = params.get("item") if method in ("item/started", "item/completed") else None
        if not isinstance(item, dict) or tool_of(item, self.folder) is None:
            self.received.put({"method": method})
        elif method == "item/started":
            self.item_started(item)
        else:
            self.item_completed(item)

    def say(self, kind, item_id, text):
        """A piece of the agent's words or thoughts. Two messages after each other are two paragraphs."""
        if self.spoken[kind] not in (None, item_id):
            text = "\n\n" + text
        self.spoken[kind] = item_id
        self.told.add(item_id)
        self.update(sessionUpdate="agent_message_chunk" if kind == "words" else "agent_thought_chunk", content={"type": "text", "text": text})

    def item_started(self, item):
        tool = tool_of(item, self.folder)
        if tool is None:
            return
        self.spoken = {"words": None, "thought": None}
        self.items[item["id"]] = item
        self.update(sessionUpdate="tool_call", toolCallId=item["id"], status="in_progress", **tool)

    def item_completed(self, item):
        if item.get("type") == "agentMessage":
            self.message_over(item)
            return
        tool = tool_of(item, self.folder)
        if tool is None:
            return
        if item["id"] not in self.items:
            self.item_started(item)
        self.items[item["id"]] = item
        self.outputs.pop(item["id"], None)
        change = {"status": STATES.get(item.get("status"), "completed")}
        if item.get("status") == "declined":
            change["ran"] = False
        given = output_of(item)
        self.update(sessionUpdate="tool_call_update", toolCallId=item["id"], **dict(tool, **change, **({"content": given} if given else {})))

    def message_over(self, item):
        """A message is whole. One that asks the person something ends no turn and waits for nothing: their answer is the next prompt."""
        questions = [question for question in item.get("questions") or [] if isinstance(question, dict) and question.get("title")]
        if questions:
            self.update(sessionUpdate="questions", questions=[{"title": str(question["title"]), "options": [str(option) for option in question.get("options") or []]} for question in questions])
        elif item["id"] not in self.told and item.get("text"):
            self.say("words", item["id"], str(item["text"]))

    def output(self, item_id, piece):
        """The output of a command that runs, whole each time as the other protocol has it, so not at every piece."""
        kept = self.outputs.setdefault(item_id, ["", 0])
        kept[0] = (kept[0] + piece)[:OUTPUT_KEPT]
        if time.monotonic() - kept[1] >= OUTPUT_EVERY:
            kept[1] = time.monotonic()
            self.update(sessionUpdate="tool_call_update", toolCallId=item_id, content=[words(kept[0])])

    def count(self, usage):
        """The tokens of this turn as Codex itself counts them for the person: without what came from its cache."""
        counted = {name: usage[name]["inputTokens"] - usage[name]["cachedInputTokens"] + usage[name]["outputTokens"] for name in ("total", "last")}
        if self.before is None:
            self.before = counted["total"] - counted["last"]
        self.tokens = counted["total"] - self.before

    def completed(self, turn):
        if turn.get("status") == "failed":
            self.finish_prompt(error=error_of(turn.get("error")))
            return
        reason = {"completed": "end_turn", "interrupted": "cancelled"}.get(turn.get("status"), str(turn.get("status")))
        self.finish_prompt(result={"stopReason": reason, "usage": {"totalTokens": self.tokens}})

    # Its requests. Each becomes one of the other protocol, and `answers` keeps the way back.

    def request(self, message):
        kinds = {"item/commandExecution/requestApproval": self.command_request, "item/fileChange/requestApproval": self.change_request,
                 "item/permissions/requestApproval": self.access_request, "item/tool/requestUserInput": self.question_request,
                 "mcpServer/elicitation/request": self.server_request}
        make = kinds.get(message["method"])
        if make is None:
            return message
        method, params, answer = make(message["params"])
        self.answers[message["id"]] = answer
        return {"id": message["id"], "method": method, "params": params}

    def permission(self, given, call, answer, reason=None, options=OPTIONS):
        """A permission request about `call`. While it waits the tool does not run, which an update says first."""
        if call["toolCallId"] in self.items:
            self.update(sessionUpdate="tool_call_update", toolCallId=call["toolCallId"], status="pending")
        params = {"sessionId": given.get("threadId"), "toolCall": call, "options": options}
        return "session/request_permission", dict(params, reason=str(reason)) if reason else params, lambda result: answer(decision_of(result))

    def command_request(self, given):
        """A command that Codex would run outside its sandbox, or the network for one."""
        more = {key: value for key, value in given.items() if key not in COMMAND_KEYS and value is not None}
        command, place = plain_command(str(given.get("command") or "")), given.get("networkApprovalContext")
        call = {"toolCallId": str(given["itemId"]), "status": "pending", "title": command, "kind": "execute", "rawInput": {"command": command}}
        if given.get("cwd") and not same_place(given["cwd"], self.folder):
            call["rawInput"]["cwd"] = given["cwd"]
        if place:
            call.update(kind="fetch", title="reach " + str(place.get("host")) + " (" + str(place.get("protocol")) + ")", rawInput=dict(place, **({"for the command": command} if command else {})))
            call["toolCallId"] += "/network"  # the command runs already and waits for this, so it stays a tool that started
        elif given.get("kind") not in (None, "command"):
            call["toolCallId"] += "/" + str(given["kind"])
            call.update(kind="other", title="write to a command that runs" if given["kind"] == "writeStdin" else str(given["kind"]))
        if more or not (command or place):
            call.update(kind="other", rawInput=dict(call["rawInput"], **more))
        allowed = given.get("availableDecisions")
        options = [option for option in OPTIONS if option["optionId"] == "decline" or not isinstance(allowed, list) or "accept" in allowed]
        return self.permission(given, call, lambda decision: {"decision": decision}, given.get("reason"), options)

    def change_request(self, given):
        item = self.items.get(given["itemId"]) or {}
        call = dict(change_of(item, self.folder), toolCallId=str(given["itemId"]), status="pending")
        more = {key: value for key, value in given.items() if value is not None and (key not in CHANGE_KEYS or key == "grantRoot")}
        if more or not changes_of(item):
            call.update(kind="other", rawInput=more, title="change files" + (" anywhere under " + str(more["grantRoot"]) if more.get("grantRoot") else ""))
        return self.permission(given, call, lambda decision: {"decision": decision}, given.get("reason"))

    def access_request(self, given):
        """More access for the rest of the turn. Never for the session: a later turn asks again."""
        wanted = given["permissions"]
        call = {"toolCallId": str(given["itemId"]) + "/access", "status": "pending", "title": "more access for the rest of this turn", "kind": "other", "rawInput": wanted}
        return self.permission(given, call, lambda decision: {"permissions": wanted if decision == "accept" else {}, "scope": "turn"}, given.get("reason"))

    def server_request(self, given):
        """A question of an MCP server. One with no field to fill in is Codex's own, whether a tool of the server may run."""
        schema = given.get("requestedSchema") if isinstance(given.get("requestedSchema"), dict) else {}
        if given.get("mode") != "form" or schema.get("properties"):
            return "elicitation/create", {key: value for key, value in given.items() if key != "_meta"}, lambda result: dict({"content": None}, **result)
        running = [key for key, item in self.items.items() if item.get("type") == "mcpToolCall" and item.get("status") == "inProgress" and item.get("server") == given.get("serverName")]
        call = {"toolCallId": running[0] if len(running) == 1 else "server/" + str(given.get("serverName")), "status": "pending", "title": str(given.get("message") or "use a tool"), "kind": "other",
                "rawInput": dict({"server": given.get("serverName")}, **({"arguments": self.items[running[0]].get("arguments")} if len(running) == 1 else {}))}
        actions = {"accept": {"action": "accept", "content": {}}, "decline": {"action": "decline", "content": None}, "cancel": {"action": "cancel", "content": None}}
        return self.permission(given, call, actions.get)

    def question_request(self, given):
        """Its questions as one form: each a field, with the question as its title, and a second one for words where it takes them."""
        fields = {}
        for question in given["questions"]:
            options = [option for option in question.get("options") or [] if isinstance(option, dict)]
            about = "".join("\n- " + str(option.get("label")) + ": " + str(option["description"]) for option in options if option.get("description"))
            field = {"type": "string", "title": str(question.get("question")) + about}
            if options:
                field["oneOf"] = [{"const": option.get("label"), "title": option.get("label")} for option in options]
            if options and question.get("isOther"):
                fields[question["id"] + "_other"] = {"type": "string", "title": "Other"}
            fields[question["id"]] = {"type": "secret"} if question.get("isSecret") else field  # a kind no board shows, so it is declined
        order = [key for question in given["questions"] for key in (question["id"], question["id"] + "_other") if key in fields]

        def answer(result):
            content = result.get("content") or {}
            return {"answers": {question["id"]: {"answers": [str(content[key]) for key in (question["id"], question["id"] + "_other") if key in content]} for question in given["questions"]} if content else {}}
        params = {"mode": "form", "message": "Codex has a question.", "requestedSchema": {"type": "object", "properties": {key: fields[key] for key in order}}}
        return "elicitation/create", params, answer

    def answer(self, request, result):
        make, outcome = self.answers.pop(request["id"], None), decision_of(result)
        tool = ((request.get("params") or {}).get("toolCall") or {}).get("toolCallId")
        if outcome == "accept" and tool in self.items:
            self.update(sessionUpdate="tool_call_update", toolCallId=tool, status="in_progress")
        elif tool and tool not in self.items:  # no tool of its own, so no word on it comes any more
            self.update(sessionUpdate="tool_call_update", toolCallId=tool, status="completed" if outcome == "accept" else "failed")
        self.send({"id": request["id"], "result": make(result) if make else result})


def decision_of(result):
    """The option chosen, or "cancel"."""
    outcome = result.get("outcome") if isinstance(result.get("outcome"), dict) else {}
    return outcome.get("optionId") if outcome.get("optionId") in ("accept", "decline") else "cancel"


def ask_once(command, folder, method, params, environment=None):
    """The answer to one question, from a server started for it that opens no conversation."""
    client = AppServerClient(command, folder, environment)
    try:
        client.call("initialize", {}, ONCE_SECONDS)
        return client.call(method, params, ONCE_SECONDS)
    finally:
        client.stop()
