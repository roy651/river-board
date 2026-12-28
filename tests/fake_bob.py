"""A stand-in for IBM Bob's `bob acp` (2.2.0), for test_driver_0420.py: the same messages, errors and hook calls, as
recorded from the real one, and no model. Its folder is $FAKE_BOB:

  plan.json      {"version": "2.2.0", "hooks": true, "turns": [[step, ...], ...]}: what each prompt it accepts does
                 "byPrompt": {the start of a prompt: [step, ...]} goes before them
                 "replay": [update, ...] is what it sends of the earlier conversation when it opens one
                 "anyMode": true is a Bob that opens every conversation in its own mode
  no_answer      while it is there, the command that asks whether someone is signed in (Antigravity's and Codex's) could not check it, as without a network
  status_out     while it is there, that command says that nobody is, though a turn runs, as with a key or a provider of the person's own
  busy, signed_out   while such a file is there, a prompt, or a new conversation, is refused
  log.jsonl      what it got: starts, conversations, prompts with their context, answers to its requests
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ["FAKE_BOB"])
SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
COST = 0.05


def plan():
    return dict({"version": "2.2.0", "hooks": True, "turns": []}, **json.loads((HOME / "plan.json").read_text()))


def log(what, **more):
    with open(HOME / "log.jsonl", "a") as file:
        file.write(json.dumps(dict(more, what=what, pid=os.getpid())) + "\n")


def kept(name, change=None):
    """A value of kept.json, changed by `change`."""
    path = HOME / "kept.json"
    values = json.loads(path.read_text()) if path.exists() else {}
    if change:
        values[name] = change(values.get(name))
        path.write_text(json.dumps(values))
    return values.get(name)


def sign_in(asks):
    """The two sign-in commands of Antigravity and Codex: whether someone is signed in, which with the file no_answer there it could
    not check, and with `asks` false the one that signs the person in."""
    if asks:
        log("status")
        if (HOME / "no_answer").exists():
            sys.exit('Error: could not verify saved credentials: Post "https://login.example.com/token": connection refused')
        if (HOME / "signed_out").exists() or (HOME / "status_out").exists():
            sys.exit("Error: not signed in; run 'agy login' to sign in" if "--status" in sys.argv else "Not logged in")
        sys.exit(0)
    log("login", folder=os.getcwd(), given=sys.argv[1:], codex_home=os.environ.get("CODEX_HOME"))
    (HOME / "signed_out").unlink()
    sys.exit(0)


def send(**message):
    sys.stdout.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
    sys.stdout.flush()


def receive():
    line = sys.stdin.readline()
    if not line:
        log("end")
        sys.exit(0)
    return json.loads(line)


def update(sid, **fields):
    send(method="session/update", params={"sessionId": sid, "update": fields})


def hook(event, name, sid, **payload):
    if not plan()["hooks"]:
        return ""
    given = json.dumps(dict(payload, session_id=sid, cwd=os.getcwd(), hook_event_name=name))
    return subprocess.run([sys.executable, str(SKILL / "board_hooks.py"), event, "--agent", "bob"], input=given, capture_output=True, text=True).stdout


def ask(number, method, params):
    send(id=number, method=method, params=params)
    while True:
        answer = receive()
        if answer.get("id") == number and "method" not in answer:
            log("answer", result=answer.get("result"), error=answer.get("error"))
            return answer


def permission(sid, step):
    options = [("allow", "Allow once", "allow_once"), ("allow_always", "Always allow", "allow_always"), ("reject", "Reject", "reject_once")]
    call = dict({"toolCallId": "t1", "title": step["permit"], "kind": "execute", "rawInput": {"command": step["permit"]}, "status": "pending"}, **step.get("call", {}))
    update(sid, sessionUpdate="tool_call", **call)
    given = {"toolCallId": "t1"} if step.get("short") else call  # the protocol lets a request name a call told of before
    answer = ask(1, "session/request_permission", {"sessionId": sid, "toolCall": given, "options": [
        {"optionId": key, "name": name, "kind": kind} for key, name, kind in step.get("options", options)]})
    if str(answer["result"]["outcome"].get("optionId", "")).startswith("allow"):
        log("ran", command=step["permit"])
        update(sid, sessionUpdate="tool_call_update", toolCallId="t1", status="completed")


def turn(sid, prompt):
    """Runs one prompt. Gives the answer to it."""
    count = kept("turns", lambda n: (n or 0) + 1)
    context = hook("prompt", "UserPromptSubmit", sid, prompt=prompt[0]["text"])
    log("prompt", sid=sid, prompt=[dict(block, data=len(block["data"])) if "data" in block else block for block in prompt], context=context)
    turns, said, stop = plan()["turns"], "", "end_turn"
    by_prompt = next((steps for start, steps in plan().get("byPrompt", {}).items() if prompt[0]["text"].startswith(start)), None)
    for step in by_prompt or (turns[count - 1] if count <= len(turns) else [{"say": "Done."}]):
        if "say" in step:
            said = step["say"]
            for part in (said[:4], said[4:]):
                update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": part})
        if "sleep" in step:
            time.sleep(step["sleep"])
        if "write" in step:  # a Bob that acts, whatever its mode allows
            Path(step["write"]).write_text("written")
        if "send" in step:  # any other update
            update(sid, **step["send"])
        if "tool" in step:
            update(sid, sessionUpdate="tool_call", toolCallId="t0", title=step["tool"], rawInput={"command": step["tool"]}, status="in_progress")
        if "permit" in step:
            permission(sid, step)
        if "form" in step:
            ask(2, "elicitation/create", dict(step["form"], sessionId=sid))
        if "board" in step:  # what Bob's shell runs
            done = subprocess.run([sys.executable, str(SKILL / "board.py"), *step["board"]], capture_output=True, text=True)
            log("board", code=done.returncode, error=done.stderr)
        if "shell" in step:  # a command in Bob's shell, whose output is what Bob says
            said = subprocess.run(["/bin/sh", "-c", step["shell"]], capture_output=True, text=True).stdout.strip()
            update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": said})
        if "until" in step:
            while not (HOME / step["until"]).exists():
                time.sleep(0.05)
        if "die" in step:
            log("die")
            os._exit(3)
        if "error" in step:
            return {"error": step["error"]}
        stop = step.get("stop", stop)
    total = kept("costs", lambda costs: dict(costs or {}, **{sid: (costs or {}).get(sid, 0) + COST}))[sid]
    update(sid, sessionUpdate="usage_update", used=100, size=1000, cost={"amount": total, "currency": "XXX"})
    hook("stop", "Stop", sid, last_assistant_message=said)
    return {"result": {"stopReason": stop}}


def answer(method, params):
    if method == "initialize":
        log("start", mine=params, agent=os.environ.get("RIVER_BOARD_AGENT"), session=os.environ.get("RIVER_BOARD_SESSION"), folder=os.getcwd())
        return {"result": {"protocolVersion": 1, "agentInfo": {"name": "bob-shell", "version": plan()["version"]}}}
    if method in ("session/new", "session/load") and (HOME / "signed_out").exists():
        return {"error": {"code": -32000, "message": "Authentication required"}}
    if method == "session/new":
        sid = "conversation-" + str(kept("opened", lambda n: (n or 0) + 1))
        kept("sessions", lambda sids: (sids or []) + [sid])
        mode, modes = params.get("_meta", {}).get("bob/mode", "agent"), {"agent": ["read", "edit", "execute"]}
        written = Path(".bob/custom_modes.yaml")
        modes.update({made["slug"]: made["groups"] for made in json.loads(written.read_text())["customModes"]} if written.exists() else {})
        if mode not in modes and not plan().get("anyMode"):
            return {"error": {"code": -32602, "message": "Invalid params: Unknown mode: " + mode}}
        log("new", sid=sid, context=hook("start", "SessionStart", sid, source="startup"), mode=mode, groups=modes.get(mode), servers=params["mcpServers"],
            role=json.loads(written.read_text())["customModes"][0]["roleDefinition"] if written.exists() else "", environment=sorted(os.environ))
        return {"result": {"sessionId": sid, "modes": {"currentModeId": "agent" if plan().get("anyMode") else mode}}}
    if method == "session/delete":
        log("deleted", sid=params["sessionId"])
        return {"result": {}}
    sid = params["sessionId"]
    if method == "session/load":
        log("load", sid=sid)
        if sid not in (kept("sessions") or []):
            return {"error": {"code": -32002, "message": "Resource not found"}}
        for said in plan().get("replay", [{"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "An old answer."}}]):
            update(sid, **said)
        update(sid, sessionUpdate="usage_update", used=100, size=1000, cost={"amount": (kept("costs") or {}).get(sid, 0), "currency": "XXX"})
        hook("start", "SessionStart", sid, source="resume")
        return {"result": {}}
    if (HOME / "busy").exists():
        log("busy")
        return {"error": {"code": -32603, "message": "Internal error", "data": {"details": "Task " + sid + " is currently running"}}}
    return turn(sid, params["prompt"])


def main():
    if sys.argv[1:] == ["--version"]:
        print(plan()["version"])
        return
    if sys.argv[1:2] != ["acp"]:
        sys.exit("not a command of the fake: " + " ".join(sys.argv[1:]))
    log("arguments", given=sys.argv[1:])
    while True:
        message = receive()
        if "id" in message:
            send(id=message["id"], **answer(message["method"], message["params"]))


if __name__ == "__main__":
    main()
