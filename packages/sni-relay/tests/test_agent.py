# SPDX-License-Identifier: Apache-2.0
"""The installation's relay agent: what it keeps, how it pairs, how it holds the session (ADR 0244 §3, §6).

`test_passthrough.py` proves the relay against a minimal agent; this file proves the agent the bundle
runs (`agent_command.py`): a key made once at mode 0600 and never anywhere else, a pairing that shows its
code and keeps the id, a session that comes back after a break and stops, saying why, on the closes no
retry mends, a heartbeat the healthcheck reads, and a bound on the dial-backs open at once.
"""

from __future__ import annotations

import asyncio
import json
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tranibor_contracts.relay import PAIRING_INTERVAL_S, RelayCloseCode, RelayProblem
from tranibor_sni_relay import agent_command
from tranibor_sni_relay.agent import AgentStoppedError, RelayAgent, RelayRefusedError
from tranibor_sni_relay.agent_state import AgentState, AgentStateError, Enrollment

from ._kit import DOMAIN, OWNER, Bench, bench, client_hello, eventually, raw_phone

ID = "a2b3c4d5e6f7"


# ───────────────────────── what the agent keeps ─────────────────────────


def test_the_key_is_made_once_at_mode_0600_and_nowhere_else(tmp_path: Path) -> None:
    state = AgentState(tmp_path / "agent")
    first = state.key()
    assert stat.S_IMODE(state.key_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(state.directory.stat().st_mode) == 0o700
    assert state.key().private_bytes_raw() == first.private_bytes_raw(), "the same key the next time"
    assert sorted(p.name for p in state.directory.iterdir()) == ["agent.key"], "no temporary file is left"


def test_an_enrollment_is_kept_and_a_forgotten_one_takes_the_key_with_it(tmp_path: Path) -> None:
    state = AgentState(tmp_path)
    assert state.enrollment() is None
    kept = Enrollment(relay="https://relay.example.test", id=ID, hostname=f"{ID}.{DOMAIN}")
    state.key()
    state.enroll(kept)
    assert state.enrollment() == kept
    state.forget()
    assert state.enrollment() is None and not state.key_path.exists(), (
        "a new pairing is another installation to the relay: it gets a new key"
    )


@pytest.mark.parametrize(
    "document",
    [
        {"relay": "https://r.test", "id": "TOO-SHORT", "hostname": f"{ID}.{DOMAIN}"},
        {"relay": "https://r.test", "id": ID, "hostname": f"b2b3c4d5e6f7.{DOMAIN}"},
        {"relay": "https://r.test", "id": ID, "hostname": f"{ID}.{DOMAIN}", "extra": 1},
    ],
)
def test_an_enrollment_that_is_not_one_is_refused_not_trusted(
    tmp_path: Path, document: dict[str, str]
) -> None:
    state = AgentState(tmp_path)
    state.directory.mkdir(exist_ok=True)
    state.enrollment_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(AgentStateError):
        state.enrollment()


def test_a_file_that_is_not_the_agent_s_key_is_refused(tmp_path: Path) -> None:
    state = AgentState(tmp_path)
    state.key_path.write_text("not a key", encoding="utf-8")
    with pytest.raises(AgentStateError):
        state.key()


def test_connected_means_a_heartbeat_within_three_beats(tmp_path: Path) -> None:
    state = AgentState(tmp_path)
    assert not state.connected()
    state.beat()
    assert state.connected()
    stamp = state.heartbeat_path.stat().st_mtime
    assert not state.connected(now=stamp + 31), "a heartbeat that stopped is not a connection"
    state.stopped()
    assert not state.heartbeat_path.exists()


# ───────────────────────── the commands ─────────────────────────


def _environ(kit: Bench, tmp_path: Path, **more: str) -> dict[str, str]:
    authority = tmp_path / "relay-ca.pem"
    authority.write_bytes(kit.ca.pem)
    return {
        "TRANIBOR_RELAY_AGENT_URL": kit.relay.origin,
        "TRANIBOR_RELAY_AGENT_STATE_DIR": str(tmp_path / "state"),
        "TRANIBOR_RELAY_AGENT_CA_FILE": str(authority),
        "TRANIBOR_RELAY_AGENT_TARGET": "127.0.0.1:9",
        **more,
    }


async def _paired(kit: Bench, environ: dict[str, str], capfd: pytest.CaptureFixture[str]) -> str:
    """Runs `agent pair`, the owner entering the code the command showed; the id it kept."""

    async def owner_then_wait(seconds: float) -> None:
        shown = [json.loads(line) for line in capfd.readouterr().out.splitlines() if line]
        for event in shown:
            if event["event"] == "code":
                kit.relay.registry.approve(event["user_code"], OWNER)
        kit.clock.advance(seconds)
        await asyncio.sleep(0)

    assert await agent_command.pair(environ, sleep=owner_then_wait) == 0
    enrolled = AgentState(Path(environ["TRANIBOR_RELAY_AGENT_STATE_DIR"])).enrollment()
    assert enrolled is not None
    return enrolled.id


async def test_pair_shows_the_code_and_keeps_the_id_the_relay_drew(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)
        shown: list[dict[str, object]] = []

        async def owner_then_wait(seconds: float) -> None:
            shown.extend(json.loads(line) for line in capfd.readouterr().out.splitlines() if line)
            code = next(e for e in shown if e["event"] == "code")
            kit.relay.registry.approve(str(code["user_code"]), OWNER)
            kit.clock.advance(seconds)

        assert await agent_command.pair(environ, sleep=owner_then_wait) == 0
        shown.extend(json.loads(line) for line in capfd.readouterr().out.splitlines() if line)

        code, paired = shown[0], shown[-1]
        assert code["event"] == "code" and len(str(code["user_code"])) == 9
        enrolled = AgentState(tmp_path / "state").enrollment()
        assert enrolled is not None and enrolled.id == paired["id"]
        assert enrolled.hostname == f"{enrolled.id}.{DOMAIN}"
        assert kit.relay.registry.installation(enrolled.id) is not None
        assert stat.S_IMODE((tmp_path / "state" / "agent.key").stat().st_mode) == 0o600
        # What the relay bound is the key the agent made: nothing was chosen for it.
        bound = kit.relay.registry.installation(enrolled.id)
        assert bound is not None
        assert (
            bound.signing_key
            == agent_command.RelayAgent(
                relay=kit.relay.origin, target=("127.0.0.1", 9), key=AgentState(tmp_path / "state").key()
            ).signing_key
        )


async def test_pair_without_a_relay_named_is_refused_and_a_second_pairing_too(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)
        del environ["TRANIBOR_RELAY_AGENT_URL"]
        assert await asyncio.to_thread(agent_command.command, ["pair"], environ) == agent_command.REFUSED, (
            "no default names a relay: a relay is chosen, never assumed"
        )
        assert "TRANIBOR_RELAY_AGENT_URL" in capfd.readouterr().err
        environ = _environ(kit, tmp_path)
        await _paired(kit, environ, capfd)
        capfd.readouterr()
        assert await asyncio.wait_for(agent_command.pair(environ), 5) == agent_command.FAILED
        assert "already paired" in capfd.readouterr().out


async def test_pair_waits_longer_after_a_poll_the_relay_rate_limited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)
        real_poll = RelayAgent.poll
        limited = [True, True]
        waits: list[float] = []

        async def poll(self: RelayAgent, device_code: str) -> object:
            if limited:
                limited.pop()
                raise RelayRefusedError(
                    RelayProblem(
                        title="slow down",
                        status=429,
                        code="rate_limited",
                        server_time=datetime.now(UTC),
                    )
                )
            return await real_poll(self, device_code)

        monkeypatch.setattr(RelayAgent, "poll", poll)

        async def owner_then_wait(seconds: float) -> None:
            waits.append(seconds)
            for line in capfd.readouterr().out.splitlines():
                if line.startswith('{"event": "code"'):
                    kit.relay.registry.approve(json.loads(line)["user_code"], OWNER)
            kit.clock.advance(PAIRING_INTERVAL_S)

        assert await agent_command.pair(environ, sleep=owner_then_wait) == 0
        assert waits[:3] == [
            PAIRING_INTERVAL_S,
            PAIRING_INTERVAL_S * 2,
            PAIRING_INTERVAL_S * 3,
        ], "each 429 lengthens the interval"


async def test_pair_says_a_code_the_owner_denied_and_keeps_nothing(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)

        async def owner_refuses(seconds: float) -> None:
            code = next(
                json.loads(line)
                for line in capfd.readouterr().out.splitlines()
                if line.startswith('{"event": "code"')
            )
            kit.relay.registry.deny(code["user_code"])
            kit.clock.advance(seconds)

        assert await agent_command.pair(environ, sleep=owner_refuses) == agent_command.FAILED
        last = json.loads(capfd.readouterr().out.splitlines()[-1])
        assert last == {"event": "refused", "reason": "the pairing is denied"}
        assert AgentState(tmp_path / "state").enrollment() is None


async def test_run_holds_the_session_beats_and_comes_back_after_a_suspension(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)
        relay_id = await _paired(kit, environ, capfd)
        state = AgentState(tmp_path / "state")
        task = asyncio.create_task(agent_command.run(environ, backoff=(0.05,)))
        try:
            await eventually(state.connected)
            assert agent_command.status(environ) == 0
            await kit.relay.suspend(relay_id, "abuse report 1")
            installed = kit.relay.registry.installation(relay_id)
            assert installed is not None
            await eventually(lambda: installed.suspended is not None)
            kit.relay.registry.resume(relay_id)
            state.heartbeat_path.unlink(missing_ok=True)
            await eventually(state.connected, 10)  # a new session, welcomed, beating again
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert not state.heartbeat_path.exists(), "an agent that stopped is not connected"
        assert agent_command.status(environ) == agent_command.FAILED


async def test_an_id_the_relay_forgot_stops_the_agent_and_says_to_pair_again(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`unknown_id` is not mended by a retry: the relay restarted (its registry is in memory) or the
    owner removed the installation. The agent stops, exit 1, naming the code."""
    async with bench(tmp_path) as kit:
        environ = _environ(kit, tmp_path)
        relay_id = await _paired(kit, environ, capfd)
        kit.relay.registry.remove(relay_id)
        capfd.readouterr()
        assert await asyncio.wait_for(agent_command.run(environ, backoff=(0.05,)), 10) == agent_command.FAILED
        assert "unknown_id" in capfd.readouterr().err
        assert not AgentState(tmp_path / "state").heartbeat_path.exists()


async def test_serve_forever_raises_on_a_final_close_and_retries_the_others(tmp_path: Path) -> None:
    async with bench(tmp_path) as kit:
        agent = kit.agent()
        relay_id = await kit.pair(agent)
        await kit.relay.suspend(relay_id, "test")
        said: list[str] = []
        task = asyncio.create_task(agent.serve_forever(relay_id, backoff=(0.05,), said=said.append))
        await eventually(lambda: any("suspended" in line for line in said))
        assert not task.done(), "a suspension is retried: the operator may resume it"
        kit.relay.registry.remove(relay_id)
        with pytest.raises(AgentStoppedError) as stopped:
            await asyncio.wait_for(task, 10)
        assert stopped.value.close.code == "unknown_id"


@pytest.mark.parametrize(
    "code",
    [
        RelayCloseCode.UNKNOWN_ID,
        RelayCloseCode.INVALID_SIGNATURE,
        RelayCloseCode.PROTOCOL_UNSUPPORTED,
        RelayCloseCode.REPLACED,
    ],
)
async def test_each_final_close_stops_the_agent_saying_which(tmp_path: Path, code: RelayCloseCode) -> None:
    """Without the guard the agent would retry for ever against a relay that refuses its signature or its
    protocol, or that has another session under its id."""
    async with bench(tmp_path) as kit:
        agent = kit.agent()
        relay_id = await kit.pair(agent)
        task = asyncio.create_task(agent.serve_forever(relay_id, backoff=(0.05,)))
        try:
            await asyncio.wait_for(agent.welcomed.wait(), 5)
            await kit.relay.control.end(relay_id, code)
            with pytest.raises(AgentStoppedError) as stopped:
                await asyncio.wait_for(task, 10)
            assert stopped.value.close.code == code.value
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_the_wait_grows_along_the_backoff_stays_capped_and_starts_over_after_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_sleep = asyncio.sleep
    steps = (111.0, 222.0, 555.0)
    waits: list[float] = []

    async def recorded(seconds: float) -> None:
        if seconds == 999:  # the heartbeat's
            await real_sleep(999)
        if seconds in steps:  # the other sleeps (the kit's, the relay's) are not the agent's waits
            waits.append(seconds)
            await real_sleep(0.005)
        else:
            await real_sleep(seconds)

    async with bench(tmp_path) as kit:
        agent = kit.agent()
        relay_id = await kit.pair(agent)
        await kit.relay.suspend(relay_id, "test")  # every hello is refused: no session is welcomed
        monkeypatch.setattr("tranibor_sni_relay.agent.asyncio.sleep", recorded)
        task = asyncio.create_task(agent.serve_forever(relay_id, backoff=steps, beat_every_s=999))
        try:
            await eventually(lambda: len(waits) >= 6)
            assert waits[:6] == [111.0, 222.0, 555.0, 555.0, 555.0, 555.0], (
                "it grows, then stays at the last value"
            )

            kit.relay.registry.resume(relay_id)
            await asyncio.wait_for(agent.welcomed.wait(), 5)
            waits.clear()
            await kit.relay.suspend(relay_id, "again")  # the welcomed session ends
            await eventually(lambda: bool(waits))
            assert waits[0] == 111.0, "a session was welcomed: the wait starts over"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_the_heartbeat_beats_while_a_session_is_up_and_only_then(tmp_path: Path) -> None:
    """The bundle's healthcheck reads this beat: it must neither go stale on a healthy session nor go on
    while none is up."""
    async with bench(tmp_path) as kit:
        beats: list[int] = []
        agent = kit.agent(on_connected=lambda: beats.append(1))
        relay_id = await kit.pair(agent)
        task = asyncio.create_task(agent.serve_forever(relay_id, backoff=(30.0,), beat_every_s=0.05))
        try:
            await asyncio.wait_for(agent.welcomed.wait(), 5)
            await eventually(lambda: len(beats) >= 4)  # one welcome, then the loop's own beats
            await kit.relay.suspend(relay_id, "test")
            await eventually(lambda: not agent.up)
            await asyncio.sleep(0.15)
            settled = len(beats)
            await asyncio.sleep(0.3)
            assert len(beats) == settled, "no session is up: nothing beats"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_the_agent_drops_the_orders_past_its_bound(tmp_path: Path) -> None:
    """A relay (or whoever holds its control channel) cannot make the agent open more dial-backs than
    `max_streams`: the order is dropped and counted, and no connection is opened for it."""
    async with bench(tmp_path) as kit:
        agent = kit.agent(max_streams=1)
        relay_id = await kit.pair(agent)
        edge, _ = await kit.installation(relay_id)
        agent.target = ("127.0.0.1", edge.port)
        await kit.connect(agent, relay_id)
        hello = client_hello(f"{relay_id}.{DOMAIN}")
        held = [await raw_phone(kit.relay.sni_port, hello) for _ in range(3)]
        try:
            await eventually(lambda: len(agent.orders) == 3 and agent.dropped == 2)
            assert len(agent.dialled) == 1, "one dial-back was opened, for the one stream the bound allows"
        finally:
            for _, writer in held:
                writer.close()
            await edge.stop()
