#!/usr/bin/env python3

import hmac
import json
import os
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AGENT = "iphone-siri"
PROMPT_PATH = Path(__file__).resolve().parent.parent / "iphone-siri.md"
MAX_BODY_BYTES = 16 * 1024
OPENCODE_TIMEOUT_SECONDS = 120
DENY_ALL = [{"action": "*", "resource": "*", "effect": "deny"}]


def opencode_env() -> dict:
    """Define the agent inline so no other configuration can grant it tools."""
    config = {
        "permissions": DENY_ALL,
        "agents": {
            AGENT: {
                "description": "Rewrite one iPhone request as a Siri instruction",
                "mode": "primary",
                "system": PROMPT_PATH.read_text(encoding="utf-8"),
                "permissions": DENY_ALL,
            }
        },
    }

    env = os.environ.copy()
    env.pop("IPHONE_SIRI_TOKEN", None)
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
    env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
    return env


def run_opencode(request_text: str) -> subprocess.CompletedProcess:
    # Never pass the request through an OpenCode command template: OpenCode runs
    # any !`shell` block it finds there, whatever the agent's permissions are.
    # Standard input also stops a request from being parsed as a CLI flag.
    #
    # --standalone is required because the shared background service ignores
    # OPENCODE_CONFIG_CONTENT. Never add --auto.
    with tempfile.TemporaryDirectory(prefix="siri-relay-bridge-") as work_dir:
        return subprocess.run(
            [
                "opencode",
                "run",
                "--standalone",
                "--archived",
                "--title",
                "iPhone Siri request",
                "--agent",
                AGENT,
            ],
            input=request_text,
            cwd=work_dir,
            env=opencode_env(),
            capture_output=True,
            text=True,
            timeout=OPENCODE_TIMEOUT_SECONDS,
        )


def extract_plan(raw_output: str) -> dict:
    # Find the model's JSON object even if OpenCode printed status text or the
    # model wrapped it in a Markdown fence.
    start = raw_output.find("{")
    end = raw_output.rfind("}")

    if start == -1 or end < start:
        raise ValueError("No JSON object found in OpenCode output")

    plan = json.loads(raw_output[start : end + 1])
    siri_prompt = plan.get("siri_prompt")

    if not isinstance(siri_prompt, str) or not siri_prompt.strip():
        raise ValueError("OpenCode output has no siri_prompt")

    return {"siri_prompt": siri_prompt.strip()}


class Handler(BaseHTTPRequestHandler):
    # Drop clients that connect and then stop sending data.
    timeout = 30

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def is_authorized(self) -> bool:
        expected = f"Bearer {self.server.token}".encode("utf-8")
        received = self.headers.get("Authorization", "").encode("utf-8")
        return hmac.compare_digest(received, expected)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/plan":
            self.send_json(404, {"error": "Not found"})
            return

        if not self.is_authorized():
            self.send_json(401, {"error": "Unauthorized"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1

        if length < 0:
            self.send_json(400, {"error": "Invalid Content-Length"})
            return

        if length > MAX_BODY_BYTES:
            self.send_json(413, {"error": "Request too large"})
            return

        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            self.send_json(400, {"error": "Invalid JSON"})
            return

        request_text = body.get("request") if isinstance(body, dict) else None

        if not isinstance(request_text, str) or not request_text.strip():
            self.send_json(400, {"error": "Missing request"})
            return

        # Details go to the server log only; they can reveal local paths.
        try:
            result = run_opencode(request_text.strip())

            if result.returncode != 0:
                self.log_error("OpenCode failed: %s", result.stderr.strip())
                self.send_json(502, {"error": "OpenCode failed"})
                return

            plan = extract_plan(result.stdout)
        except subprocess.TimeoutExpired:
            self.send_json(504, {"error": "OpenCode timed out"})
        except ValueError as error:
            self.log_error("Unusable OpenCode output: %s", error)
            self.send_json(502, {"error": "OpenCode returned no usable plan"})
        except OSError as error:
            self.log_error("Could not run OpenCode: %s", error)
            self.send_json(500, {"error": "Could not run OpenCode"})
        else:
            self.send_json(200, plan)

    def log_message(self, message_format: str, *args) -> None:
        print(f"{self.client_address[0]} - {message_format % args}", flush=True)


class BridgeServer(ThreadingHTTPServer):
    def __init__(self, address: tuple, token: str) -> None:
        self.token = token
        super().__init__(address, Handler)


def main() -> None:
    token = os.environ.get("IPHONE_SIRI_TOKEN", "").strip()

    if not token:
        sys.exit("Set IPHONE_SIRI_TOKEN to a random value before starting.")

    host = os.environ.get("IOS_BRIDGE_HOST") or "127.0.0.1"
    port = int(os.environ.get("IOS_BRIDGE_PORT") or "5050")

    server = BridgeServer((host, port), token)
    print(f"Listening on http://{host}:{server.server_port}", flush=True)

    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            "Warning: other devices can reach this bridge over unencrypted HTTP.",
            file=sys.stderr,
        )

    server.serve_forever()


if __name__ == "__main__":
    main()
