"""A look at the board that look.sh installed: its server, a card, a turn of the stand-in, and the hooks as Bob starts them."""
import http.client
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

work = Path(os.environ["RUNNER_TEMP"]) / "look"
project = work / "web shop"
copy = Path.home() / ".river-board" / "app" / "plugins" / "river-board" / "skills" / "board"
os.environ.update(FAKE_BOB=str(work / "bob"), PATH=str(work / "bin") + os.pathsep + os.environ["PATH"], RIVER_BOARD_NO_BROWSER="1")


def step(name):
    def run(function):
        print("\n=== " + name, flush=True)
        try:
            function()
        except Exception:
            traceback.print_exc(file=sys.stdout)
        sys.stdout.flush()
    return run


def show(command, **more):
    done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=60, **more)
    print("$", command, "\nexit", done.returncode, "\n" + done.stdout[-3000:], "\nERR", done.stderr[-2500:], flush=True)
    return done


def board(*words, **more):
    return show([sys.executable, str(copy / "board.py"), "--project", str(project), *words], **more)


def call(method, path, body=None):
    info = json.loads((project / ".claude/board/server.json").read_text())
    connection = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=10)
    connection.request(method, path, body=body and json.dumps(body), headers={"Content-Type": "application/json", "X-Board-Token": info["token"]})
    answer = connection.getresponse()
    return answer.status, answer.read()


@step("which bob")
def _():
    import shutil
    print(shutil.which("bob"), shutil.which("python3"))
    show([shutil.which("bob"), "--version"])


@step("start")
def _():
    board("start")
    board("status")


@step("doctor")
def _():
    board("doctor", "--agent", "bob")


@step("the page")
def _():
    status, page = call("GET", "/")
    print(status, len(page), page[:80])
    print(call("GET", "/api/ping"))


@step("a note starts a turn")
def _():
    (work / "bob/plan.json").write_text(json.dumps({"version": "2.2.0", "hooks": False, "turns": [[{"say": "Three files."}]]}))
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(call("POST", "/api/write", {"writes": [
        {"op": "set", "collection": "streams", "doc_id": "card", "data": {"title": "A card", "no": 1, "state": "idle", "owner": "bob"}},
        {"op": "add", "collection": "items", "data": {"stream": "card", "kind": "question", "askedBy": "you", "title": "How many?", "reply": "How many?", "status": "answered", "repliedAt": now}}]}))
    for _ in range(40):
        time.sleep(0.5)
        talk = json.loads(call("GET", "/api/docs/talk")[1])["docs"]
        if any("Three files" in str(line) for line in talk):
            break
    print(json.dumps(talk, indent=1)[:2500])
    print((work / "bob/log.jsonl").read_text()[-3000:] if (work / "bob/log.jsonl").exists() else "no log")
    print(json.dumps(json.loads(call("GET", "/api/docs/items")[1]), indent=1)[:2500])


@step("the hooks, as Bob starts them: node's exec")
def _():
    script = work / "exec.mjs"
    script.write_text("""import {exec} from "node:child_process"; import fs from "node:fs";
const hooks = JSON.parse(fs.readFileSync(process.argv[2], "utf8")).hooks; const cwd = process.argv[3];
const more = {SessionStart: {source: "startup"}, UserPromptSubmit: {prompt: "Go \\u05d0 \\u{1F600}"}, Stop: {last_assistant_message: "Done \\u05d0\\u05dd \\u{1F600} \\u201dq\\u201d"}, PostCompact: {trigger: "auto", compact_summary: "s"}};
for (const name of Object.keys(hooks)) await new Promise(done => { const command = hooks[name][0].hooks[0].command; const begun = Date.now();
  const child = exec(command, {cwd, timeout: 10000, windowsHide: true}, (error, out, err) => { console.log(name, command, "\\n  code", error ? error.code : 0, Date.now() - begun, "ms\\n  out", out, "\\n  err", err); done(); });
  child.stdin.on("error", () => {}); child.stdin.end(JSON.stringify({session_id: "0123456789abcdef0123456789abcdef", cwd, hook_event_name: name, ...more[name]})); });
""", encoding="utf-8")
    show(["node", str(script), str(Path.home() / ".bob/plugins/river-board/hooks/hooks.json"), str(project)])
    for path in (project / ".claude/board").rglob("*"):
        print(path.relative_to(project))
    print(json.loads(call("GET", "/api/docs/turns")[1]))


@step("the command river-board")
def _():
    folder = Path.home() / ".river-board/bin"
    print(list(folder.iterdir()) if folder.is_dir() else "none")
    show(["bash", "-c", "~/.river-board/bin/river-board --no-open"])


@step("the server's log")
def _():
    print((project / ".claude/board/server.log").read_text()[-4000:])
