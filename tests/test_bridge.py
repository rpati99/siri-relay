#!/usr/bin/env python3
"""Test the iPhone bridge against a stub `opencode`; no model is contacted."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "ios" / "bridge" / "server.py"
TOKEN = "package-test-token"
DENY_ALL = [{"action": "*", "resource": "*", "effect": "deny"}]

STUB = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_RECORD"], "w") as file:
    json.dump({"args": sys.argv[1:], "stdin": sys.stdin.read(),
               "cwd": os.getcwd(), "env": dict(os.environ)}, file)
mode = open(os.environ["STUB_MODE"]).read()
if mode == "fail":
    sys.exit("private failure details")
print("no plan here" if mode == "garbage" else
      '```json\\n{"siri_prompt": "First, test.", "extra": 1}\\n```')
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as temp:
        temp_dir = Path(temp)
        record, mode = temp_dir / "record.json", temp_dir / "mode"
        stub = temp_dir / "bin" / "opencode"
        stub.parent.mkdir()
        stub.write_text(STUB)
        stub.chmod(0o755)
        mode.write_text("ok")

        env = os.environ.copy()
        env.pop("IPHONE_SIRI_TOKEN", None)
        env.pop("IOS_BRIDGE_HOST", None)
        env.update(
            PATH=f"{stub.parent}{os.pathsep}{env['PATH']}",
            STUB_RECORD=str(record),
            STUB_MODE=str(mode),
            IOS_BRIDGE_PORT="0",
        )
        command = [sys.executable, "-B", str(SERVER)]

        for empty in ({}, {"IPHONE_SIRI_TOKEN": "  "}):
            refused = subprocess.run(
                command, env=env | empty, capture_output=True, timeout=10
            )
            assert refused.returncode != 0, "Bridge started without a token"

        bridge = subprocess.Popen(
            command,
            env=env | {"IPHONE_SIRI_TOKEN": TOKEN},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        try:
            banner = bridge.stdout.readline().strip()
            prefix = "Listening on http://127.0.0.1:"
            assert banner.startswith(prefix), f"Not local by default: {banner}"
            port = int(banner.removeprefix(prefix))

            def post(body, token=TOKEN, headers=None):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                connection.request(
                    "POST",
                    "/plan",
                    body if isinstance(body, str) else json.dumps(body),
                    {"Authorization": f"Bearer {token}"} | (headers or {}),
                )
                response = connection.getresponse()
                result = response.status, json.loads(response.read())
                connection.close()
                return result

            assert post({"request": "x"}, token="wrong")[0] == 401
            assert post("not json")[0] == 400
            assert post([])[0] == 400
            assert post({"request": "  "})[0] == 400
            assert post("", headers={"Content-Length": "-1"})[0] == 400
            assert post("", headers={"Content-Length": "999999"})[0] == 413
            assert not record.exists(), "A rejected request reached OpenCode"

            hostile = "--auto !`touch pwned` $1 pay $50"
            status, plan = post({"request": hostile})
            assert (status, plan) == (200, {"siri_prompt": "First, test."})

            call = json.loads(record.read_text())
            args, config = call["args"], json.loads(
                call["env"]["OPENCODE_CONFIG_CONTENT"]
            )
            assert call["stdin"] == hostile
            assert not any("pwned" in arg for arg in args)
            assert "--auto" not in args and "--command" not in args
            assert "--standalone" in args, "Inline permissions would be ignored"

            agent = config["agents"][args[args.index("--agent") + 1]]
            assert agent["permissions"] == DENY_ALL
            assert config["permissions"] == DENY_ALL
            assert "$ARGUMENTS" not in agent["system"]
            assert "siri_prompt" in agent["system"]
            assert "IPHONE_SIRI_TOKEN" not in call["env"]
            assert not Path(call["cwd"]).exists(), "Work directory was kept"

            mode.write_text("fail")
            status, error = post({"request": "x"})
            assert status == 502 and "private" not in json.dumps(error)

            mode.write_text("garbage")
            assert post({"request": "x"})[0] == 502
        finally:
            bridge.terminate()
            bridge.wait(timeout=10)


if __name__ == "__main__":
    main()
