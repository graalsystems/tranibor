"""A call the runner may repeat is tried again while the internal API answers 5xx, or nothing (#3233).

Production, 0.32.9: the platform's database restarted during a run's start-up, `POST …/egress-token`
answered 500 once, and the run failed, counted as one of its step's attempts. One rerun later the same
step succeeded. The client now tries such a call again, a few times over about a minute."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from tranibor_contracts import StageResult, StageStatus
from tranibor_tools_mcp.client import (
    DELIVERY_RETRY_DELAYS,
    RETRY_DELAYS,
    InternalApiError,
    InternalClient,
    platform_unavailable,
)

#: No real pause in a test: the delays are counted, not slept.
NO_PAUSE = (0.0,) * len(RETRY_DELAYS)


def _client(
    answers: list[int | Exception], calls: list[str], *, delivery: tuple[float, ...] = ()
) -> InternalClient:
    """A client whose API gives each of `answers` in turn (a status, or an error), the last repeated."""

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        given = answers[min(len(calls), len(answers)) - 1]
        if isinstance(given, Exception):
            raise given
        body = (
            {"token": "egress-1", "accepted": 1, "id": "f-1", "status": "recorded"}
            if given < 400
            else {"detail": "no"}
        )
        return httpx.Response(
            given, content=json.dumps(body).encode(), headers={"content-type": "application/json"}
        )

    return InternalClient(
        "http://api/internal",
        "r-1",
        "tok",
        transport=httpx.MockTransport(answer),
        retry_delays=NO_PAUSE,
        delivery_retry_delays=delivery,
    )


def test_five_tries_over_about_a_minute() -> None:
    """The bound the issue asks for: a database restart is waited out, a platform that stays down is not."""
    assert len(RETRY_DELAYS) + 1 == 5
    assert 30 <= sum(RETRY_DELAYS) <= 60
    assert list(RETRY_DELAYS) == sorted(RETRY_DELAYS), "a backoff, not a hammering"


@pytest.mark.parametrize(
    "transient",
    [500, 502, 503, 504, httpx.ConnectError("connection refused"), httpx.ReadTimeout("no answer")],
    ids=["500", "502", "503", "504", "refused", "timeout"],
)
async def test_the_egress_token_survives_a_transient_platform_error(transient: int | Exception) -> None:
    calls: list[str] = []
    async with _client([transient, transient, 200], calls) as client:
        assert await client.fetch_egress_token() == "egress-1"
    assert calls == ["POST /internal/runs/r-1/egress-token"] * 3


@pytest.mark.parametrize(
    ("call", "path"),
    [
        (lambda c: c.fetch_input(), "GET /internal/runs/r-1/input"),
        (lambda c: c.fetch_ticket(), "GET /internal/runs/r-1/ticket"),
        (lambda c: c.fetch_git_token(), "POST /internal/runs/r-1/git-token"),
        (lambda c: c.fetch_skills(), "GET /internal/runs/r-1/skills"),
    ],
    ids=["input", "ticket", "git-token", "skills"],
)
async def test_every_call_that_can_be_repeated_is_tried_again(
    call: Callable[[InternalClient], object], path: str
) -> None:
    calls: list[str] = []
    async with _client([503, 500, 500, 500, 500], calls) as client:
        with pytest.raises(InternalApiError) as raised:
            await call(client)  # type: ignore[misc]
    assert raised.value.status_code == 500 and platform_unavailable(raised.value)
    assert calls == [path] * 5, "five tries, then the platform's last answer"


async def test_a_refusal_is_not_tried_again() -> None:
    """A 4xx is the API's answer, not its absence: a closed run (409) ends the runner cleanly at once."""
    calls: list[str] = []
    async with _client([409], calls) as client:
        with pytest.raises(InternalApiError) as raised:
            await client.fetch_egress_token()
    assert raised.value.status_code == 409 and not platform_unavailable(raised.value)
    assert len(calls) == 1


async def test_a_call_with_an_effect_is_not_tried_again() -> None:
    """A finding reported twice would be two findings: the platform's error is the caller's to handle."""
    from tranibor_contracts import Finding

    calls: list[str] = []
    finding = Finding.model_validate(
        {"title": "a bug", "type": "bug", "severity": "low", "evidence": "seen in the logs"}
    )
    async with _client([500], calls) as client:
        with pytest.raises(InternalApiError):
            await client.report_finding(finding)
        with pytest.raises(InternalApiError):
            await client.post_result(StageResult(status=StageStatus.DONE, summary="done"))
    assert len(calls) == 2, "one try each"


async def test_the_journal_and_the_sidecar_s_client_try_once() -> None:
    """A lost batch of the journal never holds the agent up; the tool sidecar's client, built without delays,
    leaves the retry to its bridge's script (a 503)."""
    calls: list[str] = []
    async with _client([500], calls) as client:
        with pytest.raises(InternalApiError):
            await client.post_events([{"seq": 1, "type": "run.started", "payload": {}}])
    assert len(calls) == 1
    sidecar_calls: list[str] = []
    sidecar = _client([500], sidecar_calls)
    sidecar.retry_delays = InternalClient("http://api/internal", "r-1", "tok").retry_delays
    async with sidecar:
        with pytest.raises(InternalApiError):
            await sidecar.fetch_input()
    assert sidecar.retry_delays == () and len(sidecar_calls) == 1


async def test_a_connection_that_never_comes_back_raises_its_own_error() -> None:
    calls: list[str] = []
    async with _client([httpx.ConnectError("refused")], calls) as client:
        with pytest.raises(httpx.ConnectError) as raised:
            await client.fetch_egress_token()
    assert len(calls) == 5 and platform_unavailable(raised.value)


#: No real pause either for the delivery schedule.
NO_DELIVERY_PAUSE = (0.0,) * len(DELIVERY_RETRY_DELAYS)
_RESULT = StageResult(status=StageStatus.DONE, summary="done")
_BATCH = [{"seq": 1, "type": "run.result", "payload": {}}]


def test_the_delivery_schedule_covers_a_rolling_update_without_hammering() -> None:
    assert len(DELIVERY_RETRY_DELAYS) + 1 == 9
    assert 120 <= sum(DELIVERY_RETRY_DELAYS) <= 180
    assert list(DELIVERY_RETRY_DELAYS) == sorted(DELIVERY_RETRY_DELAYS)
    assert sum(DELIVERY_RETRY_DELAYS) > sum(RETRY_DELAYS), "longer than the start-up calls' window"


@pytest.mark.parametrize(
    "transient",
    [503, 500, httpx.ConnectError("connection refused"), httpx.ReadTimeout("no answer")],
    ids=["503", "500", "refused", "timeout"],
)
async def test_the_result_is_posted_again_until_the_api_answers(transient: int | Exception) -> None:
    calls: list[str] = []
    async with _client([transient, transient, transient, 200], calls, delivery=NO_DELIVERY_PAUSE) as client:
        answer = await client.post_result(_RESULT)
    assert answer["status"] == "recorded"
    assert calls == ["POST /internal/runs/r-1/result"] * 4


async def test_the_result_gives_up_after_the_whole_window() -> None:
    calls: list[str] = []
    async with _client([503], calls, delivery=NO_DELIVERY_PAUSE) as client:
        with pytest.raises(InternalApiError) as raised:
            await client.post_result(_RESULT)
    assert raised.value.status_code == 503
    assert len(calls) == len(DELIVERY_RETRY_DELAYS) + 1


@pytest.mark.parametrize("refusal", [409, 422, 401, 403, 404], ids=str)
async def test_a_refused_result_is_not_posted_again(refusal: int) -> None:
    calls: list[str] = []
    async with _client([refusal], calls, delivery=NO_DELIVERY_PAUSE) as client:
        with pytest.raises(InternalApiError) as raised:
            await client.post_result(_RESULT)
    assert raised.value.status_code == refusal
    assert len(calls) == 1


async def test_a_second_result_the_api_already_holds_is_one_answer_not_a_retry() -> None:
    calls: list[str] = []
    async with _client([200], calls, delivery=NO_DELIVERY_PAUSE) as client:
        await client.post_result(_RESULT)
    assert len(calls) == 1


async def test_a_mid_run_batch_is_tried_once_even_with_a_delivery_schedule() -> None:
    calls: list[str] = []
    async with _client([503], calls, delivery=NO_DELIVERY_PAUSE) as client:
        with pytest.raises(InternalApiError):
            await client.post_events(_BATCH)
    assert len(calls) == 1, "a mid-run batch never holds the agent up"


async def test_without_a_delivery_schedule_the_result_is_tried_once() -> None:
    """The tool sidecar's client, built without it, is unchanged."""
    assert InternalClient("http://api/internal", "r-1", "tok").delivery_retry_delays == ()
    calls: list[str] = []
    async with _client([503], calls) as client:
        with pytest.raises(InternalApiError):
            await client.post_result(_RESULT)
    assert len(calls) == 1
