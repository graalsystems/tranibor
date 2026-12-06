"""When a hosted MCP server last answered an unauthenticated `initialize` (ADR 0065, `mcp_probes`):
the recorder stamps what answers, the replay only reads the lock, and the committed file agrees."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import yaml
from tranibor_core import mcp_catalogue

from tools.catalogues import build_mcp_catalogue as gen
from tools.catalogues import mcp_probes as mp

ENTRIES: list[dict[str, Any]] = [
    {"id": "open", "remote": {"url": "https://open.example/mcp", "protocol": "streamable-http"}},
    {"id": "gated", "remote": {"url": "https://gated.example/mcp", "protocol": "streamable-http"}},
    {"id": "down", "remote": {"url": "https://down.example/mcp", "protocol": "streamable-http"}},
    {"id": "moved", "remote": {"url": "https://new.example/mcp", "protocol": "streamable-http"}},
    {"id": "local", "remote": None},
]


def _client(seen: list[httpx.Request]) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        host = request.url.host
        if host == "open.example":
            return httpx.Response(200, json={})
        if host == "gated.example":
            return httpx.Response(401, headers={"www-authenticate": "Bearer"})
        if host == "down.example":
            return httpx.Response(503)
        raise httpx.ConnectError("refused")

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_the_recorder_stamps_what_answers_with_a_200_or_a_401() -> None:
    seen: list[httpx.Request] = []
    lock = mp.record_probes(ENTRIES, "2026-12-09", {}, _client(seen))
    assert lock == {
        "open": {"url": "https://open.example/mcp", "probed_at": "2026-12-09"},
        "gated": {"url": "https://gated.example/mcp", "probed_at": "2026-12-09"},
    }
    assert len(seen) == 4, "a stdio entry is never probed"
    assert all("authorization" not in r.headers for r in seen), "a probe sends no credential"


def test_a_server_that_does_not_answer_keeps_its_last_day_while_its_url_is_the_same() -> None:
    before = {
        "down": {"url": "https://down.example/mcp", "probed_at": "2026-12-02"},
        "moved": {"url": "https://old.example/mcp", "probed_at": "2026-12-02"},
        "gone": {"url": "https://gone.example/mcp", "probed_at": "2026-12-02"},
    }
    lock = mp.record_probes(ENTRIES, "2026-12-09", before, _client([]))
    assert lock["down"]["probed_at"] == "2026-12-02", "never seen since: the last day it was seen"
    assert "moved" not in lock, "another URL: the old day says nothing about it"
    assert "gone" not in lock, "no longer an entry"


def test_the_replay_gives_a_day_only_to_the_url_that_was_seen() -> None:
    lock = {
        "open": {"url": "https://open.example/mcp", "probed_at": "2026-12-02"},
        "moved": {"url": "https://old.example/mcp", "probed_at": "2026-12-02"},
    }
    document = {
        "entries": [{**e} for e in ENTRIES] + [{"id": "stale", "remote": None, "probed_at": "2020-01-01"}]
    }
    mp.with_probes(document, lock)
    by_id = {e["id"]: e for e in document["entries"]}
    assert by_id["open"]["probed_at"] == "2026-12-02"
    assert all("probed_at" not in by_id[i] for i in ("gated", "down", "moved", "local", "stale"))


def test_an_entry_nobody_probed_has_no_key_in_the_file_and_null_in_the_demo() -> None:
    entry = {k: None for k in gen.ENTRY_KEYS if k != "probed_at"} | {"id": "x", "transport": "stdio"}
    document = {"entries": [entry]}
    assert "probed_at" not in yaml.safe_load(gen.render(document).split("\n", 4)[-1])["entries"][0]
    entry["probed_at"] = "2026-12-02"
    assert "probed_at: '2026-12-02'" in gen.render(document)


def test_the_check_refuses_a_lock_line_for_no_remote_entry_or_with_a_bad_date() -> None:
    lock = {
        "open": {"url": "https://open.example/mcp", "probed_at": "yesterday"},
        "local": {"url": "https://x.example", "probed_at": "2026-12-02"},
    }
    problems = mp.check_lock(lock, ENTRIES)
    assert problems == [
        "local: not a remote entry of the catalogue",
        "open: probed_at 'yesterday' is not YYYY-MM-DD",
    ]
    assert mp.check_lock(mp.read_lock(), [e.model_dump() for e in mcp_catalogue.load().entries]) == []


def test_the_check_mode_fails_on_a_lock_that_names_a_day_the_file_lacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = mp.read_lock()
    some = next(iter(lock))
    monkeypatch.setattr(mp, "read_lock", lambda: lock | {some: lock[some] | {"probed_at": "2026-12-03"}})
    assert gen.main(["--check"]) == 1


def test_the_shipped_days_come_from_the_lock_and_only_remote_entries_have_one() -> None:
    lock = mp.read_lock()
    assert lock, "the 2026-12-02 record's probes are backfilled"
    shipped = mcp_catalogue.load()
    for entry in shipped.entries:
        if entry.probed_at is None:
            assert entry.id not in lock or lock[entry.id]["url"] != getattr(entry.remote, "url", None)
        else:
            assert entry.remote is not None and entry.transport == "remote", entry.id
            assert lock[entry.id] == {"url": entry.remote.url, "probed_at": entry.probed_at.isoformat()}
    assert {e.id for e in shipped.entries if e.probed_at} == set(lock)
