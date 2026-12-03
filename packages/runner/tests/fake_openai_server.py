# SPDX-License-Identifier: Apache-2.0
"""A tiny OpenAI-compatible server on loopback that records what it is asked (S67-12).

Answers `pong` on `/v1/chat/completions` and `/v1/responses`, streamed or not, so a REAL agent binary
(codex-acp, goose) can be pointed at it and the test can read where its model call went.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeOpenAIServer:
    def __init__(self):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _rec(self):
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n).decode() if n else ""
                try:
                    j = json.loads(body)
                except Exception:
                    j = body
                outer.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "auth": self.headers.get("authorization"),
                        "body": j,
                    }
                )
                return j

            def do_GET(self):
                self._rec()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"object": "list", "data": [{"id": "m", "object": "model"}]}).encode()
                )

            def do_POST(self):
                j = self._rec()
                path = self.path.split("?")[0]
                stream = isinstance(j, dict) and j.get("stream")
                if path.endswith("/responses"):
                    rid = "resp_1"
                    resp = {
                        "id": rid,
                        "object": "response",
                        "status": "completed",
                        "model": "m",
                        "output": [
                            {
                                "type": "message",
                                "id": "msg_1",
                                "role": "assistant",
                                "status": "completed",
                                "content": [{"type": "output_text", "text": "pong", "annotations": []}],
                            }
                        ],
                        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
                    }
                    if stream:
                        self.send_response(200)
                        self.send_header("content-type", "text/event-stream")
                        self.end_headers()
                        ev = [
                            (
                                "response.created",
                                {
                                    "type": "response.created",
                                    "response": {**resp, "status": "in_progress", "output": []},
                                },
                            ),
                            (
                                "response.output_item.added",
                                {
                                    "type": "response.output_item.added",
                                    "output_index": 0,
                                    "item": {
                                        "type": "message",
                                        "id": "msg_1",
                                        "role": "assistant",
                                        "status": "in_progress",
                                        "content": [],
                                    },
                                },
                            ),
                            (
                                "response.content_part.added",
                                {
                                    "type": "response.content_part.added",
                                    "item_id": "msg_1",
                                    "output_index": 0,
                                    "content_index": 0,
                                    "part": {"type": "output_text", "text": "", "annotations": []},
                                },
                            ),
                            (
                                "response.output_text.delta",
                                {
                                    "type": "response.output_text.delta",
                                    "item_id": "msg_1",
                                    "output_index": 0,
                                    "content_index": 0,
                                    "delta": "pong",
                                },
                            ),
                            (
                                "response.output_text.done",
                                {
                                    "type": "response.output_text.done",
                                    "item_id": "msg_1",
                                    "output_index": 0,
                                    "content_index": 0,
                                    "text": "pong",
                                },
                            ),
                            (
                                "response.output_item.done",
                                {
                                    "type": "response.output_item.done",
                                    "output_index": 0,
                                    "item": resp["output"][0],
                                },
                            ),
                            ("response.completed", {"type": "response.completed", "response": resp}),
                        ]
                        for n, d in ev:
                            self.wfile.write(f"event: {n}\ndata: {json.dumps(d)}\n\n".encode())
                    else:
                        self.send_response(200)
                        self.send_header("content-type", "application/json")
                        self.end_headers()
                        self.wfile.write(json.dumps(resp).encode())
                    return
                # chat completions
                if stream:
                    self.send_response(200)
                    self.send_header("content-type", "text/event-stream")
                    self.end_headers()
                    base = {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "m"}
                    chunks = [
                        {
                            **base,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"role": "assistant", "content": "pong"},
                                    "finish_reason": None,
                                }
                            ],
                        },
                        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                        {
                            **base,
                            "choices": [],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                        },
                    ]
                    for c in chunks:
                        self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    self.send_response(200)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "id": "c1",
                                "object": "chat.completion",
                                "created": 1,
                                "model": "m",
                                "choices": [
                                    {
                                        "index": 0,
                                        "message": {"role": "assistant", "content": "pong"},
                                        "finish_reason": "stop",
                                    }
                                ],
                                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                            }
                        ).encode()
                    )

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def stop(self):
        self.httpd.shutdown()
