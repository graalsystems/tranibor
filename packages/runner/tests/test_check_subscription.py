"""`check-subscription` (S89-96, ADR 0306): the vendor's own CLI is asked one sentence, on its smallest model,
with its person's token and no tool, and the platform is told a verdict and the plan's windows, nothing else.

The CLI is `fixtures/fake_turn_agent.py`, which records what it was started with; the pinned one was tried by
hand against a server playing the vendor (the pull request says how)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_runner import check_subscription as check
from tranibor_runner import cli
from tranibor_runner.config import RunnerSettings
from tranibor_runner.exits import Exit
from tranibor_runner.runner import RunOutcome
from tranibor_runner.serve_turn import BUILTIN_TOOLS
from tranibor_runner.vendor_tunnel import vendor_tunnel

API = "http://api.internal/api/v1/internal"
RUN_TOKEN = "check-run-token-" + "b" * 20
#: No shape on purpose.
TOKEN = "-".join(["canary", "subscription", "7c2e" * 8])
AGENT = Path(__file__).parent / "fixtures" / "fake_turn_agent.py"
LIMIT = "You've hit your usage limit · resets 8pm (UTC)"
OPENAPI = contracts.load_openapi()
RESETS = 1797624000
PLAN = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "unifiedWindows": {"five_hour": {"utilization": 0.12, "resetsAt": RESETS}},
    },
}


def _settings(**changes: Any) -> RunnerSettings:
    placed = {
        "run_place": "platform",
        "run_credential": RunCredential.SUBSCRIPTION,
        "run_provider": SubscriptionProvider.ANTHROPIC,
    }
    settings = RunnerSettings(run_id="check-c1", api_url=API, run_token=RUN_TOKEN)
    return settings.model_copy(update={**placed, **changes})


class Platform:
    """The one route a check speaks to, held to the contract; `fail` answers come first."""

    def __init__(self, *fail: int) -> None:
        self.fail = list(fail)
        self.said: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            return httpx.Response(self.fail.pop(0))
        assert (request.method, request.url.path) == ("POST", "/api/v1/internal/account-checks/check-c1")
        assert request.headers["authorization"] == f"Bearer {RUN_TOKEN}"
        body = json.loads(request.content)
        schemas = OPENAPI["components"]
        Draft202012Validator({"components": schemas, **schemas["schemas"]["AccountCheckResult"]}).validate(
            body
        )
        self.said.append(body)
        return httpx.Response(200, json={"status": "recorded"})


async def _check(
    tmp: Path, plan: dict[str, Any] | None = None, *, platform: Platform | None = None, **env: str
) -> tuple[Exit, Platform, list[dict[str, Any]]]:
    platform = platform or Platform()
    dump = tmp / "dump.jsonl"
    exported = {"FAKE_TURN_DUMP": str(dump), "FAKE_TURN_SCRIPT": json.dumps([plan or {"say": ["ok"]}]), **env}
    command = ["/usr/bin/env", *(f"{k}={v}" for k, v in exported.items()), sys.executable, str(AGENT)]
    code = await check.check_subscription(
        _settings(), command=command, transport=httpx.MockTransport(platform)
    )
    lines = [json.loads(line) for line in dump.read_text().splitlines()] if dump.exists() else []
    return code, platform, lines


@pytest.fixture(autouse=True)
def _pod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", TOKEN)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-gateway-s-key")
    monkeypatch.setenv("TRANIBOR_RUN_TOKEN", RUN_TOKEN)
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(name, raising=False)


async def test_the_cli_is_asked_one_sentence_on_the_smallest_model_with_no_tool(tmp_path: Path) -> None:
    code, platform, lines = await _check(tmp_path, {"say": ["ok, ", TOKEN], "sdk_messages": [PLAN]})

    assert code is Exit.OK
    assert platform.said == [
        {"verdict": "ok", "windows": {"five_hour": {"used": 0.12, "resets_at": "2026-12-18T20:00:00+00:00"}}}
    ]
    started = next(line for line in lines if line["kind"] == "start")
    settings = json.loads(started["settings"])
    assert settings["model"] == "haiku" and settings["permissions"]["deny"] == list(BUILTIN_TOOLS)
    assert started["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN, "its person's token, by name"
    assert not {"ANTHROPIC_API_KEY", "TRANIBOR_RUN_TOKEN"} & set(started["env"])
    assert not Path(started["env"]["CLAUDE_CONFIG_DIR"]).exists(), "nothing of it is left"
    opened = next(line for line in lines if line["kind"] == "session/new")["params"]
    assert opened["mcpServers"] == [] and opened["_meta"]["claudeCode"]["options"] == {"tools": []}
    assert [line["text"] for line in lines if line["kind"] == "prompt"] == [check.PROMPT]
    (sent,) = platform.requests
    assert TOKEN not in sent.content.decode(), "nor anything the model said"


@pytest.mark.parametrize(
    ("plan", "verdict"),
    [
        ({"say": [LIMIT]}, "limited"),
        ({"error": {"code": -32603, "message": LIMIT}}, "limited"),
        ({"error": {"code": -32000, "message": "Authentication required"}}, "signed_out"),
        ({"error": {"code": -32603, "message": "Internal error"}}, "failed"),
        ({"say": ["ok"], "end": "refusal"}, "failed"),
    ],
)
async def test_how_it_ended_is_the_verdict(tmp_path: Path, plan: dict[str, Any], verdict: str) -> None:
    code, platform, _ = await _check(tmp_path, plan)
    assert code is Exit.OK and platform.said == [{"verdict": verdict, "windows": {}}]


async def test_a_cli_that_refuses_the_token_before_a_session_is_signed_out(tmp_path: Path) -> None:
    _, platform, _ = await _check(tmp_path, FAKE_TURN_SIGNED_OUT="1")
    assert platform.said == [{"verdict": "signed_out", "windows": {}}]


async def test_a_cli_that_does_not_start_is_a_failed_check(tmp_path: Path) -> None:
    platform = Platform()
    code = await check.check_subscription(
        _settings(), command=[str(tmp_path / "absent")], transport=httpx.MockTransport(platform)
    )
    assert code is Exit.OK and platform.said == [{"verdict": "failed", "windows": {}}]


async def test_a_tool_it_asks_for_is_refused(tmp_path: Path) -> None:
    plan = {"permissions": ["Bash"], "fs_write": "note.txt", "say": ["ok"]}
    _, _, lines = await _check(tmp_path, plan)
    assert next(line for line in lines if line["kind"] == "permission")["option"] == "reject"
    assert "error" in next(line for line in lines if line["kind"] == "fs_write")["answer"]


async def test_a_platform_that_stumbles_is_told_again_and_one_that_refuses_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def at_once(_: float) -> None:
        return None

    monkeypatch.setattr(check, "_pause", at_once)
    code, platform, _ = await _check(tmp_path, platform=Platform(502, 503))
    assert code is Exit.OK and len(platform.requests) == 3 and len(platform.said) == 1
    code, platform, _ = await _check(tmp_path, platform=Platform(403))
    assert code is Exit.INPUT_NOT_FOUND and len(platform.requests) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"run_place": "outpost:op-1"},
        {"run_credential": RunCredential.GATEWAY},
        {"run_provider": None},
        {"run_provider": SubscriptionProvider.GOOGLE},
        {"run_id": "run-1"},
    ],
)
async def test_anything_but_a_check_on_the_platform_starts_no_cli(changes: dict[str, Any]) -> None:
    platform = Platform()
    code = await check.check_subscription(
        _settings(**changes), command=["/bin/false"], transport=httpx.MockTransport(platform)
    )
    assert code is not Exit.OK and platform.requests == []


async def test_behind_a_proxy_the_cli_reaches_its_vendor_by_the_runner_s_loopback_and_holds_no_credential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    heads: list[str] = []

    async def egress(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        heads.append((await reader.readuntil(b"\r\n\r\n")).decode())
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        writer.close()

    async def tunnel(url: str, host: str) -> str:
        port = int(url.rsplit(":", 1)[1])
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode())
        await writer.drain()
        status = (await reader.readline()).decode()
        writer.close()
        return status.split()[1]

    server = await asyncio.start_server(egress, "127.0.0.1", 0)
    proxy = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    monkeypatch.setenv("HTTPS_PROXY", proxy)
    monkeypatch.setenv("TRANIBOR_EGRESS_AUTH", "run")
    try:
        async with vendor_tunnel(_settings(), SubscriptionProvider.ANTHROPIC) as given:
            assert set(given) >= {"HTTPS_PROXY"} and all("@" not in url for url in given.values())
            assert given["HTTPS_PROXY"] != proxy
            assert await tunnel(given["HTTPS_PROXY"], "api.anthropic.com") == "200"
            assert await tunnel(given["HTTPS_PROXY"], "example.com") == "403"
    finally:
        server.close()
    (head,) = heads
    assert head.startswith("CONNECT api.anthropic.com:443") and "proxy-authorization: basic" in head.lower()


async def test_a_warm_runner_given_a_check_makes_it_and_runs_no_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sandbox pool's assignment names no command: the run id says what it is."""
    from types import SimpleNamespace

    checked: list[str] = []

    class Server:
        key_line = "key"

        def __init__(self, port: int) -> None: ...
        async def start(self) -> None: ...
        async def close(self) -> None: ...
        async def wait(self) -> Any:
            return SimpleNamespace(env={}, run_id="check-c1", api_url=API, run_token=RUN_TOKEN)

    async def checks(settings: RunnerSettings) -> Exit:
        checked.append(settings.run_id)
        return Exit.OK

    monkeypatch.setattr(cli, "AssignmentServer", Server)
    monkeypatch.setattr(cli, "Runner", None)
    monkeypatch.setattr(cli, "check_subscription", checks)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    outcome, _ = await cli._serve_then_run(0, None)
    assert isinstance(outcome, RunOutcome) and outcome.exit_code is Exit.OK and checked == ["check-c1"]
