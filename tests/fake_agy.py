"""A stand-in for Antigravity's `agy acp` (1.6.2), for the tests in test_antigravity_0490.py: the messages, their order and the hook calls as
recorded from the real one, and no model. It runs the hooks of the project's plugin folder as they stand there. Its folder is
$FAKE_AGY, with plan.json {"version", "turns": [[step, ...], ...]} and log.jsonl, as fake_bob.py has them.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

os.environ["FAKE_BOB"] = os.environ["FAKE_AGY"]
import fake_bob  # noqa: E402
from fake_bob import ask, kept, log, receive, send, update  # noqa: E402

PLUGIN = Path(".agents/plugins/river-board/hooks.json")
CONVERSATIONS = Path.home() / ".gemini" / "antigravity-cli" / "conversations"
opened = []   # the files of the conversations, held open as the real one does


def plan():
    return dict({"version": "1.6.2", "turns": []}, **json.loads((fake_bob.HOME / "plan.json").read_text()))


def hold_open(sid):
    CONVERSATIONS.mkdir(parents=True, exist_ok=True)
    opened.append(open(CONVERSATIONS / (sid + ".db"), "a"))


def hook(name, sid, **payload):
    """Runs the project's hooks for the event, each a program with its arguments. Gives what they printed, as JSON."""
    if not PLUGIN.exists():
        return {}
    given = json.dumps(dict(payload, hook_event_name=name, session_id=sid, cwd=os.getcwd()))
    for handler in json.loads(PLUGIN.read_text())["hooks"].get(name, []):
        said = subprocess.run([handler["command"], *handler["args"]], input=given, capture_output=True, text=True).stdout
        return json.loads(said) if said.strip() else {}
    return {}


def tool(sid, status, first=False, **call):
    update(sid, sessionUpdate="tool_call" if first else "tool_call_update", status=status, **call)


def remember(sid, **said):
    """Keeps what was said, which a later session/load sends again: each prompt and message whole, a command as one that is over."""
    kept("said", lambda before: dict(before or {}, **{sid: (before or {}).get(sid, []) + [said]}))


def permission(sid, step, number):
    """True when the person allowed it. The tool is told of as running before the request comes."""
    arguments = step.get("arguments") or {"CommandLine": step["permit"], "WaitMsBeforeAsync": 5000, "toolSummary": "A summary"}
    call = dict({"toolCallId": "call_" + str(number), "title": step["permit"], "kind": "execute", "rawInput": arguments}, **step.get("call", {}))
    tool(sid, "in_progress", True, **call)
    if "meanwhile" in step:  # another tool that runs, without a question, before this one asks
        other = {"toolCallId": "beside_" + str(number), "title": step["meanwhile"], "kind": "execute", "rawInput": {"CommandLine": step["meanwhile"]}}
        tool(sid, "in_progress", True, **other)
        tool(sid, "completed", **other)
    tool(sid, "pending", **call)
    if "left" in step:  # a tool the prompt never says the end of
        tool(sid, "in_progress", True, toolCallId="left_" + str(number), title=step["left"], kind="execute", rawInput={"CommandLine": step["left"]})
    if "beside" in step:  # a second request, open at the same time
        second = {"toolCallId": "second_" + str(number), "title": step["beside"], "kind": "execute", "rawInput": {"CommandLine": step["beside"]}}
        tool(sid, "in_progress", True, **second)
        tool(sid, "pending", **second)
        send(id="second" + str(number), method="session/request_permission", params={"sessionId": sid, "toolCall": second, "options": [
            {"optionId": "allow", "name": "Allow", "kind": "allow_once"}, {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]})
    if "after" in step:  # the test does something before this request comes
        while not (fake_bob.HOME / step["after"]).exists():
            fake_bob.time.sleep(0.05)
    answer = ask(str(number), "session/request_permission", dict({"sessionId": sid, "toolCall": dict(call, status="pending"), "options": [
        {"optionId": "allow", "name": "Allow", "kind": "allow_once"}, {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]}, **step.get("request", {})))
    allowed = answer["result"]["outcome"].get("optionId") == "allow"
    if allowed and "dies" in step:  # before it says that it runs
        os._exit(3)
    if answer["result"]["outcome"]["outcome"] == "cancelled":
        fake_bob.time.sleep(step.get("slow", 0))  # it takes its time to end
        tool(sid, "failed", **call)
        return None
    tool(sid, "in_progress", **call)
    if allowed:
        log("ran", command=step["permit"])
    tool(sid, "completed" if allowed else "failed", **call)
    remember(sid, sessionUpdate="tool_call", status="completed" if allowed else "failed", **call)
    return allowed


def turn(sid, prompt):
    count = kept("turns", lambda n: (n or 0) + 1)
    context = hook("UserPromptSubmit", sid, prompt=prompt[0]["text"]).get("additional_context", "")
    started = sid in (kept("begun") or [])
    if not started:
        kept("begun", lambda sids: (sids or []) + [sid])
        log("begun", context=hook("SessionStart", sid).get("additional_context", ""))
    log("prompt", sid=sid, prompt=prompt, context=context, mode=kept("mode"))
    remember(sid, sessionUpdate="user_message_chunk", content={"type": "text", "text": prompt[0]["text"]})
    turns, stop = plan()["turns"], "end_turn"
    for number, step in enumerate(turns[count - 1] if count <= len(turns) else [{"say": "Done."}]):
        if "say" in step:
            update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": step["say"]})
            remember(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": step["say"]})
        if "tool" in step:  # one its own settings allow
            tool(sid, "in_progress", True, toolCallId="free_" + str(number), title=step["tool"], kind="execute", rawInput={"CommandLine": step["tool"]})
            tool(sid, "completed", toolCallId="free_" + str(number))
        if "die" in step:
            os._exit(3)
        if "error" in step:
            return {"error": step["error"]}
        if "until" in step:
            fake_bob.time.sleep(0.05)
            while not (fake_bob.HOME / step["until"]).exists():
                fake_bob.time.sleep(0.05)
        if "permit" in step:
            allowed = permission(sid, step, 100 * count + number)
            if not allowed:  # the turn ends there, without a word
                stop = "cancelled" if allowed is None else "end_turn"
                break
        if "form" in step:
            call = {"toolCallId": "form_" + str(number), "title": "Run ask_question", "kind": "other", "rawInput": {"questions": []}}
            tool(sid, "in_progress", True, **call)
            tool(sid, "pending", **call)
            answer = ask("form" + str(number), "elicitation/create", dict(step["form"], sessionId=sid, toolCallId=call["toolCallId"]))
            if (answer.get("result") or {}).get("action") == "cancel":
                stop = "cancelled"
                break
            tool(sid, "completed", **call)
    if stop == "end_turn":
        log("stop hook", said=hook("Stop", sid, continuation_active=False))
    usage = {"inputTokens": 20000, "outputTokens": 500, "totalTokens": 20500}
    update(sid, sessionUpdate="usage_update", used=20500, size=1000000, _meta={"antigravity": {"turnUsage": usage}})
    return {"result": {"stopReason": stop, "usage": usage}}


def answer(method, params):
    if method == "initialize":
        log("start", agent=os.environ.get("RIVER_BOARD_AGENT"), folder=os.getcwd(), variables=sorted(name for name in os.environ if name.startswith("ANTIGRAVITY_")))
        return {"result": {"protocolVersion": 1, "agentInfo": {"name": "Antigravity ACP Server", "version": plan()["version"]}}}
    if method in ("session/new", "session/load") and (fake_bob.HOME / "signed_out").exists():
        return {"error": {"code": -32000, "message": "Authentication required"}}
    if method == "session/new":
        sid = "conversation-" + str(kept("opened", lambda n: (n or 0) + 1))
        kept("sessions", lambda sids: (sids or []) + [sid])
        kept("mode", lambda _: "auto")  # so that a client that does not set the mode is seen
        hold_open(sid)
        return {"result": {"sessionId": sid, "modes": {"currentModeId": "auto"}}}
    sid = params["sessionId"]
    if method == "session/load":
        log("load", sid=sid)
        if sid not in (kept("sessions") or []):
            return {"error": {"code": -32002, "message": "Session not found"}}
        kept("mode", lambda _: "auto")
        hold_open(sid)
        old = [{"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "An old prompt."}}, {"sessionUpdate": "tool_call", "status": "completed", "toolCallId": "old", "title": "old"},
               {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "An old answer."}}]
        for said in (kept("said") or {}).get(sid, old):
            update(sid, **said)
        return {"result": {}}
    if method == "session/set_mode":
        if plan().get("noModes"):
            return {"error": {"code": -32602, "message": "Unknown mode"}}
        kept("mode", lambda _: params["modeId"])
        update(sid, sessionUpdate="current_mode_update", currentModeId=params["modeId"])
        return {"result": {}}
    return turn(sid, params["prompt"])


def main():
    if sys.argv[1:] == ["--version"]:
        print(plan()["version"])
        return
    if sys.argv[1] == "login":
        fake_bob.sign_in(sys.argv[2:] == ["--status"])
    log("arguments", given=sys.argv[1:])
    if sys.argv[1:] != ["acp"]:
        sys.exit("not a command of the fake: " + " ".join(sys.argv[1:]))
    while True:
        message = receive()
        if "id" in message and "method" in message:
            send(id=message["id"], **answer(message["method"], message["params"]))


if __name__ == "__main__":
    main()
