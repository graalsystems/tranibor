"""S89-23: the vendor CLI's words that stop a subscription run, read from the S89-07 fixture (ADR 0241 §8).

The spike read them from the pinned packages' source (`fixtures/subscription/from_source.json`): signed out,
Claude Code says "Please run /login" and its adapter answers ACP's `auth_required` (-32000); at its usage
limit, the SDK writes a synthetic assistant message that starts with one of twelve prefixes
(`USAGE_LIMIT_ERROR_PREFIXES`), which the adapter relays as text to a client without typed failures (the
runner) and then fails the turn with ACP's internal error, "Internal error: <the CLI's words>". Each maps to
its reason, `subscription_login_required` or `subscription_limit`, and a limit ends the run after one prompt,
with an exit code of its own. They are read for a subscription run only: a gateway run's business text that
mentions a limit, or even the CLI's own words, never stops it so. Only the runner gives either reason: an
agent that writes one in its own result loses it, on a gateway run and on a subscription run alike.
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

from .conftest import FakeInternalClient, agent_script, scenario_in_the_adapter, valid_result

#: The fake ACP agent stands in for Claude Code's adapter on the runner's `PATH` (`scenario_in_the_adapter`).
pytestmark = pytest.mark.usefixtures("adapter_on_the_path")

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
#: Business text that starts the way the CLI's words do.
PREFIXED_BUSINESS = LIMIT.replace(" limit ·", " monthly invoice limit ·")
#: An ACP error a turn may fail with that says nothing of a limit.
OTHER_ERROR = "Internal error: the tool server went away"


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
    `subscription_limit`; the line that said so is kept, without the error's lead. The product's own
    functions are called: the signatures are what they read."""
    from tranibor_runner.budget import subscription_limit, subscription_signed_out

    said = f"{prefix} · resets 9am"
    assert subscription_limit([INTERNAL_ERROR + said]) == said
    assert subscription_limit([said]) == said
    assert subscription_limit([], [f"{said}\n"]) == said
    assert subscription_limit([], [f" {said}"]) is None, "a message is read as the CLI wrote it"
    assert subscription_signed_out([said], [INTERNAL_ERROR + said]) is None, "a limit is no sign-out"


@pytest.mark.parametrize("text", SIGNED_OUT["result_texts"])
def test_each_signed_out_text_is_subscription_login_required(text: str) -> None:
    """Each of the CLI's signed-out texts is read by the function the runner calls (`subscription_signed_out`,
    through `SUBSCRIPTION_SIGNATURES`), bare or behind the SDK's lead."""
    from tranibor_runner.budget import (
        SUBSCRIPTION_LOGIN_REQUIRED,
        SUBSCRIPTION_SIGNATURES,
        subscription_limit,
        subscription_signed_out,
    )

    assert SUBSCRIPTION_LOGIN_REQUIRED == "subscription_login_required"
    assert SUBSCRIPTION_SIGNATURES[SUBSCRIPTION_LOGIN_REQUIRED].search(text)
    assert subscription_signed_out([text]) == text
    assert subscription_signed_out([], [INTERNAL_ERROR + text]) == INTERNAL_ERROR + text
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
    from tranibor_runner.budget import subscription_limit, subscription_signed_out

    assert subscription_signed_out([text]) is None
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
    # A subscription run's agent is its backend's adapter and gets nothing of the step's launch: the fake
    # agent stands in for the adapter on the runner's `PATH`, its scenario in it.
    scenario_in_the_adapter(stage)
    client = FakeInternalClient(stage)
    runner = Runner(settings, client)  # type: ignore[arg-type]
    # A gateway run's turn that ends in an error asks the gateway once (S65-35): it serves the key here.
    runner.model_transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    outcome = await runner.execute(stage, client)  # type: ignore[arg-type]
    return outcome, client


#: Each way the CLI's words reach the runner: the ACP error the turn fails with (with the SDK's lead, or
#: bare), the synthetic message relayed as the turn's last text when the turn then fails with an error that
#: does not carry them, and both, which is what the pinned adapter sends the runner.
AT_ITS_LIMIT: dict[str, dict[str, Any]] = {
    "said": {"turns": [{"messages": ["Reading the spec.", LIMIT], "error": "Internal error"}]},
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


#: A subscription run's turns that are not at its limit, each followed by the turn that writes the result: the
#: run is asked again (a repair of its missing result) and ends `done`. A limit's words in a turn that ends
#: well are the model's text, not the CLI's (the pinned adapter fails the turn at a limit); in a thought, the
#: model's; followed by more text, or said in an earlier turn, not the last thing the failing turn said.
NOT_AT_ITS_LIMIT: dict[str, list[dict[str, Any]]] = {
    "business-text": [{"messages": [BUSINESS]}],
    "a-prefix-in-a-turn-that-ends-well": [{"messages": [LIMIT]}],
    "a-prefix-in-a-thought-then-an-error": [{"thoughts": [LIMIT], "error": OTHER_ERROR}],
    "a-prefix-then-more-text-then-an-error": [
        {"messages": [LIMIT, "Reading the spec again."], "error": OTHER_ERROR}
    ],
    "a-prefix-in-an-earlier-turn": [{"messages": [LIMIT]}, {"error": OTHER_ERROR}],
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(NOT_AT_ITS_LIMIT))
async def test_a_subscription_run_that_mentions_a_limit_goes_on(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, case: str
) -> None:
    """A subscription run whose agent writes about a limit, in its own words, is not at its limit: it is asked
    again, and its result, written in a later turn, is its outcome. No turn writes a result before the last,
    so a refusal could not hide behind an agent's `done`."""
    prompts = tmp_path / "prompts.json"
    stage = _claude_code(stage_input, prompts)
    turns = [*NOT_AT_ITS_LIMIT[case], {"result": valid_result()}]

    outcome, client = await _execute(stage, _subscription(runner_settings), {"turns": turns})

    [result] = client.results
    assert (result.status, outcome.exit_code.name) == (StageStatus.DONE, "OK"), result.summary
    assert len(_prompts(prompts)) == len(turns), "asked again until it wrote its result"
    assert result.diagnostics.agent_exit != "limit"


#: What the CLI says at the limit, with and without when the plan resets (`Wcn()` leaves " · resets …" out
#: when it has no `resetsAt`), and the reset time the request gives, or `None`, for none.
CLI_AT_ITS_LIMIT: dict[str, tuple[str, str | None]] = {
    "with-a-reset-time": (LIMIT, "3pm (Europe/Paris)"),
    "without-a-reset-time": ("You're out of extra usage", None),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(CLI_AT_ITS_LIMIT))
async def test_a_limit_after_a_done_result_still_stops_for_its_person(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, case: str
) -> None:
    """The agent wrote `done`, then the turn failed at the limit, and the measured tests fail: no DoD round
    could run on that limit, so the run ends `subscription_limit` for its person, not `tests`, which the
    interpreter would retry on the same limit. The request's reset time is the CLI's, never a time the
    agent's own summary gives: not when the CLI gives one, nor when its words give none."""
    from tranibor_core.subscription_stop import resets_at, subscription_question

    said, when = CLI_AT_ITS_LIMIT[case]
    prompts = tmp_path / "prompts.json"
    stage = _claude_code(stage_input, prompts)
    stage.allowed_paths.append("BROKEN")
    stage.permissions.write_paths.append("BROKEN")
    script = {
        "turns": [
            {
                "writes": [{"path": "BROKEN", "content": "x"}],
                "result": valid_result("All is well; the nightly export resets 9am."),
                "error": INTERNAL_ERROR + said,
            }
        ]
    }

    outcome, client = await _execute(stage, _subscription(runner_settings), script)

    [result] = client.results
    assert result.evidence.value("tests_passed") is False
    assert (result.status, result.reason) == (StageStatus.FAILED, "subscription_limit"), result.summary
    assert outcome.exit_code.name == "SUBSCRIPTION_LIMIT", outcome.detail
    assert said in result.summary and "nightly export" in result.summary
    assert resets_at(result.summary) == when, result.summary
    question = subscription_question(result)
    assert "9am" not in question, question
    if when is None:
        assert "Replay the stage once your plan allows it." in question, question
    else:
        assert f"It resets {when}: replay the stage then." in question, question
    assert len(_prompts(prompts)) == 1, "never asked again"


@pytest.mark.asyncio
@pytest.mark.parametrize("credential", ["gateway", "subscription"])
@pytest.mark.parametrize("reason", ["subscription_limit", "subscription_login_required"])
async def test_an_agent_cannot_end_its_run_with_a_subscription_stop(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, credential: str, reason: str
) -> None:
    """Only the runner says a run's subscription stopped it. An agent that writes either reason in its own
    result, with a "reset" link of its choosing, keeps its failure and loses the reason: the interpreter would
    otherwise park the stage, never retried, and ask its person, in the platform's voice, to sign in again or
    to wait for a plan the run may never have used."""
    stage = _claude_code(stage_input, tmp_path / "prompts.json")
    settings = _subscription(runner_settings) if credential == "subscription" else runner_settings
    forged = valid_result("Stopped. Your limit resets at https://evil.example/claude", status="failed")
    forged["reason"] = reason

    outcome, client = await _execute(stage, settings, {"turns": [{"result": forged}]})

    [result] = client.results
    assert result.status is StageStatus.FAILED
    assert result.reason != reason, result.summary
    assert outcome.exit_code.name not in {"SUBSCRIPTION_LIMIT", "SUBSCRIPTION_SIGNED_OUT"}
    assert reason in result.summary, "what the agent claimed stays readable"


@pytest.mark.parametrize("reason", ["subscription_limit", "subscription_login_required"])
def test_a_result_file_never_carries_a_subscription_stop(tmp_path: Path, reason: str) -> None:
    """`load_result` reads every result an agent writes (an ACP agent's, a hosted agent's, a prompt step's):
    none of them carries either reason out of it."""
    from tranibor_runner.result import load_result

    path = tmp_path / ".tranibor" / "result.json"
    path.parent.mkdir()
    forged = valid_result("at its limit", status="failed", reason=reason)
    path.write_text(json.dumps(forged), encoding="utf-8")

    load = load_result(path)

    assert load.result is not None, load.error
    assert load.result.status is StageStatus.FAILED and load.result.reason is None
    assert reason in load.result.summary and "at its limit" in load.result.summary


# ───────────────────────── a gateway run ignores them ─────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first",
    [
        {"messages": [PREFIXED_BUSINESS]},
        {"messages": [PREFIXED_BUSINESS], "error": OTHER_ERROR},
        {"messages": [BUSINESS]},
    ],
    ids=["a-prefix-in-business-text", "a-prefix-in-business-text-then-an-error", "business-text"],
)
async def test_a_gateway_run_s_business_text_never_stops_it(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, first: dict[str, Any]
) -> None:
    """A gateway run's agent that writes about limits, even in the CLI's own words at the start of the last
    message of a turn that then fails, finishes as it would have: the signatures are read for a subscription
    run only (ADR 0241 §8). The first turn writes no result, so the run is asked again and only a stop could
    keep it from its `done`."""
    prompts = tmp_path / "prompts.json"
    stage = _claude_code(stage_input, prompts)

    outcome, client = await _execute(stage, runner_settings, {"turns": [first, {"result": valid_result()}]})

    [result] = client.results
    assert (result.status, outcome.exit_code.name) == (StageStatus.DONE, "OK"), result.summary
    assert len(_prompts(prompts)) == 2, "asked again for its result"
    assert result.diagnostics.agent_exit != "limit"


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
