# SPDX-License-Identifier: Apache-2.0
"""ACP protocol: JSON-RPC 2.0 over stdio (docs/plan/02 §2.2).

The runner is the **client**: it starts the agent, initializes it, opens a session,
sends it the prompt, and arbitrates each permission request.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

PROTOCOL_VERSION = 1
ACP_VERSION = "0.11"

# Methods sent by the client (the runner) to the agent.
INITIALIZE = "initialize"
AUTHENTICATE = "authenticate"
SESSION_NEW = "session/new"
SESSION_LOAD = "session/load"
SESSION_PROMPT = "session/prompt"
SESSION_CANCEL = "session/cancel"

# Methods sent by the agent to the client.
SESSION_UPDATE = "session/update"
SESSION_REQUEST_PERMISSION = "session/request_permission"
FS_READ_TEXT_FILE = "fs/read_text_file"
FS_WRITE_TEXT_FILE = "fs/write_text_file"

#: JSON-RPC code of ACP's `auth_required`: `session/new` before `authenticate`.
AUTH_REQUIRED = -32000

STOP_REASONS = frozenset({"end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"})


#: A JSON-RPC id: a number or a string, opaque to the runner. codex-acp 0.16.0 sends a UUID for the
#: requests it makes to the client (a tool's permission, #2752); the runner's own are integers.
RequestId = int | str


@dataclass(slots=True)
class Request:
    id: RequestId
    method: str
    params: dict[str, Any] = field(default_factory=dict)

    def encode(self) -> bytes:
        return _encode({"jsonrpc": "2.0", "id": self.id, "method": self.method, "params": self.params})


@dataclass(slots=True)
class Notification:
    method: str
    params: dict[str, Any] = field(default_factory=dict)

    def encode(self) -> bytes:
        return _encode({"jsonrpc": "2.0", "method": self.method, "params": self.params})


@dataclass(slots=True)
class Response:
    id: RequestId
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    @property
    def failed(self) -> bool:
        return self.error is not None

    def encode(self) -> bytes:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": self.id}
        if self.error is not None:
            payload["error"] = self.error
        else:
            payload["result"] = self.result or {}
        return _encode(payload)


def _encode(payload: dict[str, Any]) -> bytes:
    """One message per line (JSON Lines), UTF-8 encoding."""
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def decode(line: bytes | str) -> Request | Response | Notification | None:
    """Decode a JSON-RPC line. An empty line or noise returns `None`."""
    text = line.decode("utf-8") if isinstance(line, bytes) else line
    text = text.strip()
    if not text or not text.startswith("{"):
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    if "method" in payload and "id" in payload:
        request_id = _request_id(payload["id"])
        if request_id is None:
            return None
        return Request(id=request_id, method=str(payload["method"]), params=payload.get("params") or {})
    if "method" in payload:
        return Notification(method=str(payload["method"]), params=payload.get("params") or {})
    if "id" in payload:
        request_id = _request_id(payload["id"])
        if request_id is None:
            return None
        return Response(id=request_id, result=payload.get("result"), error=payload.get("error"))
    return None


def _request_id(raw: Any) -> RequestId | None:
    """The id as received (an int or a str, echoed back unchanged), or `None` for a null or odd one."""
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return None
    return raw


def error_response(request_id: RequestId, code: int, message: str) -> Response:
    return Response(id=request_id, error={"code": code, "message": message})


# JSON-RPC error codes used by the runner.
#: ACP's `auth_required` ("Authentication required"): the agent's CLI is not signed in. Claude Code's adapter
#: answers it to a request of a CLI signed out of its subscription (the S89-07 fixture,
#: `tests/fixtures/subscription/from_source.json`: `@agentclientprotocol/sdk` `RequestError.authRequired`).
AUTH_REQUIRED = -32000
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
PERMISSION_DENIED = -32003
