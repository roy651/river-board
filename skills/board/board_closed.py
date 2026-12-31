"""A closed turn: one question to an agent whose turns the board can run (IBM Bob), in which it can only answer.

Explain (board_explain.py) and the written overview (board_overview_turn.py) send texts that teammates wrote too, so the
agent must not be able to act on them. The turn is a conversation of its own, never the person's, in an empty temporary
folder. The adapter opens it in a mode without tools (closed_mode), with no MCP servers and no subagents, and an agent that
did not open that mode is not asked. The board refuses every request of the agent and ends its process at the first
thing it does besides answering: that is the guard against a tool the mode does not know of, such as one a package of the
agent brings. river-board's hooks do nothing in the turn.

It costs the person coins, so it counts in the turns an hour. Its conversation is deleted afterwards, however the turn
ended: with one left in the agent's list, the person could go on with it in a mode that has tools. The driver keeps the ids not deleted yet, and clean_up tries those again when the server
starts.
"""

import os
import shutil
import sys
import tempfile
import threading
import time

import board_driver
import board_unable
from acp_client import AcpClient, AgentError, AgentGone, STOP_SECONDS
from board_hooks import NO_TURNS_VARIABLE

DELETE_SECONDS = 3
REASON_MAX = 200          # characters of what the agent said shown with a failure

# What the agent may send in a closed turn: its words, and notices about the conversation itself.
WORDS_AND_NOTICES = {"agent_message_chunk", "agent_thought_chunk", "user_message_chunk", "usage_update", "session_info_update",
                     "available_commands_update", "config_option_update"}

clients = set()           # those of the closed turns under way, which the driver ends when the server stops


class Failed(Exception):
    """No answer. The message is for the person."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Stopped(Exception):
    """The person ended the turn."""


class Acted(Failed):
    """The agent did something else than answer, and the board ended it."""


def acts(message, mode):
    """True for anything the agent sends in a closed turn that is not its answer or a notice: a request, a tool call, a plan,
    another mode, or an update this board does not know."""
    if "id" in message:
        return True
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    update = params.get("update") if isinstance(params.get("update"), dict) else {}
    if message["method"] != "session/update":
        return False
    return update.get("sessionUpdate") not in WORDS_AND_NOTICES and update != {"sessionUpdate": "current_mode_update", "currentModeId": mode}


def refuse(client, message):
    """Answers a request of the agent with its option to reject, or with an error, so that nothing it asked for runs."""
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    options = params.get("options") if isinstance(params.get("options"), list) else []
    reject = next((option.get("optionId") for option in options if isinstance(option, dict) and str(option.get("kind")).startswith("reject")), None)
    if reject is None:
        client.refuse(message)
    else:
        client.answer(message, {"outcome": {"outcome": "selected", "optionId": reject}})


def stop_acting(client, sid, message):
    """Ends the agent at once. A request waits for its answer, so that one is refused first; a tool call may run already."""
    if "id" in message:
        refuse(client, message)
        client.notify("session/cancel", {"sessionId": sid})
        client.stop(1)
    else:
        client.stop(0)


def environment_of(adapter):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("RIVER_BOARD_") and key not in adapter.CLOSED_WITHOUT}
    environment[NO_TURNS_VARIABLE] = "1"
    return environment


def start(adapter, folder):
    return AcpClient([adapter.cli_executable()] + adapter.CLOSED_COMMAND, folder, environment_of(adapter))


def greet(client):
    """The agent's version, once it is up."""
    started = client.call("initialize", {"protocolVersion": board_driver.PROTOCOL, "clientInfo": {"name": "river-board", "version": "1"},
                                         "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}, board_driver.START_SECONDS)
    return (started.get("agentInfo") or {}).get("version")


def words_of(name, client, sid, mode, prompt, seconds, stopped):
    """Asks in the closed conversation and gives (text, cost), or Failed, or Stopped."""
    deadline, words, cost = time.monotonic() + seconds, [], None
    call = client.begin("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": prompt}]})
    while True:
        over = call.wait(board_driver.TICK_SECONDS)
        for message in client.take():
            if acts(message, mode):
                stop_acting(client, sid, message)
                raise Acted(502, name + " tried to do something in place of answering, so the board stopped it. Nothing was allowed.")
            update = (message.get("params") or {}).get("update") or {}
            if update.get("sessionUpdate") == "agent_message_chunk" and isinstance(update.get("content"), dict):
                words.append(str(update["content"].get("text") or ""))
            spent = board_driver.cost_in(message)
            cost = cost if spent is None else spent
        if over:
            break
        if stopped():
            raise Stopped()
        if time.monotonic() > deadline:
            raise Failed(504, name + " did not answer within " + str(seconds) + " seconds. Try again.")
    reason = call.value().get("stopReason")
    if reason != "end_turn":
        raise Failed(502, name + " stopped early: " + str(reason)[:REASON_MAX] + ".")
    return "".join(words), cost


def ask(adapter, driver, task, role, prompt, seconds, stopped=lambda: False):
    """The agent's answer to `prompt` as (text, cost or None), or Failed. `role` is its system prompt and `task` names in the
    messages what the turn is for. Stopped once `stopped()` is true. The place it takes in the turns of the hour goes back when it was not asked."""
    name = adapter.SHORT_NAME
    if board_driver.switched_off():
        raise Failed(409, "This board runs no agents: " + board_driver.OFF_VARIABLE + " is off.")
    slot = driver.take_slot()
    if slot is None:
        raise Failed(429, name + " ran " + str(driver.turns_an_hour()) + " turns in the last hour, the most the board starts by itself. Try again later.")
    folder, client, sid, asked, acted, version = tempfile.mkdtemp(prefix="river-board-closed-"), None, None, False, False, None
    try:
        client = start(adapter, folder)
        clients.add(client)
        version = greet(client)
        if (board_driver.version_tuple(version) or (0, 0)) < adapter.DRIVE_MIN_VERSION:
            raise Failed(502, task + " needs " + name + " " + ".".join(map(str, adapter.DRIVE_MIN_VERSION)) + " or later, and this one is "
                         + str(version or "older") + ". Update it with " + adapter.DRIVE_UPDATE + ", then try again.")
        mode = adapter.closed_mode(folder, role)
        opened = client.call("session/new", dict({"cwd": folder, "mcpServers": []}, **adapter.closed_place(mode)), board_driver.START_SECONDS)
        sid = opened.get("sessionId")
        driver.note_closed(adapter, sid)
        if (opened.get("modes") or {}).get("currentModeId") != mode:
            raise Failed(502, name + " did not open a conversation without tools, so the board asked nothing.")
        asked = True
        text, cost = words_of(name, client, sid, mode, adapter.closed_text(prompt), seconds, stopped)
        driver.note_cost(adapter, "", cost)
        return text, cost
    except Acted:
        acted = True
        raise
    except AgentError as error:
        why = board_unable.why(adapter, error)
        if why:
            raise Failed(502, board_unable.in_a_sentence(adapter, why))
        raise Failed(502, name + " could not answer: " + board_unable.words_of(adapter, error.text)[:REASON_MAX].rstrip(".") + ".")
    except (AgentGone, OSError):
        doubt = adapter.version_doubt() if not version and hasattr(adapter, "version_doubt") else ""   # one that started has said its version
        raise Failed(502, (name + " ended before it answered. Try again. " + doubt).rstrip())
    finally:
        if not asked:
            driver.release_slot(slot)
        end(adapter, driver, client, sid, acted)
        shutil.rmtree(folder, ignore_errors=True)


def end(adapter, driver, client, sid, acted):
    """Deletes the conversation and ends the process. An agent still there deletes it itself, which stops a prompt it works
    on too, and then ends by itself once its input closes: it is not killed, since it can be saving a renewed sign-in. One
    that was ended, or does not answer, needs a new process for it, which the person does not wait for."""
    left = sid is not None
    if left and not acted and not client.gone:
        left = not delete(driver, client, sid)
    if client:
        client.stop(0 if acted else STOP_SECONDS)
        clients.discard(client)
    if left:
        threading.Thread(target=delete_in_new_process, args=(adapter, driver, [sid]), daemon=True).start()


def delete(driver, client, sid):
    try:
        client.call("session/delete", {"sessionId": sid}, DELETE_SECONDS)
    except (AgentError, AgentGone):
        return False
    driver.forget_closed(sid)
    return True


def delete_in_new_process(adapter, driver, sids):
    """Deletes these conversations through a short process of the agent, which opens none. What fails stays in the driver's
    list."""
    folder, client = tempfile.mkdtemp(prefix="river-board-closed-"), None
    try:
        client = start(adapter, folder)
        clients.add(client)
        greet(client)
        for sid in sids:
            delete(driver, client, sid)
    except (AgentError, AgentGone, OSError) as error:
        print("A conversation of " + adapter.SHORT_NAME + " is still to delete: " + str(error), file=sys.stderr, flush=True)
    finally:
        if client:
            client.stop()
            clients.discard(client)
        shutil.rmtree(folder, ignore_errors=True)


def clean_up(driver, left):
    """At the server's start: `left`, the conversations an earlier server did not get to delete."""
    for adapter in board_driver.driven_adapters():
        sids = [one["sid"] for one in left if isinstance(one, dict) and one.get("agent") == adapter.NAME and isinstance(one.get("sid"), str)]
        if sids and hasattr(adapter, "closed_mode") and adapter.cli_executable():
            delete_in_new_process(adapter, driver, sids)
