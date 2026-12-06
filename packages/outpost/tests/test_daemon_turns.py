# SPDX-License-Identifier: Apache-2.0
"""S89-39: the daemon hands a `conversation_turn` offer to `serve-turn` and stops it on cancel (ADR 0262 §11,
ADR 0264 §10).

A turn is an offer of the runs lane like a stage's run: the same verification, the same journal, the same
lease and the same capacity. What is the turn's own, and what these tests hold:

- the runner announces the kind, and a turn counts in the room it reports and takes;
- the turn token travels in the environment of the runner's container, never in an argument, and the
  container's command is `serve-turn`, not `run` (the daemon of an organisation's outpost, and a stage's run,
  are unchanged);
- the offer is listed in `runs_running` for as long as the container lives, and its end is reported with the
  exit code `serve-turn` chose;
- a cancel is a SIGTERM (`docker stop`), which `serve-turn` answers by cancelling the CLI and posting the turn
  cancelled, then removed with its secrets: a stage's run is still removed at once;
- an offer whose kind this runner does not run, or whose envelope says another kind, is refused and never
  started.

The lane runs against the fake door and `FakeRunHost`; the docker host against a scripted `docker`.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_contracts.outpost import OutpostRun
from tranibor_outpost import runs
from tranibor_outpost.runhost_docker import DockerRunHost
from tranibor_outpost.secrets import VendorSecrets, child_environment

from ._docker import NETWORK, Docker
from .test_daemon_runs import TOKEN, runs_bench, until

TURN_ID = "turn-c0a8e3f1-6b2d-4e57-9a14-2f7d5c9b8e60-3"
TURN_TOKEN = "eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ0dXJuLTMifQ." + "T" * 86


def _turn(turn_id: str = TURN_ID, **changed: Any) -> OutpostRun:
    return OutpostRun.model_validate(
        {
            "id": turn_id,
            "kind": "conversation_turn",
            "conversation_id": "c0a8e3f1-6b2d-4e57-9a14-2f7d5c9b8e60",
            "turn_id": turn_id,
            "api_url": "http://edge.runs.internal:8080",
            "run_token": TURN_TOKEN,
            "env": {"TRANIBOR_ENV": "personal"},
            "credential": "subscription",
            "provider": "anthropic",
            "isolation": "container",
            "lease_s": 60,
            "max_minutes": 10,
            **changed,
        }
    )


def _environment(tmp_path: Path, run: OutpostRun) -> dict[str, str]:
    secrets = VendorSecrets(tmp_path / "state", None)
    secrets.store(SubscriptionProvider.ANTHROPIC, TOKEN)
    return child_environment(run, outpost="instance-1", secrets=secrets)


def _pairs(argv: list[str]) -> list[str]:
    return [argv[index + 1] for index, arg in enumerate(argv[:-1]) if arg == "--env"]


# ───────────────────────── the lane ─────────────────────────


async def test_a_runner_announces_the_turn_kind_and_a_turn_takes_its_room(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log, max_concurrent=1)
    await b.start()
    await b.door.polled(2)
    assert b.polls()[0]["runner"]["offer_kinds"] == ["stage_run", "conversation_turn"]
    assert b.polls()[0]["runner"]["run_capacity"] == 1
    offer = b.door.submit_run(TURN_ID, kind="conversation_turn")
    await until(lambda: any(b.listed(offer.id)))
    await b.door.polled(3)
    # While the turn lives, its room is taken: the runner says so, and is handed nothing more.
    assert b.polls()[-1]["runner"]["run_capacity"] == 0
    other = b.door.submit_run("turn-second-1", kind="conversation_turn")
    await b.door.polled(3)
    await b.stop()
    assert b.host.attempts == [TURN_ID] and other.state == "offered"


async def test_a_turn_is_started_with_its_token_in_the_environment_and_stays_listed_while_it_lives(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run(TURN_ID, kind="conversation_turn")
    await b.start()
    await until(lambda: b.host.started)
    ((run, environment),) = b.host.started
    assert run.kind.value == "conversation_turn" and run.turn_id == TURN_ID
    # What `serve-turn` reads: the turn's id, its API, its token, the subscription's token for the vendor's
    # CLI, and the run's place; the token is a variable, never a word of a command line.
    assert environment["TRANIBOR_RUN_ID"] == TURN_ID
    assert environment["TRANIBOR_RUN_TOKEN"] == run.run_token
    assert environment["TRANIBOR_RUN_CREDENTIAL"] == "subscription"
    assert environment["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    # Listed in every poll while the container lives, its lease renewed by each.
    await until(lambda: sum(b.listed(offer.id)) >= 3)
    assert offer.state == "claimed"
    b.host.finish(TURN_ID, 0)
    await until(lambda: offer.exit_code is not None)
    await b.door.polled(2)
    await b.stop()
    assert (offer.state, offer.exit_code) == ("ended", 0)
    # Nothing of either token reaches a file the daemon writes.
    written = b.written()
    assert run.run_token not in written and TOKEN not in written
    assert {line["kind"] for line in b.lines(TURN_ID) if "kind" in line} == {"conversation_turn"}


async def test_cancelling_a_turn_stops_it_and_reports_its_end(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    offer = b.door.submit_run(TURN_ID, kind="conversation_turn")
    await b.start()
    await until(lambda: any(b.listed(offer.id)))
    b.door.cancel_run(offer.id)
    await until(lambda: offer.exit_code is not None)
    await b.door.polled(2)
    await b.stop()
    assert b.host.stopped == [TURN_ID]
    assert offer.state == "cancelled"


async def test_a_runner_that_does_not_run_turns_refuses_one_and_starts_nothing(
    tmp_path: Path, daemon_log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_contracts.enums import OfferKind

    monkeypatch.setattr(runs, "OFFER_KINDS", (OfferKind.STAGE_RUN,))
    b = await runs_bench(tmp_path, daemon_log)
    plaintext = b.door.run_plaintext(TURN_ID, kind="conversation_turn")
    sealed = b.door.sealed_run_for(b.instance_id, TURN_ID, plaintext)
    signature = b.door.run_signature_for(TURN_ID, b.instance_id, sealed)
    b.door.hand_run_as_is(
        {"id": TURN_ID, "kind": "conversation_turn", "sealed": sealed, "signature": signature}
    )
    await b.start()
    await until(lambda: len(b.lines(TURN_ID)) >= 2)
    await b.stop()
    assert b.host.attempts == [] and not any(b.listed(TURN_ID))
    assert [line["event"] for line in b.lines(TURN_ID)][:2] == ["received", "refused"]
    assert b.lines(TURN_ID)[1]["refusal"] == "unsupported_kind"


async def test_an_envelope_of_a_kind_nobody_knows_is_refused_unread(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    b = await runs_bench(tmp_path, daemon_log)
    plaintext = b.door.run_plaintext("run-odd-9") | {"kind": "shell_command"}
    sealed = b.door.sealed_run_for(b.instance_id, "run-odd-9", plaintext)
    signature = b.door.run_signature_for("run-odd-9", b.instance_id, sealed)
    b.door.hand_run_as_is({"id": "run-odd-9", "kind": "stage_run", "sealed": sealed, "signature": signature})
    await b.start()
    await until(lambda: len(b.lines("run-odd-9")) >= 2)
    await b.stop()
    assert b.host.attempts == []
    assert b.lines("run-odd-9")[1]["refusal"] == "call_unreadable"


# ───────────────────────── the docker host ─────────────────────────


async def test_a_turn_container_runs_serve_turn_with_its_token_by_name_never_in_argv(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    run = _turn()
    await host.start(run, _environment(tmp_path, run))

    every_argument = "\n".join(" ".join(call["argv"]) for call in docker.calls())
    assert TURN_TOKEN not in every_argument and TOKEN not in every_argument
    (runner,) = docker.runs()  # the CLI runs in the runner: no launcher container beside it
    argv = runner["argv"]
    assert argv[-2:] == ["registry.example/runner:1", "serve-turn"]
    named = _pairs(argv)
    assert {"TRANIBOR_RUN_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} <= set(named)
    assert runner["env"]["TRANIBOR_RUN_TOKEN"] == TURN_TOKEN
    assert runner["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert f"TRANIBOR_RUN_ID={TURN_ID}" in named
    assert "TRANIBOR_TURN_STATE_DIR=/tmp/tranibor-turns" in named
    assert not [pair for pair in named if pair.startswith("TRANIBOR_RUNNER_AGENT_ISOLATION")]
    assert argv[argv.index("--network") + 1] == NETWORK
    # The name is written as a literal on purpose: what reads the label must find this exact name.
    labels = [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]
    assert "tranibor.offer-kind=conversation_turn" in labels


async def test_a_cancelled_turn_gets_a_sigterm_and_its_own_exit_code_a_stage_run_is_removed_at_once(
    tmp_path: Path,
) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    turn = _turn()
    await host.start(turn, _environment(tmp_path, turn))
    code = await host.stop(TURN_ID)
    name = host._executor.container(TURN_ID)
    # `docker stop` sends SIGTERM and waits, which `serve-turn` answers by posting the turn cancelled.
    stops = docker.argvs("stop")
    assert len(stops) == 1 and stops[0][-1] == name and "--time" in stops[0]
    assert stops[0][stops[0].index("--time") + 1] == "10", "the SIGTERM grace is ten seconds"
    timeouts: list[float] = []
    real_command = host._executor.command

    async def spy(*args: str, timeout_s: float = 120.0) -> tuple[int, str, str]:
        if args and args[0] == "stop":
            timeouts.append(timeout_s)
        return await real_command(*args, timeout_s=timeout_s)

    host._executor.command = spy  # type: ignore[method-assign]
    second = _turn("turn-c0a8e3f1-6b2d-4e57-9a14-2f7d5c9b8e60-4")
    await host.start(second, _environment(tmp_path, second))
    await host.stop(second.id)
    assert len(timeouts) == 1 and timeouts[0] > 10, "the subprocess outlives the docker stop grace"
    host._executor.command = real_command  # type: ignore[method-assign]
    assert not docker.argvs("kill"), "no SIGKILL first"
    first_stop = next(i for i, c in enumerate(docker.calls()) if c["argv"][0] == "stop")
    first_rm = next(i for i, c in enumerate(docker.calls()) if c["argv"][0] == "rm")
    assert first_stop < first_rm
    assert code == 0, "the exit code serve-turn chose, not a SIGKILL's 137"
    assert docker.containers() == {} and docker.world()["volumes"] == []

    stage = OutpostRun.model_validate(
        json.loads(_turn().model_dump_json())
        | {"id": "run-s", "kind": "stage_run", "run_id": "run-s", "conversation_id": None, "turn_id": None}
    )
    await host.start(stage, _environment(tmp_path, stage))
    assert await host.stop("run-s") == 137
    assert len(docker.argvs("stop")) == 2, (
        "a stage's run is not given a SIGTERM first (only the two turns' stops)"
    )
    stage_run = next(
        c["argv"] for c in docker.calls() if c["argv"][0] == "run" and "run-s" in " ".join(c["argv"])
    )
    assert not [a for a in stage_run if "offer-kind" in a], "a stage's run carries no kind label"


async def test_a_turn_that_ignores_sigterm_is_removed_after_the_grace(tmp_path: Path) -> None:
    docker = Docker(tmp_path / "docker")
    host = DockerRunHost(image="registry.example/runner:1", network=NETWORK, docker=str(docker.path))
    turn = _turn()
    await host.start(turn, _environment(tmp_path, turn))
    import os

    os.environ["FAKE_DOCKER_STOP_KEEPS_RUNNING"] = "1"
    try:
        assert await host.stop(TURN_ID) == 137
    finally:
        del os.environ["FAKE_DOCKER_STOP_KEEPS_RUNNING"]
    assert docker.containers() == {}
