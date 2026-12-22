"""Tests of the protocol client the board runs an agent with (acp_client.py), against a small fake agent program: a call,
an error, a request of the agent, a line that is no JSON, a crash and a hang. Standard library only.

Run from the plugin folder:
  python3 -m unittest discover -s tests -p test_acp_client.py
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent / "skills" / "board"
sys.path.insert(0, str(SKILL))
import acp_client  # noqa: E402
from acp_client import AcpClient, AgentError, AgentGone  # noqa: E402

# The method of each request says what the fake agent does with it.
AGENT = '''
import json, sys, time
say = lambda text: (sys.stdout.write(text + "\\n"), sys.stdout.flush())
send = lambda **message: say(json.dumps(message))
for line in sys.stdin:
    message = json.loads(line)
    does, number = message.get("method"), message.get("id")
    if does == "echo": send(id=number, result=message["params"])
    if does == "fail": send(id=number, error={"code": -32603, "message": "Internal error", "data": {"details": "Task 7 is busy"}})
    if does == "noise":
        say("Loading..."); say("[1, 2]"); say('{"id": 99, "result": {}}')
        send(id=number, result={"text": "caf\\u00e9"})
    if does == "ask":
        send(method="update", params={"n": 1}); send(id=70, method="may I", params={"n": 2})
        reply = json.loads(sys.stdin.readline())
        send(id=number, result={"reply": reply})
    if does == "die": sys.exit(3)
    if does == "leave":  # it ends, and a process it started keeps its output open
        import subprocess; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"], stdin=subprocess.DEVNULL); sys.exit(0)
    if does == "hang":
        while True: time.sleep(1)
'''


class ClientTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="board-acp-")
        script = Path(folder) / "agent.py"
        script.write_text(AGENT)
        self.client = AcpClient([sys.executable, str(script)], folder, dict(os.environ))
        self.addCleanup(self.end)

    def end(self):
        if self.client.process.poll() is None:
            self.client.process.kill()
        self.client.process.wait()

    def test_calls_give_their_own_result_or_raise_the_agents_error(self):
        first, second = self.client.begin("echo", {"n": 1}), self.client.begin("echo", {"n": 2})
        self.assertTrue(second.wait(5) and first.wait(5))
        self.assertEqual((first.value(), second.value()), ({"n": 1}, {"n": 2}))
        with self.assertRaises(AgentError) as caught:
            self.client.call("fail", {}, 5)
        self.assertEqual((caught.exception.code, caught.exception.text), (-32603, "Task 7 is busy"))

    def test_lines_that_are_no_message_are_skipped(self):
        self.assertEqual(self.client.call("noise", {}, 5), {"text": "café"})
        self.assertEqual(self.client.take(), [])

    def test_a_request_of_the_agent_is_answered_while_the_call_is_open(self):
        call = self.client.begin("ask", {})
        self.assertFalse(call.wait(0.5))
        update, request = self.client.take()
        self.assertEqual((update, request), ({"method": "update", "params": {"n": 1}}, {"id": 70, "method": "may I", "params": {"n": 2}}))
        self.client.answer(request, {"yes": True})
        self.assertTrue(call.wait(5))
        self.assertEqual(call.value(), {"reply": {"jsonrpc": "2.0", "id": 70, "result": {"yes": True}}})
        call = self.client.begin("ask", {})
        self.assertFalse(call.wait(0.5))
        self.client.refuse(self.client.take()[1])
        self.assertTrue(call.wait(5))
        self.assertEqual(call.value()["reply"]["error"]["code"], -32601)

    def test_a_program_that_ends_fails_the_open_calls_and_the_later_ones(self):
        with self.assertRaisesRegex(AgentGone, "the program ended"):  # not the deadline
            self.client.call("die", {}, 5)
        self.assertTrue(self.client.gone)
        with self.assertRaises(AgentGone):
            self.client.call("echo", {}, 5)

    def test_a_program_that_ends_while_its_child_holds_the_output_counts_as_ended(self):
        started = time.monotonic()
        with self.assertRaisesRegex(AgentGone, "the program ended"):
            self.client.call("leave", {}, 7)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_deadline_ends_a_call_of_a_program_that_hangs_and_stop_ends_the_program(self):
        started = time.monotonic()
        with self.assertRaises(AgentGone):
            self.client.call("hang", {}, 0.5)
        # Nor does a message bigger than the pipe block the caller, though the program reads nothing.
        with self.assertRaises(AgentGone):
            self.client.call("echo", {"text": "x" * 1000000}, 0.5)
        with mock.patch.object(acp_client, "STOP_SECONDS", 0.5):
            self.client.stop()
        self.assertLess(time.monotonic() - started, 5)
        self.assertIsNotNone(self.client.process.poll())

    def test_stop_lets_a_program_end_by_itself(self):
        self.client.call("echo", {}, 5)
        self.client.stop()
        self.assertEqual(self.client.process.poll(), 0)

    def test_a_program_that_is_not_there_raises(self):
        with self.assertRaises(OSError):
            AcpClient([str(Path(tempfile.mkdtemp()) / "none")], tempfile.mkdtemp(), dict(os.environ))


if __name__ == "__main__":
    unittest.main()
