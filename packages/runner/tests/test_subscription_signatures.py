"""S89-23: the vendor CLI's words that stop a subscription run, read from the S89-07 fixture (ADR 0241 §8).

The spike read them from the pinned packages' source (`fixtures/subscription/from_source.json`): signed out,
Claude Code says "Please run /login" and its adapter answers ACP's `auth_required` (-32000); at its usage
limit, the SDK writes a synthetic assistant message that starts with one of twelve prefixes
(`USAGE_LIMIT_ERROR_PREFIXES`), which the adapter relays as text to a client without typed failures (the
runner) and then fails the turn with ACP's internal error, "Internal error: <the CLI's words>". Each maps to
its reason, `subscription_login_required` or `subscription_limit`, and a limit ends the run after one prompt,
with an exit code of its own. They are read for a subscription run only: a gateway run's business text that
mentions a limit, or even the CLI's own words, never stops it so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from tranibor_contracts import AgentRef, LaunchSpec, ModelRef, StageInput, StageStatus
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_runner.runner import Runner

from .conftest import FakeInternalClient, agent_script, valid_result

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "subscription" / "from_source.json").read_text(encoding="utf-8")
)
PREFIXES: list[str] = FIXTURE["usage_limit"]["prefixes"]
SIGNED_OUT = FIXTURE["signed_out"]
#: A synthetic usage-limit message as the CLI writes it: a prefix, then when the plan resets.
LIMIT = f"{PREFIXES[0]} limit · resets 3pm (Europe/Paris)"
#: What the pinned adapter fails the turn with, for a client without typed failures:
#: `RequestError.internalError(data, result)` of `@agentclientprotocol/sdk`.
INTERNAL_ERROR = "Internal error: "
#: Business text that mentions limits, as an agent may write about an invoice or an API.
BUSINESS = (
    "Checked the plan: the customer has hit their usage limit of 3 credit notes, and the API "
    "said you've reached your quota; the total now deducts them."
)


# ───────────────────────── each fixture maps to its reason ─────────────────────────


def test_the_signatures_are_the_fixtures() -> None:
    """The runner's signatures are the spike's, prefix for prefix, in the SDK's order: a prefix the fixture
    gains, or one the runner drops, turns this red."""
    from tranibor_runner.acp.protocol import AUTH_REQUIRED
    from tranibor_runner.budget import SIGNED_OUT_MARKER, USAGE_LIMIT_PREFIXES

    assert list(USAGE_LIMIT_PREFIXES) == PREFIXES and len(PREFIXES) == 12
    assert FIXTURE["usage_limit"]["category"] == "quota_exhausted"
    assert SIGNED_OUT["marker"] == SIGNED_OUT_MARKER
    assert SIGNED_OUT["acp_error_code"] == AUTH_REQUIRED


@pytest.mark.parametrize("prefix", PREFIXES)
def test_each_usage_limit_prefix_is_subscription_limit(prefix: str) -> None:
    """A synthetic message that starts with a prefix, and the ACP error that carries it, give
    `subscription_limit`; the line that said so is kept, without the error's lead."""
    from tranibor_runner.budget import SUBSCRIPTION_LIMIT, subscription_limit, subscription_reason

    said = f"{prefix} · resets 9am"
    assert subscription_reason(said) == SUBSCRIPTION_LIMIT == "subscription_limit"
    assert subscription_reason(INTERNAL_ERROR + said) == SUBSCRIPTION_LIMIT
    assert subscription_limit([INTERNAL_ERROR + said]) == said
    assert subscription_limit([], [f"{said}\n"]) == said
    assert subscription_limit([], [f" {said}"]) is None, "a message is read as the CLI wrote it"


@pytest.mark.parametrize("text", SIGNED_OUT["result_texts"])
def test_each_signed_out_text_is_subscription_login_required(text: str) -> None:
    from tranibor_runner.budget import SUBSCRIPTION_LOGIN_REQUIRED, subscription_limit, subscription_reason

    assert subscription_reason(text) == SUBSCRIPTION_LOGIN_REQUIRED == "subscription_login_required"
    assert subscription_reason(INTERNAL_ERROR + text) == SUBSCRIPTION_LOGIN_REQUIRED
    assert subscription_limit([text], [text]) is None, "a sign-out is no limit"


@pytest.mark.parametrize(
    "text",
    [
        BUSINESS,
        f"The CLI said: {LIMIT}",
        f"error: {PREFIXES[1]} limit",
        "You have hit your limit",  # not the SDK's words
        "Budget has been exceeded! Current cost: 3.2, Max budget: 3.0",
        "",
    ],
)
def test_a_limit_mentioned_anywhere_but_at_the_start_is_nothing(text: str) -> None:
    """The prefixes are read at the start of a message only, as the adapter reads them
    (`text.startsWith(prefix)`): a limit mentioned in a sentence is business, not the CLI's."""
    from tranibor_runner.budget import subscription_limit, subscription_reason

    assert subscription_reason(text) is None
    assert subscription_limit([text], [text]) is None


# ───────────────────────── a run at its limit ─────────────────────────


def _claude_code(stage_input: StageInput, prompts: Path) -> StageInput:
    """The step on Claude Code (the fake ACP agent speaks for it), on a gateway alias of a Claude model."""
    stage = stage_input.model_copy(deep=True)
    stage.agent = AgentRef(
        backend="claude-code", launch=LaunchSpec(command=list(stage_input.agent.launch.command))
    )
    stage.model = ModelRef(
        litellm_model="platform/standard",
        base_url="http://litellm:4000",
        api_format="anthropic",
        provider_model="anthropic/claude-sonnet-4-5-20250929",
    )
    stage.agent.launch.env["FAKE_AGENT_PROMPTS"] = str(prompts)
    return stage


def _subscription(settings: Any) -> Any:
    return settings.model_copy(
        update={
            "run_credential": RunCredential.SUBSCRIPTION,
            "run_provider": SubscriptionProvider.ANTHROPIC,
            "run_place": "outpost:op-1",
        }
    )


def _prompts(path: Path) -> list[str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


async def _execute(
    stage: StageInput, settings: Any, script: dict[str, Any]
) -> tuple[Any, FakeInternalClient]:
    agent_script(script, stage, settings.workspace)
    client = FakeInternalClient(stage)
    runner = Runner(settings, client)  # type: ignore[arg-type]
    # A gateway run's turn that ends in an error asks the gateway once (S65-35): it serves the key here.
    runner.model_transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    outcome = await runner.execute(stage, client)  # type: ignore[arg-type]
    return outcome, client


#: Each way the CLI's words reach the runner: the synthetic message relayed as text, the ACP error the turn
#: fails with (with the SDK's lead, or bare), and both, which is what the pinned adapter sends the runner.
AT_ITS_LIMIT: dict[str, dict[str, Any]] = {
    "said": {"turns": [{"messages": ["Reading the spec.", LIMIT]}]},
    "error": {"turns": [{"error": INTERNAL_ERROR + LIMIT}]},
    "bare-error": {"turns": [{"error": LIMIT}]},
    "both": {"turns": [{"messages": [LIMIT], "error": INTERNAL_ERROR + LIMIT}]},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("signal", sorted(AT_ITS_LIMIT))
async def test_a_subscription_run_at_its_limit_ends_subscription_limit(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, signal: str
) -> None:
    """At its limit, the run ends after one prompt (no repair, no DoD round, no reminder: each would meet the
    same limit), with the reason that sends it to its person and an exit code of its own; its result keeps
    the CLI's words, which say when the plan resets."""
    prompts = tmp_path / "prompts.json"
    stage = _claude_code(stage_input, prompts)

    outcome, client = await _execute(stage, _subscription(runner_settings), AT_ITS_LIMIT[signal])

    [result] = client.results
    assert (result.status, result.reason) == (StageStatus.FAILED, "subscription_limit"), result.summary
    assert outcome.exit_code.name == "SUBSCRIPTION_LIMIT" and int(outcome.exit_code) == 77, outcome.detail
    assert LIMIT in result.summary and INTERNAL_ERROR not in result.summary
    assert result.diagnostics.agent_exit == "limit"
    assert len(_prompts(prompts)) == 1, "never asked again"


@pytest.mark.asyncio
async def test_a_subscription_run_that_mentions_a_limit_goes_on(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path
) -> None:
    """A subscription run whose agent writes about a limit, in its own words, is not at its limit."""
    stage = _claude_code(stage_input, tmp_path / "prompts.json")

    outcome, client = await _execute(
        stage,
        _subscription(runner_settings),
        {"turns": [{"messages": [BUSINESS], "result": valid_result()}]},
    )

    [result] = client.results
    assert (result.status, outcome.exit_code.name) == (StageStatus.DONE, "OK"), result.summary


# ───────────────────────── a gateway run ignores them ─────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "script",
    [
        {
            "turns": [
                {
                    "messages": [LIMIT.replace(" limit ·", " monthly invoice limit ·")],
                    "result": valid_result(),
                }
            ]
        },
        {"turns": [{"messages": [BUSINESS], "result": valid_result()}]},
    ],
    ids=["a-prefix-in-business-text", "business-text"],
)
async def test_a_gateway_run_s_business_text_never_stops_it(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, script: dict[str, Any]
) -> None:
    """A gateway run's agent that writes about limits, even in the CLI's own words at the start of a message,
    finishes as it would have: the signatures are read for a subscription run only (ADR 0241 §8)."""
    stage = _claude_code(stage_input, tmp_path / "prompts.json")

    outcome, client = await _execute(stage, runner_settings, script)

    [result] = client.results
    assert (result.status, outcome.exit_code.name) == (StageStatus.DONE, "OK"), result.summary


@pytest.mark.asyncio
@pytest.mark.parametrize("signal", sorted(AT_ITS_LIMIT))
async def test_a_gateway_run_never_ends_subscription_limit(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, signal: str
) -> None:
    """A gateway run that meets the CLI's very words keeps its own reasons: it has no plan of its person's to
    reset, and nothing sends a person to a runner it does not use."""
    stage = _claude_code(stage_input, tmp_path / "prompts.json")

    outcome, client = await _execute(stage, runner_settings, AT_ITS_LIMIT[signal])

    [result] = client.results
    assert result.reason != "subscription_limit", result.summary
    assert outcome.exit_code.name != "SUBSCRIPTION_LIMIT"
