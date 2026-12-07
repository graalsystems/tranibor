"""An MCP server that does not answer is left out for an agent that waits for it at start (#2757).

goose 1.9.0 stalls `initialize` (60 s, then the run fails) on one dead extension; its per-extension
`timeout` does not bound that. The runner probes the HTTP servers before the launch plan and says,
in the journal, which it left out and why.
"""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from typing import Any

from tranibor_contracts.stage import McpServerRef
from tranibor_runner.backends import get_backend
from tranibor_runner.mcp_probe import without_unanswering_servers
from tranibor_runner.runner import Runner

from .fake_mcp_server import FakeMcpHttpServer
from .test_units import _minimal_stage_input


class SilentServer:
    """A TCP server that accepts and never answers: an MCP server that hangs."""

    def __init__(self) -> None:
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self._held: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}/mcp"

    def _accept(self) -> None:
        while True:
            try:
                self._held.append(self._sock.accept()[0])
            except OSError:
                return

    def stop(self) -> None:
        self._sock.close()
        for conn in self._held:
            conn.close()


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def record(self, kind: str, payload: dict[str, Any]) -> None:
        self.events.append((kind, payload))


REFUSED = "http://127.0.0.1:9/mcp"


async def test_a_refused_and_a_silent_server_are_left_out_a_live_one_and_a_stdio_one_stay(
    tmp_path: Path,
) -> None:
    live, silent = FakeMcpHttpServer(), SilentServer()
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {
            "live": McpServerRef(url=live.url),
            "refused": McpServerRef(url=REFUSED),
            "silent": McpServerRef(url=silent.url),
            "local": McpServerRef(command=["/bin/true"]),
        }
        kept, dead = await without_unanswering_servers(stage_input, timeout=1)
    finally:
        live.stop()
        silent.stop()
    assert sorted(kept.tools.mcp) == ["live", "local"]
    assert sorted(dead) == ["refused", "silent"]
    assert "no answer within 1 s" in dead["silent"]
    assert sorted(stage_input.tools.mcp) == ["live", "local", "refused", "silent"], "the input is not mutated"


async def test_a_server_that_answers_is_alive(tmp_path: Path) -> None:
    # A POST of anything that is answered is an answer. A 401 or 403 is not one (#2821, see
    # `test_goose_mcp_auth.py`): goose would start an OAuth flow and wait for a browser.
    live = FakeMcpHttpServer()
    try:
        stage_input = _minimal_stage_input(tmp_path)
        stage_input.tools.mcp = {"auth": McpServerRef(url=live.url, env={"Authorization": "Bearer any"})}
        kept, dead = await without_unanswering_servers(stage_input, timeout=2)
    finally:
        live.stop()
    assert dead == {}
    assert list(kept.tools.mcp) == ["auth"]


async def test_only_goose_waits_for_its_servers_and_the_journal_says_which_was_left_out(
    tmp_path: Path,
) -> None:
    assert get_backend("goose").waits_for_mcp_at_start is True
    assert get_backend("opencode").waits_for_mcp_at_start is False
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.tools.mcp = {"gone": McpServerRef(url=REFUSED)}
    journal = _Journal()
    runner: Any = Runner.__new__(Runner)
    runner.launcher = None

    untouched = await runner._withhold_unanswering(stage_input, get_backend("opencode"), journal)
    assert list(untouched.tools.mcp) == ["gone"] and journal.events == []

    kept = await runner._withhold_unanswering(stage_input, get_backend("goose"), journal)
    assert kept.tools.mcp == {}
    [(kind, payload)] = journal.events
    assert kind == "agent.mcp_withheld"
    assert payload["servers"] == ["gone"] and payload["reason"] == "no_answer"
    assert "gone" in payload["detail"]


def test_the_runner_probes_before_it_builds_the_launch_plan() -> None:
    """Wiring guard: `_execute` calls the probe, and before `_agent_launch` (which writes the config)."""
    import inspect
    import re

    source = inspect.getsource(Runner._execute)
    # The probe is evaluated as the argument of `_agent_launch`: the plan is built from its result.
    assert re.search(r"_agent_launch\(\s*await self\._withhold_unanswering\(", source)
