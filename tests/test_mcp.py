#!/usr/bin/env python3
"""Test the MCP server over stdio with a mocked Siri UI and no model."""

import importlib.util
import json
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader

sys.dont_write_bytecode = True

from test_queue import QUEUE, ROOT, Sandbox, risky, safe  # noqa: E402

SERVER = ROOT / "scripts" / "siri-relay-mcp"


def load(path):
    loader = SourceFileLoader(path.name.replace("-", "_"), str(path))
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader(loader.name, loader)
    )
    loader.exec_module(module)
    return module


class Client:
    def __init__(self, box):
        self.next_id = 0
        self.process = subprocess.Popen(
            [str(SERVER)],
            env=box.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )

    def write(self, text):
        self.process.stdin.write(text + "\n")
        self.process.stdin.flush()

    def read(self):
        return json.loads(self.process.stdout.readline())

    def request(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        self.write(json.dumps({**message, **({"params": params} if params else {})}))
        response = self.read()
        assert response["jsonrpc"] == "2.0" and response["id"] == self.next_id
        return response

    def call(self, name, ok=True, **arguments):
        response = self.request("tools/call", {"name": name, "arguments": arguments})
        result = response["result"]
        text = result["content"][0]["text"]
        assert result["isError"] != ok, text
        assert "/siri" not in text, f"Slash commands do not exist here: {text}"
        assert "siri-relay-queue" not in text, f"Reveals a way around approval: {text}"
        return text

    def close(self):
        self.process.stdin.close()
        assert self.process.wait(timeout=30) == 0
        self.process.stdout.close()


def test_protocol(box, client):
    # Newer clients try this first and fall back to initialize on an error.
    assert client.request("server/discover")["error"]["code"] == -32601

    result = client.request("initialize", {"protocolVersion": "2025-06-18"})["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "siri-relay"
    assert 0 < len(result["instructions"]) < 4096, "Some agents cut longer ones"
    newer = client.request("initialize", {"protocolVersion": "2099-01-01"})["result"]
    assert newer["protocolVersion"] == "2025-11-25"

    client.write('{"jsonrpc":"2.0","method":"notifications/initialized"}')
    assert client.request("ping")["result"] == {}, "A notification was answered"

    client.write("not json")
    assert client.read()["error"]["code"] == -32700
    client.write("[]")
    assert client.read()["error"]["code"] == -32600

    unknown = client.request("tools/call", {"name": "confirm", "arguments": {}})
    assert unknown["error"]["code"] == -32602
    for bad in ("1", 0, True, None):
        response = client.request(
            "tools/call", {"name": "request_approval", "arguments": {"action": bad}}
        )
        assert response["error"]["code"] == -32602


def test_tools_match_the_queue(box, client):
    tools = {t["name"]: t for t in client.request("tools/list")["result"]["tools"]}
    assert set(tools) == {
        "run_actions",
        "request_approval",
        "continue_request",
        "list_queue",
    }, "Agents must not get a tool that approves or retries by itself"

    queue = load(QUEUE)
    action = tools["run_actions"]["inputSchema"]["properties"]["actions"]["items"]
    assert set(action["properties"]) == queue.ACTION_KEYS

    description = action["properties"]["type"]["description"]
    listed = description.split("immediately:")[1].split("Anything else")[0]
    for safe_type in queue.SAFE_TYPES:
        assert safe_type in listed, f"{safe_type} is not described"
    assert listed.count(".") - 1 == len(queue.SAFE_TYPES), "Lists an unsafe type"


def test_plan_and_approval(box, client):
    text = "Send $50 don't"
    output = client.call(
        "run_actions",
        actions=[
            safe("One $50 don't"),
            risky(text, recipient="Sam", message="hi", depends_on=[1]),
            safe("After", depends_on=[2]),
        ],
    )
    assert "Sent 1 action(s)" in output and "request_approval" in output
    assert box.siri() == ["One $50 don't"]

    (box.temp / "answer").write_text("Not Now\n")
    assert "did not approve" in client.call("request_approval", action=2)
    assert box.siri() == []

    (box.temp / "answer").write_text("Send\n")
    client.call("request_approval", action=2)
    assert box.siri() == [text, "After"]
    client.call("request_approval", ok=False, action=2)
    assert "Recently sent" in client.call("list_queue")


def test_problems_are_reported(box, client):
    client.call("run_actions", ok=False, actions=[])
    client.call("run_actions", ok=False, actions=[{"type": "app.open"}])
    client.call("continue_request", ok=False, request=9)
    client.call("run_actions", actions=[safe("FAIL"), safe("CRASH")])
    (box.data / "siri-ui.lock").rmdir()
    assert "#1" in client.call("list_queue")
    assert "need attention" in client.call("run_actions", actions=[safe("Fine")])

    (box.data / "siri-ui.lock").mkdir()
    output = client.call("run_actions", actions=[safe("Busy")])
    assert "continue_request with request 3" in output
    (box.data / "siri-ui.lock").rmdir()
    box.siri()
    client.call("continue_request", request=3)
    assert box.siri() == ["Busy"]


def test_dry_run(box, client):
    # The server was started normally; the setting is read for each call.
    (box.data).mkdir(parents=True, exist_ok=True)
    (box.data / ".env").write_text("SIRI_DRY_RUN=1\n")
    assert "[DRY RUN] One" in client.call("run_actions", actions=[safe("One")])
    assert "Dry run" in client.call("request_approval", action=1)
    assert box.siri() == []


def test_closing_mid_action_finishes_it(box, client):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_actions", "arguments": {"actions": [safe("One")]}},
    }
    client.write(json.dumps(message))
    client.close()
    assert box.siri() == ["One"] and box.states() == ["sent"]


def main():
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            with tempfile.TemporaryDirectory() as temp:
                box = Sandbox(temp)
                if name == "test_dry_run":
                    del box.env["SIRI_DRY_RUN"]
                client = Client(box)
                try:
                    test(box, client)
                    if not client.process.stdin.closed:
                        client.close()
                except AssertionError as error:
                    raise SystemExit(f"{name}: {error or 'assertion failed'}") from error
                finally:
                    client.process.kill()


if __name__ == "__main__":
    main()
