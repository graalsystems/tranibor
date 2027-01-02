"""A journal batch the API did not take is kept and sent with the next one, without holding the agent up
(TRANIBOR-23): the batch that carries `run.result` is not lost to a restart of the API."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import httpx
from tranibor_runner.client import InternalClient
from tranibor_runner.runner import (
    JOURNAL_COOL_DOWN_S,
    MAX_BUFFERED_EVENTS,
    EventJournal,
)
from tranibor_tools_mcp.client import InternalApiError


class _Api:
    """An API that answers each post with the next of `answers` (an error to raise, or None to accept)."""

    def __init__(self, answers: list[BaseException | None] | None = None) -> None:
        self.answers = answers or []
        self.down = False
        self.posts: list[list[dict[str, Any]]] = []
        self.accepted: dict[int, dict[str, Any]] = {}

    async def post_events(self, events: list[dict[str, Any]]) -> int:
        self.posts.append(list(events))
        if self.answers:
            answer = self.answers.pop(0)
            if answer is not None:
                raise answer
        elif self.down:
            raise InternalApiError(503, "down")
        new = [e for e in events if e["seq"] not in self.accepted]
        self.accepted.update({e["seq"]: e for e in new})
        return len(new)


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _journal(tmp_path: Path, api: _Api, clock: _Clock | None = None) -> EventJournal:
    journal = EventJournal(client=cast(InternalClient, api), path=tmp_path / "t" / "transcript.jsonl")
    journal.clock = clock or _Clock()
    journal.drain_delays = (0.0, 0.0, 0.0)
    return journal


def _seqs(batch: list[dict[str, Any]]) -> list[int]:
    return [e["seq"] for e in batch]


async def test_a_failed_batch_is_sent_again_with_the_next_one(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api([InternalApiError(503, "restarting")])
    journal = _journal(tmp_path, api, clock)
    await journal.record("a", {})
    await journal.record("b", {})
    await journal.flush()
    assert api.accepted == {}, "the first post failed"
    await journal.record("c", {})
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.flush()
    assert sorted(api.accepted) == [1, 2, 3]
    assert _seqs(api.posts[-1]) == [1, 2, 3], "in seq order, the kept ones first"


async def test_a_cut_connection_keeps_the_batch_too(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api([httpx.ConnectError("refused")])
    journal = _journal(tmp_path, api, clock)
    await journal.record("a", {})
    await journal.flush()
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.flush()
    assert sorted(api.accepted) == [1]


async def test_a_down_api_is_tried_once_per_cool_down_window_and_never_holds_record_up(
    tmp_path: Path,
) -> None:
    clock = _Clock()
    api = _Api()
    api.down = True
    journal = _journal(tmp_path, api, clock)
    journal.batch_size = 1  # every event asks for a post
    for i in range(100):
        await journal.record("e", {"i": i})
    assert len(api.posts) == 1, "one try in the first window, not one per event"
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.record("e", {})
    assert len(api.posts) == 2
    api.down = False
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.flush()
    assert _seqs(api.posts[-1]) == list(range(1, 102)), "everything kept, in order"
    assert sorted(api.accepted) == list(range(1, 102))


async def test_events_past_the_bound_drop_the_oldest_and_say_so_once(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api()
    api.down = True
    journal = _journal(tmp_path, api, clock)
    total = MAX_BUFFERED_EVENTS + 50
    for i in range(total):
        await journal.record("e", {"i": i})
    api.down = False
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.flush()
    sent = api.posts[-1]
    drops = [e for e in sent if e["type"] == "journal.events_dropped"]
    assert len(drops) == 1 and drops[0]["payload"] == {"count": 50}
    assert _seqs(sent)[0] == 51, "the oldest are the ones gone"
    assert len(sent) == MAX_BUFFERED_EVENTS + 1
    lines = (tmp_path / "t" / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
    assert len([line for line in lines if '"type": "e"' in line]) == total, "the local copy keeps all"


async def test_a_refused_batch_is_dropped_not_sent_again(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api([InternalApiError(422, "a line only the platform writes")])
    journal = _journal(tmp_path, api, clock)
    await journal.record("a", {})
    await journal.flush()
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.record("b", {})
    await journal.flush()
    assert _seqs(api.posts[-1]) == [2], "the refused batch would never be accepted"


async def test_the_redaction_count_survives_a_failed_post(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api([InternalApiError(503, "down")])
    journal = _journal(tmp_path, api, clock)
    pending = [3]
    journal.redactions = lambda: pending.pop() if pending else 0
    await journal.record("a", {})
    await journal.flush()
    clock.now += JOURNAL_COOL_DOWN_S
    await journal.flush()
    types = [e["type"] for e in api.posts[-1]]
    assert types == ["a", "subscription.token_redacted"]
    assert sorted(api.accepted) == [1, 2]


async def test_drain_posts_again_over_its_schedule_and_ignores_the_cool_down(tmp_path: Path) -> None:
    clock = _Clock()
    api = _Api([InternalApiError(503, "x"), httpx.ReadTimeout("slow"), InternalApiError(500, "x")])
    journal = _journal(tmp_path, api, clock)
    await journal.record("run.result", {"status": "done"})
    await journal.drain()
    assert len(api.posts) == 4, "three failures, then the API answers"
    assert sorted(api.accepted) == [1]
    assert journal.buffer == []


async def test_drain_gives_up_after_its_schedule_and_keeps_the_batch(tmp_path: Path) -> None:
    api = _Api()
    api.down = True
    journal = _journal(tmp_path, api)
    await journal.record("run.result", {})
    await journal.drain()
    assert len(api.posts) == len(journal.drain_delays) + 1
    assert _seqs(journal.buffer) == [1]


async def test_drain_does_not_resend_a_batch_the_api_refused(tmp_path: Path) -> None:
    api = _Api([InternalApiError(422, "no")])
    journal = _journal(tmp_path, api)
    await journal.record("run.result", {})
    await journal.drain()
    assert len(api.posts) == 1 and journal.buffer == []
