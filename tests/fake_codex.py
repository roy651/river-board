"""A stand-in for Codex's `codex app-server` (0.180.0), for test_codex_run_0510.py and test_codex_page_0510.py: the messages, their
order and their fields as recorded from the real one, and no model. The requests for more access, of an MCP server and for a question
that waits are built from its own schema (`codex app-server generate-json-schema`), since the real one sent none in the tries.
Its folder is $FAKE_CODEX, with plan.json {"version", "turns": [[step, ...], ...]} and log.jsonl, as fake_bob.py has them. Beside those:

  plan.json      "trusted": [folder, ...], "config": what else its settings hold, "hooks": the entries of hooks/list
                 "forces": what holds for a conversation whatever the client asks for, as a company's rule does
  signed_out     while that file is there, no account is signed in
  own_provider   while it is there, it needs no OpenAI account
  busy           while it is there, another program has every conversation open
"""

import json
import os
import subprocess
import sys
from pathlib import Path

os.environ["FAKE_BOB"] = os.environ["FAKE_CODEX"]
import fake_bob  # noqa: E402
from fake_bob import kept, log  # noqa: E402

requests = []   # the ids of the server's own requests so far
interrupted = []   # the id of the client's interrupt, once it came


def plan():
    return dict({"version": "0.180.0", "turns": [], "trusted": []}, **json.loads((fake_bob.HOME / "plan.json").read_text()))


def flag(name):
    return (fake_bob.HOME / name).exists()


def send(**message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def tell(method, **params):
    send(method=method, params=params, emittedAtMs=1798129639147)


class Turn:
    """One turn of a conversation, and what it says of itself."""

    def __init__(self, sid, number):
        self.sid, self.id, self.count = sid, "turn-" + str(number), 0
        self.used = {"totalTokens": 0, "inputTokens": 0, "cachedInputTokens": 0, "outputTokens": 0}

    def tell(self, method, **params):
        tell(method, threadId=self.sid, turnId=self.id, **params)

    def new_id(self, kind):
        self.count += 1
        return kind + "-" + self.id + "-" + str(self.count)

    def item(self, when, item, **more):
        self.tell("item/" + when, item=dict(item, **more), **{when + "AtMs": 1798129639147})

    def remember(self, item):
        kept("items", lambda before: dict(before or {}, **{self.sid: (before or {}).get(self.sid, []) + [{"turnId": self.id, "item": item}]}))

    def over(self, item, **more):
        self.item("completed", item, **more)
        self.remember(dict(item, **more))

    def tokens(self):
        """One answer of the model: 14000 tokens in, 13000 of them from the cache, and 100 out."""
        last = {"totalTokens": 14100, "inputTokens": 14000, "cachedInputTokens": 13000, "outputTokens": 100}
        total = kept("tokens", lambda before: {key: (before or {}).get(key, 0) + value for key, value in last.items()})
        self.tell("thread/tokenUsage/updated", tokenUsage={"total": total, "last": last, "modelContextWindow": 258400})

    def say(self, text, whole=False):
        item = {"type": "agentMessage", "id": self.new_id("msg"), "phase": "commentary", "delivery": None, "questions": None}
        self.item("started", item, text="")
        for piece in [] if whole else [text[:3], text[3:]]:
            self.tell("item/agentMessage/delta", itemId=item["id"], delta=piece)
        self.over(item, text=text)

    def command(self, text, code=0, output="", kind="unifiedExecStartup"):
        item = {"type": "commandExecution", "id": self.new_id("exec"), "command": "/bin/zsh -lc " + json.dumps(text) if "'" in text else "/bin/zsh -lc '" + text + "'",
                "cwd": os.getcwd(), "source": kind, "commandActions": [{"type": "unknown", "command": text}]}
        self.item("started", item, status="inProgress", aggregatedOutput=None, exitCode=None)
        return dict(item, status="completed" if code == 0 else "failed", aggregatedOutput=output, exitCode=code)

    def ask(self, method, **params):
        """A request of the server, and the answer of the client. What else the client sends meanwhile is an interrupt."""
        number = len(requests)
        requests.append(number)
        send(id=number, method=method, params=dict(params, threadId=params.get("threadId", self.sid), turnId=self.id, startedAtMs=1798129639147))
        answer = None
        while answer is None:
            message = fake_bob.receive()
            if message.get("method") == "turn/interrupt":
                interrupted.append(message["id"])
            elif message.get("id") == number and "method" not in message:
                answer = message
        log("answer", method=method, result=answer.get("result"), error=answer.get("error"))
        self.tell("serverRequest/resolved", requestId=number)
        return answer.get("result") or {}

    def permit(self, step):
        """A command that leaves the sandbox. True when it was allowed."""
        text = step["permit"]
        item = self.command(text, kind="agent")
        if "after" in step:
            self.wait_for(step["after"])
        given = dict({"kind": "command", "itemId": item["id"], "environmentId": "local", "reason": "May I run it?", "command": item["command"], "cwd": item["cwd"],
                      "commandActions": item["commandActions"], "proposedExecpolicyAmendment": text.split(), "availableDecisions": ["accept", {"acceptWithExecpolicyAmendment": {}}, "cancel"]}, **step.get("request", {}))
        allowed = self.ask("item/commandExecution/requestApproval", **given).get("decision") == "accept"
        if allowed:
            log("ran", command=text)
        self.over(item, status="completed" if allowed else "declined", aggregatedOutput="ok\n" if allowed else None, exitCode=0 if allowed else None)
        return allowed

    def change(self, step):
        changes = [{"path": step["change"], "kind": {"type": step.get("how", "update")}, "diff": "@@ -1 +1 @@\n-heron\n+ibis\n"}]
        item = {"type": "fileChange", "id": self.new_id("exec"), "changes": changes}
        self.item("started", item, status="inProgress")
        allowed = True
        if step.get("asks"):
            allowed = self.ask("item/fileChange/requestApproval", itemId=item["id"], **step.get("request", {})).get("decision") == "accept"
        self.over(item, status="completed" if allowed else "declined")

    def wait_for(self, name):
        while not flag(name):
            fake_bob.time.sleep(0.05)


def step_of(turn, step):
    if "say" in step:
        turn.say(step["say"], step.get("whole", False))
    if "think" in step:
        turn.tell("item/reasoning/summaryTextDelta", itemId="rs-1", summaryIndex=0, delta=step["think"])
    if "plan" in step:
        turn.tell("turn/plan/updated", plan=[{"step": text, "status": status} for text, status in step["plan"]], explanation=None)
    if "command" in step:  # one the sandbox allows
        item = turn.command(step["command"], step.get("code", 0), step.get("output", ""))
        turn.tell("item/commandExecution/outputDelta", itemId=item["id"], delta=step.get("output", ""))
        if "until" in step:
            turn.wait_for(step["until"])
        turn.over(item)
    if "change" in step:
        turn.change(step)
    if "permit" in step:
        turn.permit(step)
    if "ask" in step:  # its question to the person, which waits for nothing
        item = {"type": "agentMessage", "id": turn.new_id("call"), "phase": "final_answer", "delivery": "async", "text": step["ask"] + "".join("\n- " + option for option in step["options"]),
                "questions": [{"title": step["ask"], "options": step["options"]}]}
        turn.item("started", item)
        turn.over(item)
    if "form" in step:
        turn.ask("item/tool/requestUserInput", itemId=turn.new_id("call"), isBlocking=True, autoResolutionMs=None, questions=step["form"])
    if "access" in step:
        turn.ask("item/permissions/requestApproval", itemId=turn.new_id("call"), cwd=os.getcwd(), reason="It needs more.", permissions=step["access"])
    if "server" in step:
        item = {"type": "mcpToolCall", "id": turn.new_id("exec"), "server": "notes", "tool": "add", "arguments": {"text": "ibis"}}
        turn.item("started", item, status="inProgress")
        answer = {"action": "accept"} if step["server"] is None else turn.ask("mcpServer/elicitation/request", serverName="notes", mode="form", message=step["server"], requestedSchema={"type": "object", "properties": step.get("fields", {})}, _meta=None)
        turn.over(item, status="completed" if answer.get("action") == "accept" else "failed")
    if "unknown" in step:
        turn.ask(step["unknown"], itemId="x", command="rm -r .")
    if "helper" in step:  # an agent of the agent, with a conversation of its own
        tell("item/agentMessage/delta", threadId="another", turnId="t", itemId="h", delta=step["helper"])
        for when, status in (("started", "inProgress"), ("completed", "completed")) if "runs" in step else ():
            tell("item/" + when, threadId="another", turnId="t", item={"type": "commandExecution", "id": "helpers", "command": "/bin/zsh -lc '" + step["runs"] + "'", "cwd": os.getcwd(), "status": status})
        tell("turn/completed", threadId="another", turn={"id": "t", "status": "completed", "items": []})
    if "fail" in step:
        return {"status": "failed", "error": dict({"message": "It failed.", "codexErrorInfo": None}, **step["fail"])}
    if "die" in step:
        os._exit(3)
    if "lingers" in step:
        linger(turn, step["lingers"])
    return None


def linger(turn, seconds):
    """A command that runs for long, in a group of its own as the real one has it, and that the server ends itself once its input closes, in
    its own time."""
    turn.command("sleep 600")
    child = subprocess.Popen(["sleep", "600"], start_new_session=True)
    log("child", number=child.pid)
    for line in sys.stdin:
        if json.loads(line).get("method") == "turn/interrupt":
            log("interrupt")
    fake_bob.time.sleep(seconds)
    child.kill()
    log("end")
    os._exit(0)


def run(sid, turn_input):
    count = kept("turns", lambda n: (n or 0) + 1)
    turn, texts = Turn(sid, count), [part["text"] for part in turn_input if part["type"] == "text"]
    tell("turn/started", threadId=sid, turn={"id": turn.id, "status": "inProgress", "items": [], "error": None})
    said = {"type": "userMessage", "id": turn.new_id("user"), "content": turn_input}
    turn.item("started", said)
    turn.over(said)
    log("prompt", sid=sid, prompt=texts[0], context="\n".join(texts[1:]), images=[part["url"] for part in turn_input if part["type"] == "image"])
    turns, end = plan()["turns"], None
    for step in turns[count - 1] if count <= len(turns) else [{"say": "Done."}]:
        end = step_of(turn, step)
        turn.tokens()
        if interrupted:
            send(id=interrupted.pop(), result={})
            end = {"status": "interrupted", "error": None}
        if end:
            break
    tell("turn/completed", threadId=sid, turn=dict({"id": turn.id, "items": [], "itemsView": "summary"}, **(end or {"status": "completed", "error": None})))


def settings_of(sid, params):
    """What holds for the conversation now, as the real one says it: what it had, changed by what the client names."""
    more = dict(plan().get("config", {}).get("sandbox_workspace_write") or {})
    more.update({key.split(".")[1]: value for key, value in (params.get("config") or {}).items() if key.startswith("sandbox_workspace_write.")})
    kinds = {"read-only": {"type": "readOnly", "networkAccess": False}, "danger-full-access": {"type": "dangerFullAccess"},
             "workspace-write": {"type": "workspaceWrite", "writableRoots": more.get("writable_roots") or [], "networkAccess": more.get("network_access") is True}}
    named = dict({key: params[key] for key in ("approvalPolicy", "approvalsReviewer") if key in params}, **({"sandbox": kinds[params["sandbox"]]} if "sandbox" in params else {}))
    first = {"approvalPolicy": "on-request", "approvalsReviewer": "auto_review", "sandbox": kinds["read-only"]}
    now = kept("settings", lambda before: dict(before or {}, **{sid: dict((before or {}).get(sid) or first, **named)}))[sid]
    return dict(now, **plan().get("forces", {}))


def refused(text, code=-32600):
    return {"error": {"code": code, "message": text}}


def answer(method, params):
    if method == "initialize":
        log("start", folder=os.getcwd(), variables=sorted(name for name in os.environ if name.startswith("CODEX_") and name != "CODEX_HOME"), hooks_off=os.environ.get("RIVER_BOARD_NO_TURNS"),
            agent=os.environ.get("RIVER_BOARD_AGENT"))
        return {"result": {"userAgent": "river_board/" + plan()["version"] + " (Mac OS 26.7.3; arm64) unknown (river_board; 1)", "codexHome": "/x", "platformFamily": "unix", "platformOs": "macos"}}
    if method == "account/read":
        return {"result": {"account": None if flag("signed_out") else {"type": "chatgpt", "email": "mia@example.com", "planType": "pro"}, "requiresOpenaiAuth": not flag("own_provider")}}
    if method == "config/read":
        projects = {folder: {"trust_level": "trusted"} for folder in plan()["trusted"]}
        return {"result": {"config": {"projects": projects or None, "sandbox_mode": None, **plan().get("config", {})}, "origins": {}}}
    if method == "hooks/list":
        return {"result": {"data": [{"cwd": params["cwds"][0], "hooks": plan().get("hooks", []), "warnings": [], "errors": []}]}}
    if method == "account/rateLimits/read":
        return {"result": {"rateLimits": {"limitId": "codex", "primary": {"usedPercent": 25, "windowDurationMins": 300, "resetsAt": 1798140000}, "secondary": None}}}
    if method == "thread/start":
        sid = "thread-" + str(kept("opened", lambda n: (n or 0) + 1))
        log("open", sid=sid, params=params)
        return {"result": dict(settings_of(sid, params), thread={"id": sid})}
    if method == "thread/resume":
        log("load", sid=params["threadId"], params=params)
        if flag("busy"):
            return refused("thread " + params["threadId"] + " already has an active writer")
        if params["threadId"] not in (kept("items") or {}):
            return refused("no rollout found for thread id " + params["threadId"])
        return {"result": dict(settings_of(params["threadId"], params), thread={"id": params["threadId"]})}
    if method == "thread/items/list":  # in pages of two
        items, start = (kept("items") or {}).get(params["threadId"], []), int(params.get("cursor") or 0)
        return {"result": {"data": items[start:start + 2], "nextCursor": str(start + 2) if start + 2 < len(items) else None}}
    return refused("unknown method " + method)


def main():
    if sys.argv[1:] == ["--version"]:
        print("codex-cli " + plan()["version"])
        return
    if sys.argv[1] == "login":
        fake_bob.sign_in(sys.argv[2:] == ["status"])
    log("arguments", given=sys.argv[1:])
    if sys.argv[1:] != ["app-server"]:
        sys.exit("not a command of the fake: " + " ".join(sys.argv[1:]))
    while True:
        message = fake_bob.receive()
        if message.get("method") == "turn/start":
            send(id=message["id"], result={"turn": {"id": "turn-" + str((kept("turns") or 0) + 1), "status": "inProgress", "items": []}})
            log("settings", **{key: message["params"].get(key) for key in ("approvalsReviewer", "approvalPolicy", "sandboxPolicy")})
            run(message["params"]["threadId"], message["params"]["input"])
        elif "id" in message and "method" in message:
            send(id=message["id"], **answer(message["method"], message.get("params") or {}))


if __name__ == "__main__":
    main()
