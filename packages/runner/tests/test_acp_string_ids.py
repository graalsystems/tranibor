"""JSON-RPC ids are opaque: a string id is echoed back unchanged (#2752).

codex-acp 0.16.0 numbers its requests to the client with UUIDs. The runner read ids with `int()`:
its reader task died on the first one (an MCP tool's permission) and the run was lost.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from tranibor_runner.acp import AcpClient, Request, Response, decode
from tranibor_runner.acp.protocol import SESSION_REQUEST_PERMISSION, error_response

UUID = "f446bbfc-6081-4d5e-86dc-b0c50be23d73"


def test_a_string_id_is_kept_as_received() -> None:
    line = json.dumps({"jsonrpc": "2.0", "id": UUID, "method": SESSION_REQUEST_PERMISSION, "params": {}})
    request = decode(line)
    assert isinstance(request, Request) and request.id == UUID
    response = decode(json.dumps({"jsonrpc": "2.0", "id": UUID, "result": {}}))
    assert isinstance(response, Response) and response.id == UUID


def test_an_integer_id_stays_an_integer_and_a_numeric_string_stays_a_string() -> None:
    as_int = decode('{"jsonrpc":"2.0","id":7,"result":{}}')
    as_str = decode('{"jsonrpc":"2.0","id":"7","result":{}}')
    assert isinstance(as_int, Response) and as_int.id == 7
    assert isinstance(as_str, Response) and as_str.id == "7"


def test_an_answer_carries_the_id_it_answers() -> None:
    assert json.loads(Response(id=UUID, result={}).encode())["id"] == UUID
    assert json.loads(error_response(UUID, -32601, "no").encode())["id"] == UUID
    assert json.loads(Request(id=3, method="x").encode())["id"] == 3


def test_a_null_id_is_noise_not_a_crash() -> None:
    assert decode('{"jsonrpc":"2.0","id":null,"result":{}}') is None


async def test_the_reader_answers_a_request_with_a_string_id(tmp_path: Any) -> None:
    client = AcpClient(["agent"], cwd=str(tmp_path))
    answers: list[Response] = []

    async def capture(response: Response) -> None:
        answers.append(response)

    client.respond = capture  # type: ignore[method-assign]
    reader = asyncio.StreamReader()
    client.process = SimpleNamespace(stdout=reader)  # type: ignore[assignment]
    permission = {
        "jsonrpc": "2.0",
        "id": UUID,
        "method": SESSION_REQUEST_PERMISSION,
        "params": {"toolCall": {"title": "Tool: platform/validate_result"}, "options": []},
    }
    reader.feed_data((json.dumps(permission) + "\n").encode())
    reader.feed_eof()
    await client._read_messages()
    assert [a.id for a in answers] == [UUID]
