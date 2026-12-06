"""#2821: the journal said `hosted.mcp_unavailable {"server": "memory", "error": ""}` on 50 runs: `str()` of
several httpx exceptions is empty. The event now names the type, the cause and the host:port tried, and the
agent's stderr excerpt keeps its END (goose's OAuth line came last and was cut)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from tranibor_contracts import McpServerRef, StageInput
from tranibor_runner.acp.client import STDERR_EXCERPT, AcpClient
from tranibor_runner.failure_detail import DETAIL_LIMIT, describe_failure
from tranibor_runner.guardrails import GuardRails
from tranibor_runner.loopback.mcp import McpProxy


def test_an_exception_with_an_empty_str_still_names_its_type_cause_and_host() -> None:
    try:
        try:
            raise OSError("boom")
        except OSError as inner:
            raise httpx.ReadTimeout("") from inner
    except httpx.ReadTimeout as exc:
        assert str(exc) == ""
        text = describe_failure(exc, "http://ecphoria:8432/mcp?token=secret")
    assert text.startswith("ReadTimeout: ")
    assert "cause: OSError" in text
    assert "url: ecphoria:8432" in text
    assert "secret" not in text and "/mcp" not in text


def test_the_description_is_bounded() -> None:
    assert len(describe_failure(ValueError("x" * 5000))) <= DETAIL_LIMIT


@pytest.mark.asyncio
async def test_the_relay_journals_the_type_of_an_exception_whose_str_is_empty(
    stage_input: StageInput,
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("")

    ref = McpServerRef(url="http://ecphoria:8432/mcp", env={"Authorization": "Bearer sekret"})
    step = stage_input.model_copy(
        update={"tools": stage_input.tools.model_copy(update={"mcp": {"memory": ref}})}
    )
    recorded: list[tuple[str, dict[str, Any]]] = []

    async def record(type_: str, payload: dict[str, Any]) -> None:
        recorded.append((type_, payload))

    proxy = McpProxy(
        step,
        record,
        GuardRails(step.permissions, list(step.allowed_paths), workspace="/workspace"),
        transport=httpx.MockTransport(refuse),
        verbatim=True,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=proxy.app()), base_url="http://127.0.0.1:4002"
    ) as client:
        answer = await client.post("/mcp/memory", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})

    assert answer.status_code == 502
    error = next(p["error"] for t, p in recorded if t == "hosted.mcp_unavailable")
    assert "RemoteProtocolError" in error and "ecphoria:8432" in error
    assert "sekret" not in error


def test_the_stderr_excerpt_keeps_the_end_of_a_long_stderr() -> None:
    client = AcpClient(["/nonexistent"], cwd="/tmp")
    client.stderr_tail = [
        "noise " * 400,
        "Open the following URL to authorize memory: http://127.0.0.1:4002/x",
    ]
    excerpt = client.stderr_lines()
    assert excerpt.endswith("authorize memory: http://127.0.0.1:4002/x")
    assert len(excerpt) <= STDERR_EXCERPT
