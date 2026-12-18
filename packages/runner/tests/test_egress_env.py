"""The run's credentials at the egress proxy (ADR 0070)."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
import pytest
from tranibor_runner.client import InternalApiError
from tranibor_runner.egress import authenticate_proxy_env

PROXY = "http://choregos-egress.choregos.svc:3128"
RUN = "billing-123-t-implement-1"


def _token() -> str:
    return "a.b-c_d/e+f=" + os.urandom(4).hex()  # built at run time; carries characters a URL must quote


def _env(**extra: str) -> dict[str, str]:
    return {
        "TRANIBOR_EGRESS_AUTH": "run",
        "HTTP_PROXY": PROXY,
        "HTTPS_PROXY": PROXY,
        "http_proxy": PROXY,
        "https_proxy": PROXY,
        "NO_PROXY": "localhost,.svc",
        **extra,
    }


def test_credentials_are_added_to_the_four_variables_and_the_token_is_quoted() -> None:
    token = _token()
    changes = authenticate_proxy_env(_env(), RUN, token)
    assert set(changes) == {"HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"}
    for value in changes.values():
        parts = urlsplit(value)
        assert (parts.username, parts.hostname, parts.port) == (RUN, "choregos-egress.choregos.svc", 3128)
        assert parts.password == quote(token, safe="")
    assert "NO_PROXY" not in changes


@pytest.mark.parametrize("auth", [None, "", "other"])
def test_nothing_changes_unless_the_deployment_asks_for_run_credentials(auth: str | None) -> None:
    env = _env()
    if auth is None:
        del env["TRANIBOR_EGRESS_AUTH"]
    else:
        env["TRANIBOR_EGRESS_AUTH"] = auth
    assert authenticate_proxy_env(env, RUN, _token()) == {}


def test_nothing_changes_without_a_token_or_a_run_id() -> None:
    assert authenticate_proxy_env(_env(), RUN, "") == {}
    assert authenticate_proxy_env(_env(), "", _token()) == {}


def test_a_proxy_that_already_carries_credentials_is_left_alone() -> None:
    mine = "http://operator:secret@proxy.example:3128"
    changes = authenticate_proxy_env(_env(HTTPS_PROXY=mine, https_proxy=mine), RUN, _token())
    assert set(changes) == {"HTTP_PROXY", "http_proxy"}


def test_unset_variables_are_not_invented() -> None:
    changes = authenticate_proxy_env({"TRANIBOR_EGRESS_AUTH": "run", "HTTPS_PROXY": PROXY}, RUN, _token())
    assert set(changes) == {"HTTPS_PROXY"}


def test_the_runner_applies_them_before_anything_else_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """`Runner.run` updates the process environment first, so git, pip and the agent inherit it."""
    import asyncio

    from tranibor_runner.config import RunnerSettings
    from tranibor_runner.runner import Runner

    token = _token()
    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    settings = RunnerSettings(run_id=RUN, run_token=token, api_url="http://api.invalid")

    egress = "egress." + _token()

    class Dead:
        async def fetch_egress_token(self) -> str:
            return egress

        async def fetch_input(self) -> object:
            raise RuntimeError("stop here")

        async def aclose(self) -> None:
            return None

    asyncio.run(Runner(settings, Dead()).run())  # type: ignore[arg-type]
    assert urlsplit(os.environ["HTTPS_PROXY"]).username == RUN
    # ADR 0115: the egress token, never the run token, since the agent inherits these variables.
    assert urlsplit(os.environ["https_proxy"]).password == quote(egress, safe="")
    assert quote(token, safe="") not in os.environ["https_proxy"]
    assert os.environ["NO_PROXY"] == "localhost,.svc"


# ───────────────────────── what the agent inherits (ADR 0115) ─────────────────────────


async def _run_with_proxy(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any, egress_token: Any
) -> tuple[str, Any]:
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient, agent_script, valid_result

    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    runner_settings.run_token = "the-run-token-" + os.urandom(4).hex()
    agent_script({"turns": [{"result": valid_result()}]}, stage_input, runner_settings.workspace)
    client = FakeInternalClient(stage_input)
    client.egress_token = egress_token
    await Runner(runner_settings, client).run()  # type: ignore[arg-type]
    return os.environ["HTTPS_PROXY"], client


async def test_the_agent_inherits_the_egress_token_never_the_run_token(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    proxy, client = await _run_with_proxy(
        monkeypatch, stage_input, runner_settings, "egress-" + os.urandom(4).hex()
    )
    parts = urlsplit(proxy)
    assert parts.password == client.egress_token
    assert runner_settings.run_token not in proxy
    assert client.egress_token_calls == 1


async def test_an_api_without_egress_tokens_keeps_the_run_token(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    from tranibor_runner.client import InternalApiError

    proxy, _ = await _run_with_proxy(
        monkeypatch, stage_input, runner_settings, InternalApiError(404, "Not Found")
    )
    assert urlsplit(proxy).password == quote(runner_settings.run_token, safe="")


async def test_without_proxy_authentication_no_egress_token_is_asked(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    monkeypatch.setenv("TRANIBOR_EGRESS_AUTH", "")
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient, agent_script, valid_result

    agent_script({"turns": [{"result": valid_result()}]}, stage_input, runner_settings.workspace)
    client = FakeInternalClient(stage_input)
    await Runner(runner_settings, client).run()  # type: ignore[arg-type]
    assert client.egress_token_calls == 0


async def test_a_closed_run_refused_its_egress_token_ends_cleanly(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    """ADR 0143: once a run is closed — its result recorded, or the platform no longer waiting — the
    API refuses it everything, its egress token first since that is the runner's first call. A pod
    that starts late has nothing to do: it ends with 0, as it does when its input is refused, and
    reads neither its input nor anything else."""
    from tranibor_runner.client import InternalApiError
    from tranibor_runner.exits import Exit
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient

    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    client = FakeInternalClient(stage_input)
    client.egress_token = InternalApiError(409, '{"title":"Run closed","status":409,"code":"run_closed"}')

    async def never() -> Any:
        raise AssertionError("a closed run's input is not asked for")

    monkeypatch.setattr(client, "fetch_input", never)
    outcome = await Runner(runner_settings, client).run()  # type: ignore[arg-type]

    assert (outcome.exit_code, outcome.result) == (Exit.OK, None)
    assert client.egress_token_calls == 1 and client.results == [] and client.events == []
    assert urlsplit(os.environ["HTTPS_PROXY"]).password is None, "no credential reached the proxy variables"


async def test_another_refusal_of_the_egress_token_is_still_a_failure(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    from tranibor_runner.client import InternalApiError
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient

    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    client = FakeInternalClient(stage_input)
    client.egress_token = InternalApiError(403, "not this run's")
    with pytest.raises(InternalApiError):
        await Runner(runner_settings, client).run()  # type: ignore[arg-type]


async def test_an_input_this_runner_cannot_read_is_said_as_such(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    """A job image built FROM an older runner read `"scripts": null` as a key it does not know and exited
    `INPUT_NOT_FOUND`, "StageInput not found": the cause was lost with the pod (#1431)."""
    from tranibor_contracts import StageInput
    from tranibor_runner.exits import Exit
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient

    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    client = FakeInternalClient(stage_input)

    async def newer() -> Any:
        return StageInput.model_validate(
            {**stage_input.model_dump(mode="json", by_alias=True), "added": None}
        )

    monkeypatch.setattr(client, "fetch_input", newer)
    outcome = await Runner(runner_settings, client).run()  # type: ignore[arg-type]

    assert outcome.exit_code is Exit.INPUT_INVALID and int(Exit.INPUT_INVALID) == 11
    assert "older than the API" in outcome.detail and "added" in outcome.detail
    assert client.results == []


@pytest.mark.parametrize(
    "unanswered",
    [
        InternalApiError(500, "the database system is shutting down"),
        httpx.ConnectError("connection refused"),
    ],
    ids=["5xx", "unreachable"],
)
async def test_a_platform_that_never_answers_the_egress_token_is_a_platform_error(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any, unanswered: Any
) -> None:
    """#3233: the platform's database restarted, the API answered 500 to the egress token through every try
    of the client. The agent never started: the runner exits `PLATFORM_UNAVAILABLE`, which the orchestrator
    does not count as an attempt of the step, and posts nothing (the API could not take it)."""
    from tranibor_runner.exits import Exit
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient

    for name, value in _env().items():
        monkeypatch.setenv(name, value)
    client = FakeInternalClient(stage_input)
    client.egress_token = unanswered
    outcome = await Runner(runner_settings, client).run()  # type: ignore[arg-type]

    assert outcome.exit_code is Exit.PLATFORM_UNAVAILABLE and outcome.result is None
    assert "the egress token" in outcome.detail
    assert client.results == [] and client.events == []


async def test_a_platform_that_never_answers_the_input_is_a_platform_error(
    monkeypatch: pytest.MonkeyPatch, stage_input: Any, runner_settings: Any
) -> None:
    """The step's input answered 503 through every try: a platform error, not `INPUT_NOT_FOUND`."""
    from tranibor_runner.client import InternalApiError
    from tranibor_runner.exits import Exit
    from tranibor_runner.runner import Runner

    from .conftest import FakeInternalClient

    monkeypatch.setenv("TRANIBOR_EGRESS_AUTH", "")
    client = FakeInternalClient(stage_input)

    async def restarting() -> Any:
        raise InternalApiError(503, "the API is restarting")

    monkeypatch.setattr(client, "fetch_input", restarting)
    outcome = await Runner(runner_settings, client).run()  # type: ignore[arg-type]
    assert outcome.exit_code is Exit.PLATFORM_UNAVAILABLE and "the step's input" in outcome.detail


def test_the_runner_s_client_waits_a_restart_out() -> None:
    """The runner's one client tries its start-up calls again for about a minute (#3233)."""
    from tranibor_runner.client import RETRY_DELAYS
    from tranibor_runner.config import RunnerSettings
    from tranibor_runner.subscription import platform_client

    client = platform_client(RunnerSettings(api_url="http://api", run_id="r-1", run_token="tok"), None)
    assert client.retry_delays == RETRY_DELAYS
