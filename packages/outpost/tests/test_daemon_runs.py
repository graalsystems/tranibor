# SPDX-License-Identifier: Apache-2.0
"""S89-25: the daemon runs a person's runs, and never one run twice (ADR 0262 §3-§5, §10; door protocol 2).

A personal runner's daemon speaks protocol 2 when its policy enables runs: it announces `runs` and nothing
else, and says what it takes (`runner`: its mode, the providers whose sign-in it holds, the kinds it runs, its
room). For each offer the door hands it, in the contract's order (`x-run-signature`, `checks`): its journal
decides first; the door's signature is verified under the pinned keys before the envelope is opened; the
envelope is opened with the instance's sealing key; the offer is journaled; only then is it started. While it
lives it is listed in `runs_running`, which renews its lease; its end is reported in the next poll with its
exit code; `cancel_runs` stops it.

These run against the fake door and a scripted host (`FakeRunHost`, which stands for Docker and outlives the
daemon as containers do). The docker host itself is `test_runhost_docker.py`.
"""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tranibor_adapters.fakes.mcp import FakeMcpServer
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_outpost import __version__, uplink
from tranibor_outpost import identity as identities
from tranibor_outpost import policy as policies
from tranibor_outpost.daemon import Daemon, Exit
from tranibor_outpost.fakes import FakeDoor, FakeRunHost
from tranibor_outpost.runs import capabilities_of, protocol_of
from tranibor_outpost.secrets import VendorSecrets

from ._bench import Bench, bench, write_policy

#: What `claude setup-token` prints: an OAuth token of a Claude subscription (the S89-20 shape).
TOKEN = "sk-ant-oat01-" + "Kc3" * 30
IMAGE = "registry.example/tranibor-runner:0.29.5"


def runs_policy(door: FakeDoor, root: Path, **runs: Any) -> dict[str, Any]:
    """A person's runner: no endpoint, the runs lane on in docker mode, the bench door's key pinned."""
    return {
        "control_plane": door.origin,
        "door_keys": [door.public_key],
        "endpoints": {},
        "runs": {"enabled": True, "mode": "docker", "max_concurrent": 2, "image": IMAGE, **runs},
        "audit": {"file": str(root / "log" / "audit.jsonl")},
    }


@dataclass
class RunsBench(Bench):
    host: FakeRunHost = field(default_factory=FakeRunHost)
    secrets: VendorSecrets | None = None

    async def start(self, **more: Any) -> Daemon:  # type: ignore[override]
        return await super().start(host=self.host, secrets=self.secrets, **({"run_watch_s": 0.01} | more))

    def polls(self) -> list[dict[str, Any]]:
        """The bodies of the polls the door took, in order."""
        return list(self.door.poll_documents)

    def listed(self, run_id: str) -> list[bool]:
        return [run_id in poll.get("runs_running", []) for poll in self.polls()]

    def reported(self, run_id: str) -> list[list[dict[str, Any]]]:
        return [[e for e in poll.get("runs_ended", []) if e["id"] == run_id] for poll in self.polls()]

    def written(self) -> str:
        """Every file the daemon writes, as text: the state directory (the vendor token's own file aside)
        and the audit log, which lives outside it."""
        own = self.state / "secrets" / "anthropic.token"
        files = [path for path in sorted(self.state.rglob("*")) if path.is_file() and path != own]
        files.append(self.audit_path)
        return "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in files)


async def runs_bench(root: Path, log: io.StringIO, *, signed_in: bool = True, **runs: Any) -> RunsBench:
    """An approved instance of a person's own outpost, with Claude signed in on it unless said otherwise."""
    door = FakeDoor(personal=True)
    policy = policies.load(write_policy(root, runs_policy(door, root, **runs)))
    identity = identities.create(root / "state" / "identity")
    async with uplink.client(transport=door.transport()) as http:
        answer = await uplink.Uplink(door.origin, identity, http).enrol(
            door.enrolment_token(), {}, protocol=protocol_of(policy), capabilities=capabilities_of(policy)
        )
    door.approve(answer.instance_id, identity.fingerprint)
    secrets = VendorSecrets(root / "state", None)
    if signed_in:
        secrets.store(SubscriptionProvider.ANTHROPIC, TOKEN)
    server = FakeMcpServer(tools=[])
    return RunsBench(root, door, server, policy, identity, answer.instance_id, log, secrets=secrets)


async def until(reached: Callable[[], Any], timeout_s: float = 5.0) -> None:
    async with asyncio.timeout(timeout_s):
        while not reached():
            await asyncio.sleep(0.005)


# ───────────────────────── what a runner announces ─────────────────────────


async def test_a_runner_speaks_protocol_2_and_announces_runs_and_what_it_takes(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    await b.start()
    await b.door.polled(2)
    assert await b.stop() is Exit.STOPPED
    enrolment = next(json.loads(body) for verb, _, body in b.door.received if verb == "enrol")
    assert (enrolment["protocol"], enrolment["capabilities"]) == (2, ["runs"])
    poll = b.polls()[0]
    assert (poll["protocol"], poll["capabilities"], poll["capacity"], poll["endpoints"]) == (
        2,
        ["runs"],
        0,
        [],
    )
    # Computed: the mode of its policy, the providers whose sign-in it holds now, the kinds it runs, its room.
    assert poll["runner"] == {
        "version": __version__,
        "modes": ["docker"],
        "subscriptions": ["anthropic"],
        "offer_kinds": ["stage_run"],
        "run_capacity": 2,
    }


async def test_a_runner_signed_out_announces_no_provider(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log, signed_in=False, max_concurrent=3)
    await b.start()
    await b.door.polled(1)
    await b.stop()
    assert b.polls()[0]["runner"]["subscriptions"] == []
    assert b.polls()[0]["runner"]["run_capacity"] == 3


async def test_an_outpost_without_runs_still_speaks_protocol_1_and_announces_tools(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await bench(tmp_path, daemon_log)
    await b.start()
    await b.door.polled(1)
    await b.stop()
    poll = b.door.poll_documents[0]
    assert (poll["protocol"], poll["capabilities"]) == (1, ["tools"])
    assert not {"runner", "runs_running", "runs_ended"} & set(poll), "protocol 1 carries nothing of the lane"


# ───────────────────────── one offer, started once ─────────────────────────


async def test_a_run_is_started_once_even_after_a_restart(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    journalled_first: list[bool] = []
    runs_file = b.state / "journal" / "runs.jsonl"
    b.host.on_start = lambda run: journalled_first.append(run.id in runs_file.read_text(encoding="utf-8"))
    await b.start()
    await until(lambda: len(b.host.started) == 1)
    run, _ = b.host.started[0]
    assert run.id == offer.id and journalled_first == [True], "journaled before it is started"
    await until(lambda: any(b.listed(offer.id)))
    handed = b.door.handed_runs[0]
    await b.kill()

    # The door, or whoever sits on the path, hands the same offer again to the restarted daemon.
    b.door.hand_run_as_is(handed)
    before = len(b.polls())
    await b.start()
    await until(lambda: len(b.polls()) >= before + 3)
    await b.stop()
    assert b.host.attempts == [offer.id], "started once"
    # The run still lives: the restarted daemon holds it, lists it, and its lease is renewed.
    assert all(b.listed(offer.id)[before:])
    assert (offer.state, offer.handed) == ("claimed", 1)
    events = [line["event"] for line in b.lines(offer.id)]
    assert events[0] == "received" and events.count("received") == 1 and "replayed" in events
    assert b.logged("run.adopted") and b.logged("run.replayed")


async def test_a_run_journalled_and_never_started_is_not_started_after_a_restart(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    b.host.gate = asyncio.Event()  # Docker never answers: the daemon is killed while it starts the run
    await b.start()
    await until(lambda: b.host.attempts == [offer.id])
    await b.kill()
    b.host.gate = None

    b.door.hand_run_as_is(b.door.handed_runs[0])
    before = len(b.polls())
    await b.start()
    await until(lambda: len(b.polls()) >= before + 3)
    await b.stop()
    # Whether Docker started it is unknown, and nothing is there: it is not started again, nor listed. Its
    # lease lapses and the platform closes the run as lost (ADR 0262 §5).
    assert b.host.attempts == [offer.id] and b.host.started == []
    assert not any(b.listed(offer.id)[before:])
    assert b.logged("run.lost")
    executed = [line for line in b.lines(offer.id) if line["event"] == "executed"]
    assert [line["outcome"] for line in executed] == ["unanswered"]


async def test_a_run_that_ended_while_the_daemon_was_down_is_reported_at_the_next_start(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    await b.kill()
    b.host.finish(offer.id, 5)

    before = len(b.polls())
    await b.start()
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert b.host.attempts == [offer.id], "not started again"
    assert [e for poll in b.polls()[before:] for e in poll.get("runs_ended", [])] == [
        {"id": offer.id, "exit_code": 5}
    ]
    assert (offer.state, offer.exit_code) == ("ended", 5)


async def test_a_run_whose_docker_does_not_answer_at_restart_is_held_again_not_lost(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    await b.kill()
    b.host.unavailable = True

    before = len(b.polls())
    await b.start()
    await until(lambda: len(b.polls()) >= before + 3)
    assert b.logged("run.adopted") and not b.logged("run.lost")
    assert all(b.listed(offer.id)[before:]), "it is this daemon's again: listed, its lease renewed"
    b.host.unavailable = False
    b.host.finish(offer.id, 6)
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert b.host.attempts == [offer.id] and (offer.state, offer.exit_code) == ("ended", 6)


async def test_a_run_removed_behind_the_daemons_back_is_lost_and_no_longer_listed(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    b.host.forget(offer.id)  # `docker rm -f` by someone else
    await until(lambda: b.logged("run.lost"))
    after = len(b.polls())
    await until(lambda: len(b.polls()) >= after + 2)
    await b.stop()
    assert not any(b.listed(offer.id)[after:]) and not any(b.reported(offer.id))
    executed = [line for line in b.lines(offer.id) if line["event"] == "executed"]
    assert [line["outcome"] for line in executed] == ["unanswered"]


class _DropsThePollThatReportsAnEnd(httpx.AsyncBaseTransport):
    """The network drops the first poll that carries a run's end, before the door reads it."""

    def __init__(self, door: FakeDoor) -> None:
        self._door = door.transport()
        self.dropped: list[list[dict[str, Any]]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/poll") and not self.dropped:
            ended = json.loads(request.content).get("runs_ended")
            if ended:
                self.dropped.append(ended)
                raise httpx.ConnectError("the network dropped this poll", request=request)
        return await self._door.handle_async_request(request)


async def test_an_end_a_poll_did_not_deliver_is_carried_by_the_next(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    path = _DropsThePollThatReportsAnEnd(b.door)
    await b.start(transport=path, backoff=uplink.Backoff(base=0.02, cap=0.05))
    await until(lambda: any(b.listed(offer.id)))
    b.host.finish(offer.id, 4)
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert path.dropped == [[{"id": offer.id, "exit_code": 4}]]
    assert (offer.state, offer.exit_code) == ("ended", 4)


# ───────────────────────── its end, its cancellation ─────────────────────────


def _listed_until_reported(b: RunsBench, run_id: str, exit_code: int) -> None:
    """Listed in `runs_running` from the poll after the claim, then reported once, with its exit code, in the
    poll that no longer lists it, and never again: no poll forgets it in between."""
    listed = [index for index, running in enumerate(b.listed(run_id)) if running]
    reported = [index for index, ended in enumerate(b.reported(run_id)) if ended]
    assert listed, "never listed while it lived"
    assert listed == list(range(listed[0], listed[-1] + 1)), "a poll in between forgot it"
    assert reported == [listed[-1] + 1], "not reported in the poll after it ended, or reported twice"
    assert b.reported(run_id)[reported[0]] == [{"id": run_id, "exit_code": exit_code}]


async def test_an_ended_run_is_reported_in_the_next_poll_with_its_exit_code(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    first_lease = offer.lease_until
    await until(lambda: sum(b.listed(offer.id)) >= 2)
    assert offer.lease_until is not None and first_lease is not None and offer.lease_until > first_lease
    b.host.finish(offer.id, 3)
    await until(lambda: offer.exit_code is not None)
    await b.door.polled(2)
    await b.stop()
    assert (offer.state, offer.exit_code) == ("ended", 3)
    _listed_until_reported(b, offer.id, 3)
    executed = [line for line in b.lines(offer.id) if line["event"] == "executed"]
    assert [line["outcome"] for line in executed] == ["result"]
    assert b.logged("run.ended")[0]["exit_code"] == 3


async def test_cancel_stops_the_run_and_its_end_is_reported(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    b.door.cancel_run(offer.id)
    await until(lambda: offer.exit_code is not None)
    await b.door.polled(2)
    await b.stop()
    assert b.host.stopped == [offer.id], "stopped, its agent with it"
    # 128 plus SIGKILL's number, as a shell reports a process a signal ended.
    assert (offer.state, offer.exit_code) == ("cancelled", 137)
    _listed_until_reported(b, offer.id, 137)


async def test_a_cancel_while_docker_does_not_answer_is_asked_again_at_each_look_not_in_a_loop(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start(run_watch_s=0.05)
    await until(lambda: any(b.listed(offer.id)))
    b.host.unavailable = True  # Docker Desktop is stopped
    b.door.cancel_run(offer.id)
    await until(lambda: b.host.stop_attempts)
    await asyncio.sleep(0.5)
    # One attempt per look (every 0.05 s here), not one per turn of the event loop.
    assert 2 <= len(b.host.stop_attempts) <= 15, len(b.host.stop_attempts)
    assert offer.exit_code is None, "not reported as stopped while Docker did not stop it"
    b.host.unavailable = False  # Docker answers again: the run is stopped, and reported 137
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert b.host.stopped == [offer.id] and (offer.state, offer.exit_code) == ("cancelled", 137)


async def test_a_run_its_host_could_not_start_is_reported_125(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    # What Docker said names the run token: the daemon's log masks it, as it masks it everywhere.
    b.host.on_start = lambda run: setattr(b.host, "fail_start", f"docker: cannot start {run.run_token}")
    await b.start()
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert (offer.state, offer.exit_code) == ("ended", 125)
    assert b.host.attempts == [offer.id] and b.host.started == []
    executed = [line for line in b.lines(offer.id) if line["event"] == "executed"]
    assert [line["outcome"] for line in executed] == ["error"]
    (not_started,) = b.logged("run.not_started")
    assert offer.token is not None and offer.token not in daemon_log.getvalue()
    assert "docker: cannot start" in not_started["reason"]


async def test_a_run_not_started_is_reported_only_once_its_host_removed_what_it_made(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    """A `docker run` cut short may still create the runner's container, with both tokens: the platform hears
    125 only once the host has removed whatever it made."""
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    b.host.fail_start = "docker run timed out"
    b.host.unavailable = True  # and Docker stops answering
    await b.start(run_watch_s=0.02)
    await until(lambda: len(b.host.stop_attempts) >= 3)
    before = len(b.polls())
    await until(lambda: len(b.polls()) >= before + 2)
    assert offer.exit_code is None and b.host.stopped == []
    b.host.unavailable = False
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    assert b.host.stopped == [offer.id] and (offer.state, offer.exit_code) == ("ended", 125)


def _signed_offer(b: RunsBench, run_id: str, **plaintext: Any) -> dict[str, Any]:
    """An offer the door sealed to this instance and signed, handed whatever the runner announced."""
    sealed = b.door.sealed_run_for(b.instance_id, run_id, b.door.run_plaintext(run_id, **plaintext))
    signature = b.door.run_signature_for(run_id, b.instance_id, sealed)
    return {"id": run_id, "kind": "stage_run", "sealed": sealed, "signature": signature}


def _journalled(b: RunsBench) -> str:
    runs = b.state / "journal" / "runs.jsonl"
    return runs.read_text(encoding="utf-8") if runs.exists() else ""


async def test_an_offer_beyond_the_room_is_refused_busy(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log, max_concurrent=1)
    first = b.door.submit_run()
    await b.start()
    await until(lambda: any(b.listed(first.id)))
    # The door, or whoever sits on the path, hands a second offer to a runner that announced no room.
    b.door.hand_run_as_is(_signed_offer(b, "run-beyond-1"))
    await until(lambda: any(line["event"] == "refused" for line in b.lines("run-beyond-1")))
    await b.door.polled(2)
    await b.stop()
    assert b.host.attempts == [first.id], "the second was not started"
    assert not any(b.listed("run-beyond-1"))
    refused = [line for line in b.lines("run-beyond-1") if line["event"] == "refused"]
    assert [line["refusal"] for line in refused] == ["busy"]
    assert "run-beyond-1" in _journalled(b), "the door did send it: its refusal is journaled"


async def test_what_a_runner_takes_is_computed_at_each_poll(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    assert b.secrets is not None
    await b.start()
    await until(b.polls)
    assert b.polls()[-1]["runner"]["subscriptions"] == ["anthropic"]
    b.secrets.remove(SubscriptionProvider.ANTHROPIC)  # `personal logout claude`, the daemon running
    signed_out = len(b.polls())
    await until(lambda: len(b.polls()) >= signed_out + 2)
    assert b.polls()[-1]["runner"]["subscriptions"] == []
    # An offer for the provider it no longer holds, handed all the same, is not started.
    b.door.hand_run_as_is(_signed_offer(b, "run-signed-out-1"))
    await until(lambda: any(line["event"] == "refused" for line in b.lines("run-signed-out-1")))
    refused = [line for line in b.lines("run-signed-out-1") if line["event"] == "refused"]
    assert [line["refusal"] for line in refused] == ["unsupported_kind"] and b.host.attempts == []
    b.secrets.store(SubscriptionProvider.ANTHROPIC, TOKEN)  # signed in again
    signed_in = len(b.polls())
    await until(lambda: len(b.polls()) >= signed_in + 2)
    await b.stop()
    assert b.polls()[-1]["runner"]["subscriptions"] == ["anthropic"]


async def test_a_run_on_a_network_docker_does_not_keep_internal_is_reported_125_never_started(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    """S89-24 (plan decision D6): the docker host starts no run on a runs network Docker does not keep
    internal, before anything is created (`test_runhost_docker.py`). The daemon turns that refusal into a run
    not started: reported in the next poll with 125, never listed in `runs_running`, its audit line `error`;
    the platform hears it at once, not when its lease lapses."""
    from tranibor_outpost.runhost_docker import DockerRunHost

    from ._docker import Docker

    docker = Docker(tmp_path / "fake-docker")
    docker.network("bridge", internal=False)
    b = await runs_bench(tmp_path, daemon_log)
    b.host = DockerRunHost(image=IMAGE, network="bridge", docker=str(docker.path))  # type: ignore[assignment]
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: offer.exit_code is not None)
    await b.door.polled(2)
    await b.stop()

    assert (offer.state, offer.exit_code) == ("ended", 125)
    reported = [index for index, ended in enumerate(b.reported(offer.id)) if ended]
    assert len(reported) == 1, "reported once"
    assert b.reported(offer.id)[reported[0]] == [{"id": offer.id, "exit_code": 125}]
    # Listed, at most, while Docker is asked (which renews its lease); never once it is known not started.
    assert not any(b.listed(offer.id)[reported[0] :]), "a run that did not start is not said to run"
    executed = [line for line in b.lines(offer.id) if line["event"] == "executed"]
    assert [line["outcome"] for line in executed] == ["error"]
    assert [line["reason"] for line in b.logged("run.not_started")] == [
        "the runs network `bridge` is not internal: a run on it would reach the internet around its egress "
        "proxy. Name the personal installation's (`tranibor_runs`), or one created with `docker network "
        "create --internal`"
    ]
    assert docker.runs() == [], "no container was started"
    created = [call for call in docker.calls() if call["argv"][:2] == ["volume", "create"]]
    assert created == [], "no volume was created (the daemon's clean-up only removes, by name)"


async def test_a_runner_takes_no_more_runs_than_its_room(tmp_path: Path, daemon_log: io.StringIO) -> None:
    b = await runs_bench(tmp_path, daemon_log, max_concurrent=1)
    first, second = b.door.submit_run(), b.door.submit_run()
    await b.start()
    await until(lambda: len(b.host.started) == 1)
    await until(lambda: sum(b.listed(first.id)) >= 2)
    assert second.state == "offered" and b.polls()[-1]["runner"]["run_capacity"] == 0
    # A runner always waits on its poll, room or not: a full one does not poll in a tight loop.
    full = [poll for poll in b.polls() if poll["runner"]["run_capacity"] == 0]
    assert full and all(poll["wait_s"] > 0 for poll in full)
    b.host.finish(first.id, 0)
    await until(lambda: len(b.host.started) == 2)
    await b.stop()
    assert [run.id for run, _ in b.host.started] == [first.id, second.id]


# ───────────────────────── what never leaves the runner ─────────────────────────


async def test_the_tokens_are_in_no_file_of_the_state_dir_nor_the_audit_log(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run()
    await b.start()
    await until(lambda: b.host.started)
    b.host.finish(offer.id, 0)
    await until(lambda: offer.exit_code is not None)
    await b.stop()
    run, environment = b.host.started[0]
    assert offer.token is not None and run.run_token == offer.token
    # The runner gets both, by name (`test_runhost_docker.py`), and knows where it runs.
    assert environment["TRANIBOR_RUN_TOKEN"] == offer.token
    assert environment["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert environment["TRANIBOR_RUN_PLACE"] == f"outpost:{b.instance_id}"
    written = b.written()
    assert offer.id in written, "the journal and the audit log do name the run"
    assert offer.token not in written and TOKEN not in written
    assert offer.token not in daemon_log.getvalue() and TOKEN not in daemon_log.getvalue()


# ───────────────────────── what the daemon refuses ─────────────────────────

FORGERIES: dict[str, Callable[[FakeDoor, str, str, str], str | None]] = {
    "unsigned": lambda door, run_id, instance, sealed: None,
    "signed by a key the policy does not pin": lambda door, run_id, instance, sealed: door.run_signature_for(
        run_id, instance, sealed, signed_with=Ed25519PrivateKey.generate()
    ),
    "naming the pinned key, signed by another": lambda door, run_id, instance, sealed: door.run_signature_for(
        run_id, instance, sealed, signed_with=Ed25519PrivateKey.generate(), kid=door.public_key
    ),
    "signed for another instance": lambda door, run_id, instance, sealed: door.run_signature_for(
        run_id, "another-instance", sealed
    ),
    "signed for another offer": lambda door, run_id, instance, sealed: door.run_signature_for(
        "another-run", instance, sealed
    ),
    "a call's signature": lambda door, run_id, instance, sealed: door.signature_for(run_id, instance, sealed),
    "over another envelope": lambda door, run_id, instance, sealed: door.run_signature_for(
        run_id, instance, sealed[:-4] + "AAAA"
    ),
    "with a claim more": lambda door, run_id, instance, sealed: door.run_signature_for(
        run_id, instance, sealed, deadline="2099-01-01T00:00:00Z"
    ),
}


@pytest.mark.parametrize("forgery", list(FORGERIES))
async def test_an_unsigned_or_foreign_signed_run_is_refused(
    tmp_path: Path, daemon_log: io.StringIO, monkeypatch: pytest.MonkeyPatch, forgery: str
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    opened: list[str] = []
    real_open = identities.Identity.open

    def spy(self: identities.Identity, offer_id: str, sealed: str) -> dict[str, Any]:
        opened.append(offer_id)
        return real_open(self, offer_id, sealed)

    monkeypatch.setattr(identities.Identity, "open", spy)
    run_id = "run-forged-1"
    # Sealed to this instance: it would open, and it would be started.
    sealed = b.door.sealed_run_for(b.instance_id, run_id, b.door.run_plaintext(run_id))
    offer: dict[str, Any] = {"id": run_id, "kind": "stage_run", "sealed": sealed}
    signature = FORGERIES[forgery](b.door, run_id, b.instance_id, sealed)
    if signature is not None:
        offer["signature"] = signature
    b.door.hand_run_as_is(offer)
    await b.start()
    await until(lambda: b.lines(run_id))
    await b.door.polled(2)
    assert b.host.attempts == [], "not started"
    assert opened == [], "the envelope was not opened: its signature is checked first"
    assert not any(b.listed(run_id)), "never listed: its lease lapses"
    # One line, which names the class and nothing the envelope held: it was not opened.
    (line,) = b.lines(run_id)
    assert (line["event"], line["refusal"]) == ("refused", "signature_refused")
    assert "kind" not in line and "signed_by" not in line
    # Nothing is journaled: a forgery under a real offer's id does not make the journal refuse the real one.
    assert run_id not in _journalled(b)
    genuine = b.door.submit_run(run_id)
    await until(lambda: b.host.started)
    assert await b.stop() is Exit.STOPPED
    assert b.host.attempts == [run_id] and genuine.state == "claimed" and opened == [run_id]


def _offer(b: RunsBench, case: str) -> tuple[str, dict[str, Any]]:
    """An offer the door signed for this instance, whose content is not one this runner starts."""
    run_id = "run-odd-1"
    plaintext = b.door.run_plaintext(run_id)
    clear_kind = "stage_run"
    recipient = b.instance_id
    sealed: str | None = None
    if case == "sealed to another key":
        from tranibor_adapters import sealing

        other = identities.Identity(Ed25519PrivateKey.generate(), _x25519())
        sealed = sealing.seal(other.sealing_key, run_id, plaintext)
    elif case == "the envelope names another offer":
        plaintext |= {"id": "run-odd-2", "run_id": "run-odd-2"}
    elif case == "not an offer":
        plaintext = {"id": run_id, "kind": "stage_run", "hello": "world"}
    elif case == "the clear kind is not the envelope's":
        clear_kind = "conversation_turn"
    elif case == "a kind it does not run":
        plaintext = b.door.run_plaintext(run_id, kind="conversation_turn")
        clear_kind = "conversation_turn"
    elif case == "an isolation of a mode it does not run":
        plaintext |= {"isolation": "process"}
    elif case == "a provider it holds no sign-in for":
        plaintext |= {"provider": "google"}
    elif case == "a gateway run":
        plaintext = b.door.run_plaintext(run_id, credential="gateway", provider=None)
    if sealed is None:
        sealed = b.door.sealed_run_for(recipient, run_id, plaintext)
    signature = b.door.run_signature_for(run_id, b.instance_id, sealed)
    return run_id, {"id": run_id, "kind": clear_kind, "sealed": sealed, "signature": signature}


def _x25519() -> Any:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    return X25519PrivateKey.generate()


@pytest.mark.parametrize(
    ("case", "refusal"),
    [
        ("sealed to another key", "call_unreadable"),
        ("the envelope names another offer", "call_unreadable"),
        ("not an offer", "call_unreadable"),
        ("the clear kind is not the envelope's", "call_unreadable"),
        ("a kind it does not run", "unsupported_kind"),
        ("an isolation of a mode it does not run", "unsupported_kind"),
        ("a provider it holds no sign-in for", "unsupported_kind"),
        # In phase A a runner takes subscription runs only (ADR 0262 §9): it repeats the door's rule.
        ("a gateway run", "unsupported_kind"),
    ],
)
async def test_an_offer_signed_by_the_door_that_this_runner_cannot_start_is_refused(
    tmp_path: Path, daemon_log: io.StringIO, case: str, refusal: str
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    run_id, offer = _offer(b, case)
    b.door.hand_run_as_is(offer)
    b.door.hand_run_as_is(offer)  # handed twice: the journal decides the second time
    await b.start()
    await until(lambda: len(b.lines(run_id)) >= 3)
    await b.stop()
    assert b.host.attempts == [] and not any(b.listed(run_id))
    received, refused, again = b.lines(run_id)[:3]
    assert received["event"] == "received" and received["signed_by"] == b.door.public_key
    assert (refused["event"], refused["refusal"]) == ("refused", refusal)
    assert again["event"] == "replayed"


# ───────────────────────── the native mode ─────────────────────────


async def test_a_native_runner_announces_native_and_takes_only_a_process_offer(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log, mode="native")
    b.host = FakeRunHost("native")
    docker_offer = b.door.submit_run(isolation="container")
    native_offer = b.door.submit_run(isolation="process")
    await b.start()
    await until(lambda: len(b.host.started) == 1)
    await b.stop()
    assert b.polls()[0]["runner"]["modes"] == ["native"]
    [(run, _)] = b.host.started
    assert run.id == native_offer.id and run.isolation == "process"
    assert docker_offer.state == "offered", "the door never hands a `container` offer to a native runner"


async def test_a_docker_runner_is_never_handed_a_process_offer(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run(isolation="process")
    await b.start()
    await b.door.polled(3)
    await b.stop()
    assert b.host.attempts == [] and offer.state == "offered"


# ───────────────────────── what the policy says ─────────────────────────


def _faults(tmp_path: Path, document: dict[str, Any]) -> list[str]:
    with pytest.raises(policies.PolicyError) as refused:
        policies.parse(yaml.safe_dump(document), tmp_path / "policy.yaml")
    return refused.value.faults


def test_native_mode_is_a_mode_the_daemon_serves_off_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(policies.sys, "platform", "linux")
    document = runs_policy(FakeDoor(personal=True), tmp_path, mode="native")
    assert policies.parse(yaml.safe_dump(document), tmp_path / "policy.yaml").runs.mode == "native"  # type: ignore[union-attr]


def test_native_mode_is_refused_on_windows_with_a_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(policies.sys, "platform", "win32")
    faults = _faults(tmp_path, runs_policy(FakeDoor(personal=True), tmp_path, mode="native"))
    (fault,) = [fault for fault in faults if fault.startswith("runs.mode:")]
    assert "Windows" in fault and "WSL2" in fault


def test_a_runner_serves_no_endpoint(tmp_path: Path) -> None:
    door = FakeDoor(personal=True)
    document = runs_policy(door, tmp_path)
    document["endpoints"] = {"tracker": {"url": "http://tracker.internal/mcp", "tools": []}}
    faults = _faults(tmp_path, document)
    assert any(fault.startswith("runs.enabled:") and "endpoints" in fault for fault in faults)


@pytest.mark.parametrize("network", ["host", "none", "bridge", "default", "HOST"])
def test_a_network_that_shares_the_machines_or_reaches_out_unproxied_is_refused(
    tmp_path: Path, network: str
) -> None:
    """With `host` the agent's container would share the machine's loopback, where the door and the internal
    API listen; `bridge` and `default` reach outside without the egress proxy (ADR 0262 §10)."""
    faults = _faults(tmp_path, runs_policy(FakeDoor(personal=True), tmp_path, network=network))
    (fault,) = [fault for fault in faults if fault.startswith("runs.network:")]
    assert network in fault and "internal" in fault


def test_runs_switched_off_is_an_outpost_of_tools(tmp_path: Path) -> None:
    door = FakeDoor()
    document = runs_policy(door, tmp_path, enabled=False)
    policy = policies.parse(yaml.safe_dump(document), tmp_path / "policy.yaml")
    assert (protocol_of(policy), capabilities_of(policy)) == (1, ["tools"])


def test_a_native_runner_has_no_docker_network_to_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The network is Docker's: a native policy that names one of its own networks, or keeps the default,
    parses; the same name under `docker` is a fault."""
    monkeypatch.setattr(policies.sys, "platform", "linux")
    door = FakeDoor(personal=True)
    for network in ("bridge", "host"):
        document = runs_policy(door, tmp_path, mode="native", network=network)
        assert policies.parse(yaml.safe_dump(document), tmp_path / "policy.yaml").runs.mode == "native"  # type: ignore[union-attr]
        faults = _faults(tmp_path, runs_policy(door, tmp_path, mode="docker", network=network))
        assert [fault for fault in faults if fault.startswith("runs.network:")], network
    default = runs_policy(door, tmp_path, mode="native")
    assert policies.parse(yaml.safe_dump(default), tmp_path / "policy.yaml").runs.mode == "native"  # type: ignore[union-attr]
