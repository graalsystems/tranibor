# SPDX-License-Identifier: Apache-2.0
"""`tranibor-runner check-subscription`: does the AI account a person lent still answer (S89-96, ADR 0306)?

The vendor's own CLI is started as a subscription run's is (ADR 0264 §4-5): an allowlisted environment, its
person's token by name, a configuration directory of the runner's, no gateway variable. It is given one fixed
sentence, the vendor's smallest model and no tool, in an empty directory. What it said is not kept: the runner
posts a verdict, and the windows of the plan the vendor told with its answer (ADR 0304).

Where the pod has an egress proxy, the CLI reaches its vendor through a tunnel of the runner's loopback, as an
agent in its own container does: the proxy's credentials stay with the runner.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import tempfile
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from tranibor_contracts import Permissions
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_core.account_check import (
    CHECK_MODELS,
    FAILED,
    LIMITED,
    OK,
    PROMPT_SECONDS,
    SIGNED_OUT,
    parse_check_run_id,
)
from tranibor_core.placement import PROVIDER_HOSTS
from tranibor_core.subscription_usage import PLAN_USAGE_EVENT
from tranibor_tools_mcp.client import RewritingClient

from .acp.client import AcpClient, AgentDidNotStartError, AgentProtocolError, PromptOutcome, started_session
from .backends.claude_code import CLAUDE_CODE_QUIET_ENV, CONFIG_DIR_VARIABLE, ClaudeCodeBackend
from .budget import subscription_limit, subscription_signed_out
from .config import RunnerSettings
from .egress import PROXY_VARIABLES, authenticate_proxy_env
from .exits import Exit
from .loopback.connect import ConnectProxy, upstream_proxy
from .serve_turn import ADAPTER, TurnAcpClient, cli_settings
from .subscription import (
    GATEWAY_VARIABLES,
    PLATFORM_PLACE,
    Scrubber,
    token_values,
    vendor_cli_base,
    vendor_environment,
)
from .subscription_meter import SubscriptionMeter

#: All the CLI is ever asked.
PROMPT = "Reply with the single word: ok"
#: The answer is one word, the model need not think about it, and nothing is remembered of it.
SHORT = {
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "64",
    "MAX_THINKING_TOKENS": "0",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
}


@dataclass(frozen=True, slots=True)
class _VendorOnly:
    """The network of a check: its vendor's hosts, and nothing else."""

    permissions: Permissions


async def _refuse(_: dict[str, Any]) -> tuple[bool, str]:
    return False, "an account check uses no tool"


def _refuse_write(_: str) -> tuple[bool, str]:
    return False, "an account check writes nothing"


async def _silent(_: str, __: dict[str, Any]) -> None:
    return None


@contextlib.asynccontextmanager
async def _tunnel(settings: RunnerSettings, provider: SubscriptionProvider) -> AsyncIterator[dict[str, str]]:
    """The proxy variables the CLI starts with, while the runner's loopback tunnel serves them; none where the
    pod has no egress proxy."""
    environ = {**os.environ, **authenticate_proxy_env(os.environ, settings.run_id, settings.run_token)}
    upstream = upstream_proxy(environ)
    if not upstream:
        yield {}
        return
    hosts = _VendorOnly(Permissions(allow_domains=list(PROVIDER_HOSTS[provider]), egress="listed"))
    proxy = ConnectProxy(hosts, _silent, upstream=upstream)
    server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)
    try:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        yield dict.fromkeys(PROXY_VARIABLES, url)
    finally:
        server.close()


def session_meta() -> dict[str, Any]:
    """A subscription run's, with no built-in tool: their descriptions are most of what a prompt costs."""
    asked = ClaudeCodeBackend().subscription_session_meta()["claudeCode"]
    return {"claudeCode": {**asked, "options": {"tools": []}}}


def judged(agent: AcpClient, outcome: PromptOutcome | None, failure: str = "") -> str:
    """The person's subscription first, as a turn's end is read (`serve_turn`), then anything else."""
    errors: Sequence[str] = outcome.error_messages if outcome else []
    said = [outcome.last_message, *outcome.said] if outcome else []
    if agent.auth_required or subscription_signed_out(agent.stderr_tail, errors, said, [failure]):
        return SIGNED_OUT
    if subscription_limit(errors, said, [failure]):
        return LIMITED
    if outcome is None or outcome.stop_reason != "end_turn":
        return FAILED
    return OK


async def ask_the_cli(
    settings: RunnerSettings, provider: SubscriptionProvider, command: list[str] | None = None
) -> tuple[str, dict[str, Any]]:
    """The verdict, and the plan's windows as the vendor told them last."""
    windows: dict[str, Any] = {}

    async def hear(event: str, payload: dict[str, Any]) -> None:
        if event == PLAN_USAGE_EVENT:
            windows.update(payload["windows"])

    with tempfile.TemporaryDirectory(prefix="tranibor-check-") as root:
        config, home, workspace = (Path(root) / name for name in ("config", "home", "workspace"))
        for path in (config, home, workspace):
            path.mkdir(mode=0o700)
        (config / "settings.json").write_text(
            json.dumps(cli_settings(CHECK_MODELS[provider.value])), encoding="utf-8"
        )
        async with _tunnel(settings, provider) as proxied:
            agent = TurnAcpClient(
                command or list(ADAPTER),
                cwd=str(workspace),
                env={
                    "HOME": str(home),
                    CONFIG_DIR_VARIABLE: str(config),
                    **CLAUDE_CODE_QUIET_ENV,
                    **SHORT,
                    **proxied,
                    **vendor_environment(provider),
                },
                on_permission=_refuse,
                write_guard=_refuse_write,
                unset=GATEWAY_VARIABLES,
                base=vendor_cli_base(),
                session_meta=session_meta(),
                on_extension=SubscriptionMeter(hear),
            )

            async def session(opened: AcpClient) -> None:
                await opened.new_session(str(workspace), [])

            try:
                async with started_session(agent, session) as running:
                    return judged(running, await running.prompt(PROMPT, timeout=PROMPT_SECONDS)), windows
            except (AgentDidNotStartError, AgentProtocolError) as failed:
                return judged(agent, None, str(failed)), windows


async def _pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def check_subscription(
    settings: RunnerSettings,
    *,
    command: list[str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Exit:
    """Ask, then say. `command` and `transport` are the tests' own."""
    provider = settings.run_provider
    if parse_check_run_id(settings.run_id) is None:
        return Exit.INPUT_NOT_FOUND
    if (
        settings.run_place != PLATFORM_PLACE
        or settings.run_credential is not RunCredential.SUBSCRIPTION
        or provider is None
        or provider.value not in CHECK_MODELS
    ):
        return Exit.SUBSCRIPTION_OFF_RUNNER
    verdict, windows = await ask_the_cli(settings, provider, command)
    async with RewritingClient(
        Scrubber(token_values(provider)).request,
        transport=transport,
        timeout=httpx.Timeout(30, connect=10),
        headers={"Authorization": f"Bearer {settings.run_token}"},
    ) as client:
        for attempt in range(3):
            with contextlib.suppress(httpx.HTTPError):
                answer = await client.post(
                    f"{settings.api_url.rstrip('/')}/account-checks/{settings.run_id}",
                    json={"verdict": verdict, "windows": windows},
                )
                if answer.status_code < 500:
                    return Exit.OK if answer.status_code < 400 else Exit.INPUT_NOT_FOUND
            await _pause(0.5 * (attempt + 1))
    return Exit.INPUT_NOT_FOUND


__all__ = ["PROMPT", "ask_the_cli", "check_subscription", "judged"]
