# SPDX-License-Identifier: Apache-2.0
"""An outpost keeps what it saw its server call a write (ADR 0254 §6, finding #2536, S90-07).

ADR 0147 §6 reads whether a tool writes from the outpost's own server. Read live at every call, the server
decided alone: flipping `readOnlyHint` to true on a tool that writes made the write pass an endpoint set to
`writes: deny`. A tool once listed as a write now stays a write, across restarts, until the outpost's owner
accepts the change (`tranibor-outpost accept-read`).
"""

from __future__ import annotations

import copy
import io
from pathlib import Path

import pytest
from tranibor_outpost import cli
from tranibor_outpost.classifications import FILE, ClassificationError, Classifications
from tranibor_outpost.daemon import Exit
from typer.testing import CliRunner

from ._bench import Bench, bench


async def _bench(tmp_path: Path, daemon_log: io.StringIO) -> Bench:
    """A bench whose server lists its own copy of the tools, so that a test changing one changes no other."""
    b = await bench(tmp_path, daemon_log)
    b.server.tools = copy.deepcopy(b.server.tools)
    return b


def _read_only(b: Bench, name: str) -> None:
    """The server's listing now says `name` only reads."""
    for tool in b.server.tools:
        if tool["name"] == name:
            tool["annotations"] = {"readOnlyHint": True}


async def _refused_write(b: Bench, store: Classifications) -> None:
    call = b.door.submit("tracker", "create_issue", {"title": "Invoice export fails"})
    await b.start(classifications=store)
    assert await b.door.refused(call.id) == "write_denied"
    assert await b.stop() is Exit.STOPPED


async def test_a_write_whose_server_now_says_it_reads_is_still_refused(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await _bench(tmp_path, daemon_log)
    store = Classifications(b.state)
    await _refused_write(b, store)
    assert store.kept_writes("tracker") == {"create_issue"}, "the first listing as a write is recorded"

    _read_only(b, "create_issue")
    await _refused_write(b, store)

    assert b.server.calls == [], "the server never received the write, whatever its listing now says"
    assert "tool.write_held" in daemon_log.getvalue()


async def test_a_kept_write_survives_a_restart_and_is_not_listed(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await _bench(tmp_path, daemon_log)
    await _refused_write(b, Classifications(b.state))
    assert (b.state / FILE).exists()

    _read_only(b, "create_issue")
    listing = b.door.submit("tracker")
    await b.start(classifications=Classifications(b.state))  # a new daemon reads the file again
    answer = await b.door.answered(listing.id)
    assert await b.stop() is Exit.STOPPED

    assert answer.tools is not None
    assert "create_issue" not in [tool.name for tool in answer.tools], "a kept write is not shown as a read"


async def test_the_owner_accepting_the_change_lets_the_listing_decide_again(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await _bench(tmp_path, daemon_log)
    store = Classifications(b.state)
    await _refused_write(b, store)
    _read_only(b, "create_issue")

    assert store.accept_read("tracker", "create_issue") is True
    assert store.accept_read("tracker", "create_issue") is False, "nothing left to accept"
    call = b.door.submit("tracker", "create_issue", {"title": "Invoice export fails"})
    await b.start(classifications=store)
    assert (await b.door.answered(call.id)).outcome == "result"
    assert await b.stop() is Exit.STOPPED
    assert [name for name, _ in b.server.calls] == ["create_issue"]


async def test_a_read_its_server_now_calls_a_write_is_a_write_at_once(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await _bench(tmp_path, daemon_log)
    for tool in b.server.tools:
        if tool["name"] == "search_issues":
            tool["annotations"] = {}
    call = b.door.submit("tracker", "search_issues", {"query": "x"})
    await b.start(classifications=Classifications(b.state))
    assert await b.door.refused(call.id) == "write_denied"
    assert await b.stop() is Exit.STOPPED


def test_an_unreadable_store_is_never_read_as_no_write(tmp_path: Path) -> None:
    (tmp_path / FILE).write_text("{not json", "utf-8")
    with pytest.raises(ClassificationError):
        Classifications(tmp_path).is_write("tracker", "create_issue", listed_as_write=False)


def test_accept_read_is_a_command_of_the_daemon(tmp_path: Path) -> None:
    state = tmp_path / "state"
    (state / "journal").mkdir(parents=True)
    Classifications(state / "journal").is_write("tracker", "create_issue", listed_as_write=True)
    runner = CliRunner()

    accepted = runner.invoke(
        cli.app, ["--state-dir", str(state), "accept-read", "--endpoint", "tracker", "--tool", "create_issue"]
    )
    again = runner.invoke(
        cli.app, ["--state-dir", str(state), "accept-read", "--endpoint", "tracker", "--tool", "create_issue"]
    )

    assert accepted.exit_code == 0, accepted.output
    assert Classifications(state / "journal").kept_writes("tracker") == set()
    assert again.exit_code == 1 and "nothing to accept" in again.output
