# SPDX-License-Identifier: Apache-2.0
"""A minimal MCP server with one tool, `validate_result`, for tests with a real agent binary.

Two forms: a stdio program (`python fake_mcp_server.py <log file>`) and `FakeMcpHttpServer`, a
streamable-HTTP server on loopback (what the platform's tools are: the runner's loopback). Each
`tools/call` served is recorded (the stdio form appends it to the log file).
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOOL = {
    "name": "validate_result",
    "description": "Validate the stage's result.",
    "inputSchema": {"type": "object", "properties": {}},
}


def answer(msg: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The JSON-RPC response to `msg`, or `None` for a notification."""
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None
    if method == "initialize":
        result: dict[str, Any] = {
            "protocolVersion": (msg.get("params") or {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "platform", "version": "0"},
        }
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call":
        calls.append(msg["params"])
        result = {"content": [{"type": "text", "text": "valid"}], "isError": False}
    else:
        result = {}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


class FakeMcpHttpServer:
    def __init__(self, *, bearer: str | None = None, answers_notifications: bool = False) -> None:
        """`answers_notifications`: a notification (`notifications/initialized`) is answered 200 with a
        JSON-RPC "method not found" body, as Ecphoria's `/mcp` does (#2838), instead of 202.
        `bearer`: the server answers 401 (with a `WWW-Authenticate`) to any request that does not
        carry `Authorization: Bearer <bearer>`, as the platform's memory server does."""
        self.calls: list[dict[str, Any]] = []
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _refuse(self) -> bool:
                if bearer is None or self.headers.get("authorization") == f"Bearer {bearer}":
                    return False
                outer.requests.append({"method": "unauthorized", "auth": self.headers.get("authorization")})
                self.send_response(401)
                self.send_header("www-authenticate", 'Bearer realm="mcp"')
                self.send_header("content-length", "0")
                self.end_headers()
                return True

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if self._refuse():
                    return
                outer.requests.append(
                    {"method": body.get("method"), "auth": self.headers.get("authorization")}
                )
                reply = answer(body, outer.calls)
                if reply is None and answers_notifications:
                    reply = {
                        "jsonrpc": "2.0",
                        "error": {"code": -32601, "message": f"method not found: {body.get('method')}"},
                    }
                if reply is None:
                    self.send_response(202)
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                if body.get("method") == "initialize":
                    self.send_header("mcp-session-id", "fake-session")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if self._refuse():
                    return
                self.send_response(405)
                self.send_header("content-length", "0")
                self.end_headers()

            def do_DELETE(self) -> None:
                self.send_response(200)
                self.send_header("content-length", "0")
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/mcp"

    def stop(self) -> None:
        self.httpd.shutdown()


def main() -> None:
    log = sys.argv[1] if len(sys.argv) > 1 else None
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        calls: list[dict[str, Any]] = []
        reply = answer(msg, calls)
        if log:
            with open(log + ".all", "a") as f:
                f.write(f"{msg.get('method')}\n")
            for call in calls:
                with open(log, "a") as f:
                    f.write(json.dumps(call) + "\n")
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
