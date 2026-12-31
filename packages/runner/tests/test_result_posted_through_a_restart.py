"""The step's result, and the journal batch that carries it, are posted again until the API answers
(TRANIBOR-23): a rolling update of the API at the end of a step no longer closes the run "the runner ended
without posting a result". Posting twice has no second effect (ADR 0008)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_runner.client import DELIVERY_RETRY_DELAYS, InternalClient
from tranibor_runner.runner import EventJournal, Runner
from tranibor_runner.subscription import platform_client
from tranibor_runner.workspace import Workspace

NO_PAUSE = (0.0,) * len(DELIVERY_RETRY_DELAYS)


class _Api:
    """The internal API for the step's two last calls: `failures` answers (a status, or an error) come first
    for each route, then it records, as the real one does: the first result wins, an event `seq` once."""

    def __init__(self, *, result_failures: list[int | Exception], events_failures: list[int | Exception]):
        self.result_failures = result_failures
        self.events_failures = events_failures
        self.results: list[dict[str, Any]] = []
        self.events: dict[int, dict[str, Any]] = {}
        self.result_posts = 0
        self.events_posts = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("/result"):
            self.result_posts += 1
            if self.result_failures:
                return self._fail(self.result_failures.pop(0))
            status = "already_recorded" if self.results else "recorded"
            if status == "recorded":
                self.results.append(body)
            return httpx.Response(200, json={"status": status})
        self.events_posts += 1
        if self.events_failures:
            return self._fail(self.events_failures.pop(0))
        new = [e for e in body["events"] if e["seq"] not in self.events]
        self.events.update({e["seq"]: e for e in new})
        return httpx.Response(200, json={"accepted": len(new)})

    @staticmethod
    def _fail(given: int | Exception) -> httpx.Response:
        if isinstance(given, Exception):
            raise given
        return httpx.Response(given, json={"detail": "no"})


async def _post(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any, api: _Api
) -> tuple[StageResult, EventJournal]:
    client = InternalClient(
        "http://api/internal",
        "r-1",
        "tok",
        transport=httpx.MockTransport(api),
        delivery_retry_delays=NO_PAUSE,
    )
    journal = EventJournal(client=client, path=tmp_path / ".tranibor" / "transcript.jsonl")
    journal.drain_delays = NO_PAUSE
    workspace = Workspace(tmp_path)
    result = StageResult(status=StageStatus.DONE, summary="all done")
    async with client:
        posted = await Runner(runner_settings, client)._post(client, journal, workspace, stage_input, result)
    return posted, journal


def _types(api: _Api) -> list[str]:
    return [e["type"] for _, e in sorted(api.events.items())]


@pytest.mark.parametrize(
    "outage",
    [503, 500, httpx.ConnectError("refused"), httpx.ReadTimeout("slow")],
    ids=["503", "500", "refused", "timeout"],
)
async def test_the_result_and_its_journal_copy_survive_a_restart_of_the_api(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any, outage: int | Exception
) -> None:
    api = _Api(result_failures=[outage] * 3, events_failures=[outage] * 2)
    await _post(tmp_path, stage_input, runner_settings, api)
    assert len(api.results) == 1, "the result was recorded once"
    assert api.result_posts == 4
    assert "run.result" in _types(api), "its copy in the journal reached the API"
    assert "result.post_failed" not in _types(api)


async def test_a_result_the_api_already_holds_is_no_error(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any
) -> None:
    api = _Api(result_failures=[], events_failures=[])
    api.results.append({"already": "there"})
    await _post(tmp_path, stage_input, runner_settings, api)
    assert api.result_posts == 1
    assert len(api.results) == 1
    assert "result.post_failed" not in _types(api)


async def test_a_closed_run_s_409_is_not_an_error_either(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any
) -> None:
    api = _Api(result_failures=[409], events_failures=[409])
    await _post(tmp_path, stage_input, runner_settings, api)
    assert api.result_posts == 1 and api.events_posts >= 1
    assert "result.post_failed" not in _types(api), "the run is closed: nothing to post"


@pytest.mark.parametrize("refusal", [422, 401], ids=str)
async def test_a_refused_result_is_journaled_as_not_posted_and_not_tried_again(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any, refusal: int
) -> None:
    api = _Api(result_failures=[refusal], events_failures=[])
    await _post(tmp_path, stage_input, runner_settings, api)
    assert api.result_posts == 1
    assert api.results == []
    assert "result.post_failed" in _types(api)
    assert (tmp_path / ".tranibor" / "result.json").is_file()


async def test_a_refused_journal_batch_is_dropped_not_sent_again(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any
) -> None:
    api = _Api(result_failures=[], events_failures=[422])
    _, journal = await _post(tmp_path, stage_input, runner_settings, api)
    assert journal.buffer == []
    assert len(api.results) == 1, "the result itself still went"


async def test_a_result_that_never_gets_through_leaves_its_file_and_the_journal_line(
    tmp_path: Path, stage_input: StageInput, runner_settings: Any
) -> None:
    api = _Api(result_failures=[503] * 20, events_failures=[])
    await _post(tmp_path, stage_input, runner_settings, api)
    assert api.result_posts == len(NO_PAUSE) + 1
    assert api.results == []
    assert "result.post_failed" in _types(api) and "run.result" in _types(api)
    assert (tmp_path / ".tranibor" / "result.json").is_file()


async def test_the_runner_s_client_carries_the_delivery_schedule(runner_settings: Any) -> None:
    client = platform_client(runner_settings, None)
    async with client:
        assert client.delivery_retry_delays == DELIVERY_RETRY_DELAYS
