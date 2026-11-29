# SPDX-License-Identifier: Apache-2.0
"""Telling a gateway budget refusal from any other silent agent (S27-01, ADR 0047).

The run's virtual key is the hard cap: when it is spent, the gateway refuses every further model
call. The agent then either ends its turn with an error (a JSON-RPC error on `session/prompt`),
writes the provider's message to its error output, or relays it as text. Before this module the
runner reported all three as `agent_silencieux` or `invalid_result` — reasons the workflow
*retries*, with a fresh key at the full stage budget. A refusal is not a failure to retry: it is
the budget doing its job, and the stage stops with `reason="budget"`.

An agent that relays none of the three (opencode, finding #1742) is caught by asking the gateway
itself: `gateway_probe` (S65-35).

A run on its person's own subscription has no gateway (ADR 0227 §3, §8): what stops it is its vendor's CLI
signed out, or its person's plan at its usage limit, read here beside the gateway's words from the signatures
the S87-07 spike took from the pinned packages' source (`tests/fixtures/subscription/from_source.json`,
`SUBSCRIPTION_SIGNATURES`), and for a subscription run only. ACP's `auth_required` is read by the ACP client
(`AcpClient.auth_required`); the CLI's own words, "Please run /login", by `subscription_signed_out`; a
synthetic message that starts with one of the SDK's usage-limit prefixes, relayed as text or in the ACP error
the turn fails with, by `subscription_limit`. The run then ends `subscription_login_required` or
`subscription_limit` (`tranibor_core.subscription_stop`), which the interpreter sends to its person and never
retries (S87-23).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from tranibor_core.subscription_stop import SUBSCRIPTION_LIMIT, SUBSCRIPTION_LOGIN_REQUIRED

#: What the gateway says when a key, a team or a user is over its budget. LiteLLM raises
#: `BudgetExceededError` ("Budget has been exceeded! Current cost: …, Max budget: …") and its proxy
#: answers with the error type `budget_exceeded`. These are the gateway's words, not an agent's: a
#: business agent writing "the budget was exceeded" about an invoice must not stop its own run.
GATEWAY_SIGNATURES = re.compile(
    r"budget_exceeded|BudgetExceededError|ExceededBudget|budget has been exceeded",
    re.IGNORECASE,
)

#: The reason a stage result carries when the gateway refused its key for budget.
BUDGET_REASON = "budget"

#: What Claude Code says when it is signed out, in the result it fails a turn with ("Not logged in · Please
#: run /login", "Session expired. Please run /login to sign in again."): the CLI's words, not a model's.
SIGNED_OUT_MARKER = "Please run /login"
#: How the SDK's synthetic message starts when its person's plan is at its usage limit:
#: `USAGE_LIMIT_ERROR_PREFIXES` of `@anthropic-ai/claude-agent-sdk` 0.3.286, in its order, as the S87-07
#: fixture read them (`usage_limit.prefixes`; a test holds the two equal). The adapter reads them at the start
#: of the message only (`text.startsWith(prefix)`), and so does the runner.
USAGE_LIMIT_PREFIXES: tuple[str, ...] = (
    "You've hit your",
    "You've reached your",
    "You're out of usage credits",
    "Your org is out of usage · add funds to continue",
    "Your org is out of usage · contact your admin",
    "Your seat type doesn't include usage credits",
    "Your seat type doesn't include usage",
    "Your usage allocation has been disabled by your admin",
    "Your group's usage limit is set to $0",
    "Fable 5 requires usage credits",
    "You're out of extra usage",
    "Your seat type doesn't include extra usage",
)
#: What a client without typed failures (the runner) reads before the CLI's words in the ACP error a turn at
#: its limit fails with: `RequestError.internalError(data, result)` of `@agentclientprotocol/sdk`.
INTERNAL_ERROR_LEAD = "Internal error: "
#: The vendor CLI's words that stop a subscription run, by the reason they give it: anywhere in a line for a
#: sign-out (the adapter's own test is `result.includes`), at its start for a limit (`startsWith`), the SDK's
#: lead allowed. Read for a subscription run only: a gateway run's agent that writes them is doing business.
SUBSCRIPTION_SIGNATURES: Mapping[str, re.Pattern[str]] = MappingProxyType(
    {
        SUBSCRIPTION_LOGIN_REQUIRED: re.compile(re.escape(SIGNED_OUT_MARKER)),
        SUBSCRIPTION_LIMIT: re.compile(
            rf"\A(?:{re.escape(INTERNAL_ERROR_LEAD)})?(?:{'|'.join(map(re.escape, USAGE_LIMIT_PREFIXES))})"
        ),
    }
)

__all__ = [
    "BUDGET_REASON",
    "GATEWAY_SIGNATURES",
    "INTERNAL_ERROR_LEAD",
    "SIGNED_OUT_MARKER",
    "SUBSCRIPTION_LIMIT",
    "SUBSCRIPTION_LOGIN_REQUIRED",
    "SUBSCRIPTION_SIGNATURES",
    "USAGE_LIMIT_PREFIXES",
    "gateway_budget_refusal",
    "subscription_limit",
    "subscription_reason",
    "subscription_signed_out",
]


def gateway_budget_refusal(*sources: Iterable[str]) -> str | None:
    """The first line that carries a gateway budget refusal, or `None`.

    `sources` are the agent's prompt errors, its error output and the text it said — read in that
    order, the most reliable first.
    """
    for source in sources:
        for line in source:
            if line and GATEWAY_SIGNATURES.search(line):
                return line.strip()[:300]
    return None


def subscription_signed_out(*sources: Iterable[str]) -> str | None:
    """The first line where the vendor's CLI says it is signed out (`SIGNED_OUT_MARKER`), or `None`.

    `sources` are read as `gateway_budget_refusal` reads its own, the most reliable first. The caller reads
    them for a subscription run only: a gateway run's agent has no sign-in of its person to lose."""
    for source in sources:
        for line in source:
            if line and SIGNED_OUT_MARKER in line:
                return line.strip()[:300]
    return None


def subscription_reason(text: str) -> str | None:
    """The reason the vendor CLI's words give a subscription run (`SUBSCRIPTION_SIGNATURES`), or `None`. A
    message is read as the CLI wrote it: a limit's prefix stands at its very start."""
    return next((reason for reason, words in SUBSCRIPTION_SIGNATURES.items() if words.search(text)), None)


def subscription_limit(*sources: Iterable[str]) -> str | None:
    """The first message where the vendor's CLI says its person's plan is at its usage limit, without the
    SDK's lead, or `None`.

    `sources` are the messages of the ACP errors a turn failed with, then what the agent said last: the most
    reliable first. Each is read as the CLI wrote it, its prefix at its very start (a model's streamed text
    that mentions a limit rarely starts a chunk exactly there). The caller reads them for a subscription run
    only: a gateway run has no plan of its person's to reset."""
    signature = SUBSCRIPTION_SIGNATURES[SUBSCRIPTION_LIMIT]
    for source in sources:
        for message in source:
            if message and signature.match(message):
                return message.strip().removeprefix(INTERNAL_ERROR_LEAD)[:300]
    return None
