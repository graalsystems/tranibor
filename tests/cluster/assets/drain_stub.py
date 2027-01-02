"""A stand-in for the platform's API and for a slow model provider, for `test_update_keeps_agents_at_work.py`.

It runs in one pod of the test's namespace and plays, over plain HTTP:

- `GET /api/v1/internal/runs/<id>/network`: what the egress proxy asks; the run may reach `ALLOW_HOST`;
- `POST /api/v1/internal/runs/<id>/network/decisions`: the proxy's reports, kept as the proxy sent them;
- `POST /v1/chat/completions`: a model that streams `CHUNKS` server-sent events, one per second, the last
  one carrying `LAST-CHUNK`, and counts every request it receives;
- `GET /stub/requests` and `GET /stub/decisions`: what the test asserts on.

Standard library only: it runs in a stock Python image.
"""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ALLOW_HOST = os.environ["ALLOW_HOST"]
CHUNKS = int(os.environ.get("CHUNKS", "70"))

LOCK = threading.Lock()
STATE: dict[str, Any] = {"model_requests": 0, "decisions": []}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _json(self, status: int, body: Any) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _read(self) -> bytes:
        return self.rfile.read(int(self.headers.get("content-length") or 0))

    def do_GET(self) -> None:
        if self.path.startswith("/api/v1/internal/runs/") and self.path.endswith("/network"):
            run_id = self.path.split("/")[5]
            self._json(
                200,
                {"run_id": run_id, "allow": [ALLOW_HOST], "org": "drain", "project": "drain", "listed": True},
            )
        elif self.path == "/stub/requests":
            self._json(200, {"model_requests": STATE["model_requests"]})
        elif self.path == "/stub/decisions":
            self._json(200, STATE["decisions"])
        else:
            self._json(404, {"error": self.path})

    def do_POST(self) -> None:
        body = self._read()
        if self.path.endswith("/network/decisions"):
            with LOCK:
                STATE["decisions"].append(json.loads(body))
            self._json(200, {})
        elif self.path == "/v1/chat/completions":
            with LOCK:
                STATE["model_requests"] += 1
            self._stream()
        else:
            self._json(404, {"error": self.path})

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("transfer-encoding", "chunked")
        self.end_headers()
        for index in range(CHUNKS):
            text = "LAST-CHUNK" if index == CHUNKS - 1 else f"word{index} "
            event = {"choices": [{"index": 0, "delta": {"content": text}}], "model": "slow"}
            self._chunk(f"data: {json.dumps(event)}\n\n")
            time.sleep(1)
        self._chunk("data: [DONE]\n\n")
        self.wfile.write(b"0\r\n\r\n")

    def _chunk(self, data: str) -> None:
        raw = data.encode()
        self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
        self.wfile.flush()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
