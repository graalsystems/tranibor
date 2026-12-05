# SPDX-License-Identifier: Apache-2.0
"""A tiny OpenAI-compatible server on loopback that records what it is asked (S67-12).

Answers `pong` on `/v1/chat/completions` and `/v1/responses`, streamed or not, so a REAL agent binary
(codex-acp, goose) can be pointed at it and the test can read where its model call went.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _has_tool_result(body) -> bool:
    """True once the agent has sent a tool's result back (either API's shape)."""
    if not isinstance(body, dict):
        return False
    for item in body.get("input") or []:
        if isinstance(item, dict) and item.get("type") == "function_call_output":
            return True
    return any(isinstance(m, dict) and m.get("role") == "tool" for m in body.get("messages") or [])


def _tool_named(body, wanted: str) -> tuple[str, str | None] | None:
    """`(name, namespace)` of the tool of the request whose name ends with `wanted`.

    Agents prefix an MCP tool's name (goose: `platform__validate_result`) or nest it in a namespace
    (codex: `mcp__platform` holds `validate_result`).
    """
    if not isinstance(body, dict):
        return None
    found: list[tuple[str, str | None]] = []

    def walk(node, namespace):
        if isinstance(node, dict):
            name = node.get("name") or (node.get("function") or {}).get("name")
            if isinstance(name, str) and name.endswith(wanted) and "tools" not in node:
                found.append((name, namespace))
            inner = node.get("name") if node.get("type") == "namespace" else namespace
            for v in node.values():
                walk(v, inner)
        elif isinstance(node, list):
            for v in node:
                walk(v, namespace)

    walk(body.get("tools"), None)
    return found[0] if found else None


class FakeOpenAIServer:
    def __init__(self, tool_call: tuple[str, dict] | None = None):  # noqa: C901
        """`tool_call=(suffix, arguments)`: until the agent has sent a tool result back, the model
        asks for the tool whose name ends with `suffix` (if the request lists none, it says so)."""
        self.requests = []
        self.tool_call = tool_call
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

            def _tool_call(self, path, stream, name, namespace, arguments):
                args = json.dumps(arguments)
                if path.endswith("/responses"):
                    item = {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "call_1",
                        "name": name,
                        "arguments": args,
                        "status": "completed",
                        **({"namespace": namespace} if namespace else {}),
                    }
                    resp = {
                        "id": "resp_tc",
                        "object": "response",
                        "status": "completed",
                        "model": "m",
                        "output": [item],
                        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
                    }
                    self.send_response(200)
                    self.send_header("content-type", "text/event-stream" if stream else "application/json")
                    self.end_headers()
                    if not stream:
                        self.wfile.write(json.dumps(resp).encode())
                        return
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
                                "item": {**item, "arguments": "", "status": "in_progress"},
                            },
                        ),
                        (
                            "response.function_call_arguments.done",
                            {
                                "type": "response.function_call_arguments.done",
                                "item_id": "fc_1",
                                "output_index": 0,
                                "arguments": args,
                            },
                        ),
                        (
                            "response.output_item.done",
                            {"type": "response.output_item.done", "output_index": 0, "item": item},
                        ),
                        ("response.completed", {"type": "response.completed", "response": resp}),
                    ]
                    for n, d in ev:
                        self.wfile.write(f"event: {n}\ndata: {json.dumps(d)}\n\n".encode())
                    return
                call = {
                    "index": 0,
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": name, "arguments": args},
                }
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
                                    "delta": {"role": "assistant", "tool_calls": [call]},
                                    "finish_reason": None,
                                }
                            ],
                        },
                        {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                        {
                            **base,
                            "choices": [],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                        },
                    ]
                    for c in chunks:
                        self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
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
                                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                                    "finish_reason": "tool_calls",
                                }
                            ],
                            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                        }
                    ).encode()
                )

            def do_POST(self):
                j = self._rec()
                path = self.path.split("?")[0]
                stream = isinstance(j, dict) and j.get("stream")
                called = None
                if outer.tool_call and not _has_tool_result(j):
                    called = _tool_named(j, outer.tool_call[0])
                if called:
                    self._tool_call(path, stream, called[0], called[1], outer.tool_call[1])
                    return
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
