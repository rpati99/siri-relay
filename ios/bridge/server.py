#!/usr/bin/env python3

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "0.0.0.0"
PORT = 5050
TOKEN = os.environ["IPHONE_SIRI_TOKEN"]
PROJECT_DIR = os.path.expanduser("~/siri-agent")


def extract_plan(raw_output: str) -> dict:
    raw_output = raw_output.strip()

    # OpenCode --format json returns JSON events. Find the final text payload.
    try:
        parsed = json.loads(raw_output)

        if isinstance(parsed, dict):
            for key in ("text", "content", "output", "message"):
                value = parsed.get(key)
                if isinstance(value, str):
                    raw_output = value.strip()
                    break

        elif isinstance(parsed, list):
            text_parts = []

            for item in parsed:
                if not isinstance(item, dict):
                    continue

                for key in ("text", "content", "output"):
                    value = item.get(key)
                    if isinstance(value, str):
                        text_parts.append(value)

            if text_parts:
                raw_output = text_parts[-1].strip()
    except json.JSONDecodeError:
        pass

    if raw_output.startswith("```"):
        raw_output = raw_output.removeprefix("```json")
        raw_output = raw_output.removeprefix("```")
        raw_output = raw_output.removesuffix("```").strip()

    # Find the model's JSON object even if OpenCode printed status text.
    start = raw_output.find("{")
    end = raw_output.rfind("}")

    if start == -1 or end == -1:
        raise ValueError(f"No JSON object found in OpenCode output: {raw_output}")

    return json.loads(raw_output[start : end + 1])


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/plan":
            self.send_json(404, {"error": "Not found"})
            return

        expected = f"Bearer {TOKEN}"
        received = self.headers.get("Authorization", "")

        if received != expected:
            self.send_json(401, {"error": "Unauthorized"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            request_text = str(body.get("request", "")).strip()

            if not request_text:
                self.send_json(400, {"error": "Missing request"})
                return

            result = subprocess.run(
                [
                    "opencode",
                    "run",
                    "--auto",
                    "--command",
                    "iphone-siri",
                    request_text,
                ],
                cwd=PROJECT_DIR,
                capture_output=True,
                text=True,
                timeout=120,
            )

            if result.returncode != 0:
                self.send_json(
                    500,
                    {
                        "error": "OpenCode failed",
                        "stderr": result.stderr.strip(),
                        "stdout": result.stdout.strip(),
                    },
                )
                return

            plan = extract_plan(result.stdout)
            self.send_json(200, plan)

        except subprocess.TimeoutExpired:
            self.send_json(504, {"error": "OpenCode timed out"})
        except json.JSONDecodeError as exc:
            self.send_json(500, {"error": "Invalid JSON", "details": str(exc)})
        except Exception as exc:
            self.send_json(500, {"error": str(exc)})

    def log_message(self, message_format: str, *args) -> None:
        print(f"{self.client_address[0]} - {message_format % args}")


if __name__ == "__main__":
    print(f"Listening on http://{HOST}:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
