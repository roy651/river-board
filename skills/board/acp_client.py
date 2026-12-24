"""A small client of the Agent Client Protocol (https://agentclientprotocol.com): JSON-RPC messages, one per line, on
the standard input and output of an agent program the client starts. It knows the protocol's transport only: no agent
and no board. board_driver.py uses it.

A call (`begin`, `call`) gives the agent's answer or raises AgentError. What the agent sends by itself, its updates and
its own requests, waits in order until `take` fetches it; a request is then answered with `answer` or `refuse`. A line
that is no JSON object is skipped. When the program ends, or `stop` ends it, every call not answered raises AgentGone.
One thread reads and one writes, so a program that hangs never blocks the caller: each wait has a deadline. A third waits
for the program itself, since a process it started can keep its output open after it ended.
"""

import json
import queue
import subprocess
import threading

import board_platform

STOP_SECONDS = 3   # how long a program may take to end by itself once its input is closed
DRAIN_SECONDS = 1  # how long the output of a program that ended is still read


class AgentError(Exception):
    """The agent answered a call with an error. `text` is its message, or the details it gives beside it."""

    def __init__(self, error):
        error = error if isinstance(error, dict) else {}
        data = error.get("data")
        details = data.get("details") if isinstance(data, dict) else None
        self.code = error.get("code")
        self.text = str(details or error.get("message") or "no reason given")
        super().__init__(self.text)


class AgentGone(Exception):
    """The program ended, or did not answer in time, before it answered the call."""


class Call:
    """One request to the agent. wait() says whether it is over, value() gives its result or raises."""

    def __init__(self):
        self.over = threading.Event()
        self.result = None
        self.error = None

    def finish(self, result=None, error=None):
        self.result, self.error = result, error
        self.over.set()

    def wait(self, seconds):
        return self.over.wait(seconds)

    def value(self):
        if self.error:
            raise self.error
        return self.result if isinstance(self.result, dict) else {}


class AcpClient:
    END_SECONDS = None   # how long this program gets to end by itself, when that is not STOP_SECONDS

    def __init__(self, command, folder, environment):
        """Starts the program. Raises OSError when it cannot be started."""
        self.process = subprocess.Popen(command, cwd=folder, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, **board_platform.own_group())
        self.lock = threading.Lock()   # guards the ids, the open calls and `gone`
        self.last_id = 0
        self.calls = {}                # id -> Call, those not answered yet
        self.gone = False
        self.received = queue.Queue()  # the agent's own messages, for take()
        self.outgoing = queue.Queue()  # lines to write; None closes the program's input
        self.reading = threading.Thread(target=self.read, daemon=True)
        self.reading.start()
        threading.Thread(target=self.write, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()

    # The two threads.

    def read(self):
        for line in self.process.stdout:
            try:
                message = json.loads(line.decode("utf-8", "replace"))
                if b"\\ud" in line.lower():
                    # Half a character, which JSON can carry and no file can: it becomes "?". Whole ones stay.
                    message = json.loads(json.dumps(message, ensure_ascii=False).encode("utf-8", "replace"))
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message:
                self.receive(message)
                continue
            with self.lock:
                call = self.calls.pop(message.get("id"), None)
            if call and "error" in message:
                call.finish(error=AgentError(message["error"]))
            elif call:
                call.finish(result=message.get("result"))
        self.process.stdout.close()
        self.ended()

    def receive(self, message):
        """Something the agent sent by itself. Called by the reading thread, in order."""
        self.received.put(message)

    def watch(self):
        self.process.wait()
        self.reading.join(DRAIN_SECONDS)  # what it wrote before it ended comes first
        self.ended()

    def ended(self):
        with self.lock:
            self.gone = True
            waiting, self.calls = list(self.calls.values()), {}
        for call in waiting:
            call.finish(error=AgentGone("the program ended"))

    def write(self):
        try:
            while True:
                line = self.outgoing.get()
                if line is None:
                    break
                self.process.stdin.write(line)
                self.process.stdin.flush()
        except OSError:
            pass  # the program ended: the reading thread says so
        try:
            self.process.stdin.close()
        except OSError:
            pass

    def send(self, message):
        self.outgoing.put((json.dumps(dict(message, jsonrpc="2.0")) + "\n").encode("utf-8"))

    # What the caller uses.

    def begin(self, method, params):
        """Sends a request and gives its Call at once."""
        call = Call()
        with self.lock:
            if self.gone:
                call.finish(error=AgentGone("the program ended"))
                return call
            self.last_id += 1
            self.calls[self.last_id] = call
            self.send({"id": self.last_id, "method": method, "params": params})
        return call

    def call(self, method, params, seconds):
        """Sends a request and waits for its result, at most `seconds`."""
        call = self.begin(method, params)
        if not call.wait(seconds):
            raise AgentGone("no answer to " + method + " in " + str(seconds) + " seconds")
        return call.value()

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    def take(self):
        """What the agent sent by itself since the last take, in order: {method, params}, and `id` on a request."""
        messages = []
        while True:
            try:
                messages.append(self.received.get_nowait())
            except queue.Empty:
                return messages

    def answer(self, request, result):
        self.send({"id": request["id"], "result": result})

    def refuse(self, request):
        self.send({"id": request["id"], "error": {"code": -32601, "message": "not supported by this client"}})

    def close(self):
        """Closes the program's input, on which an agent ends by itself."""
        self.outgoing.put(None)

    def stop(self, seconds=None):
        """Closes the program's input, and ends the program when it does not end by itself in time."""
        self.close()
        try:
            self.process.wait(self.END_SECONDS or STOP_SECONDS if seconds is None else seconds)
        except subprocess.TimeoutExpired:
            board_platform.end_group(self.process.pid)
            self.process.wait()
