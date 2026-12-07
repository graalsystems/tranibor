# SPDX-License-Identifier: Apache-2.0
"""`tranibor-outpost enrol | run | doctor`, as an operator types them.

The door is the fake one, served over HTTP on the loopback by a thread, and the commands run as they
would on a machine: they read a policy file, write a state directory, and print.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_contracts.outpost import FINGERPRINT_PATTERN, OutpostRun
from tranibor_outpost import __version__, cli, logs, runhost_docker
from tranibor_outpost import identity as identities
from tranibor_outpost import policy as policies
from tranibor_outpost import secrets as vendor_secrets
from tranibor_outpost.awake import Awake
from tranibor_outpost.cli import app
from tranibor_outpost.daemon import Daemon
from tranibor_outpost.fakes import FakeDoor
from tranibor_outpost.journal import Journal
from tranibor_outpost.runhost_docker import DockerRunHost
from tranibor_outpost.settings import Settings
from typer.testing import CliRunner

from ._bench import policy_document, private_spellings, write_policy
from ._docker import Docker
from ._wire import Background, closed_port

FINGERPRINT = re.compile(FINGERPRINT_PATTERN.strip("^$"))


class Machine:
    """One operator's machine: a policy file, a state directory, and the door it dials."""

    def __init__(self, root: Path, background: Background) -> None:
        self.root = root
        self.door = FakeDoor()
        self.door.origin = background.serve(self.handle)
        self.rewrite: Any = None
        self.policy = write_policy(root, policy_document(self.door, root))
        self.state = root / "state"
        self.runner = CliRunner()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        response = await self.door.handle(request)
        return self.rewrite(response) if self.rewrite else response

    def run(self, *arguments: str, **more: Any) -> Any:
        base = ["--policy", str(self.policy), "--state-dir", str(self.state)]
        return self.runner.invoke(app, [*base, *arguments], **more)


@pytest.fixture
def machine(tmp_path: Path) -> Iterator[Machine]:
    background = Background()
    try:
        yield Machine(tmp_path, background)
    finally:
        background.close()


#: A terminal's styling sequence (colour, bold), as the help prints them on a terminal.
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def test_the_command_has_three_verbs_and_says_its_version() -> None:
    runner = CliRunner()
    helped = runner.invoke(app, ["--help"])
    assert helped.exit_code == 0
    # The help is styled where the terminal is said to take it (a CI runner forces it): the verbs
    # are read from the text, without its escape sequences.
    text = ANSI.sub("", helped.output)
    for verb in ("enrol", "run", "doctor"):
        assert re.search(rf"^\W*{verb}\b", text, re.M), verb
    assert "only dials out" in " ".join(text.split())
    assert (
        runner.invoke(app, ["--version"]).output.strip()
        == f"tranibor-outpost {__version__} (protocol 1, 2 for a person's runner)"
    )
    # Nothing that would make the daemon fetch or run something: no such verb exists (ADR 0147 §9).
    assert not re.search(r"upgrade|update|install|exec", text, re.I)


def test_enrol_makes_the_keys_and_prints_the_fingerprint_a_person_compares(machine: Machine) -> None:
    result = machine.run("enrol", "--token", machine.door.enrolment_token())
    assert result.exit_code == 0, result.output
    own = identities.load(machine.state / "identity")
    assert FINGERPRINT.findall(result.output) == [own.fingerprint]
    (instance,) = machine.door.instances.values()
    assert instance.status == "pending" and instance.fingerprint == own.fingerprint
    assert f"instance {instance.id} of outpost acme/factory-floor: pending" in result.output
    assert (
        "Approve the instance in the console only if the fingerprint shown there is this one."
        in result.output
    )
    # The person compares, and approves: with another fingerprint nothing is approved.
    with pytest.raises(ValueError, match="not this instance's"):
        machine.door.approve(instance.id, "SHA256:" + "A" * 43)
    machine.door.approve(instance.id, FINGERPRINT.findall(result.output)[0])
    # Keys only the daemon reads, and a record of the enrolment beside them.
    assert stat.S_IMODE((machine.state / "identity").stat().st_mode) == 0o700
    assert stat.S_IMODE((machine.state / "identity" / "signing.key").stat().st_mode) == 0o600
    enrolment = identities.load_enrolment(machine.state / "identity")
    assert enrolment is not None and enrolment.instance_id == instance.id
    assert (enrolment.organisation, enrolment.outpost) == ("acme", "factory-floor")
    assert not any(spelling in result.output for spelling in private_spellings(machine.state / "identity"))
    # What left the machine: the public halves, and two facts for the person who approves.
    sent = json.loads(machine.door.received[0][2])
    assert sent["signing_key"] == own.signing_key and sent["sealing_key"] == own.sealing_key
    assert set(sent["facts"]) == {"hostname", "platform"} and set(instance.facts) == {"hostname", "platform"}


def test_enrol_again_keeps_the_keys_it_has(machine: Machine) -> None:
    """A daemon whose first answer was lost on the way enrols again as the same instance."""
    first = machine.run("enrol", "--token", machine.door.enrolment_token(), "--no-facts")
    second = machine.run(
        "enrol", "--token-file", str(_file(machine.root / "token", machine.door.enrolment_token()))
    )
    assert first.exit_code == 0 and second.exit_code == 0, second.output
    assert FINGERPRINT.findall(first.output) == FINGERPRINT.findall(second.output)
    assert "The keys were made on this machine." in first.output
    assert "The keys this machine already had were enrolled." in second.output
    assert len(machine.door.instances) == 1
    assert json.loads(machine.door.received[0][2]).get("facts") == {}, "`--no-facts` sends none"


def _file(path: Path, content: str) -> Path:
    path.write_text(content + "\n", encoding="utf-8")
    return path


def test_enrol_prints_the_fingerprint_of_its_own_key_never_the_one_the_answer_echoes(
    machine: Machine,
) -> None:
    """The enrolment's answer is not signed: whoever sits on the path can rewrite what it echoes."""
    echoed = "SHA256:" + "B" * 43

    def rewritten(response: httpx.Response) -> httpx.Response:
        if response.status_code != 201:
            return response
        headers = {"Outpost-Nonce": response.headers["Outpost-Nonce"]}
        return httpx.Response(201, json=response.json() | {"fingerprint": echoed}, headers=headers)

    machine.rewrite = rewritten
    result = machine.run("enrol", "--token", machine.door.enrolment_token())
    assert result.exit_code == 0
    own = identities.load(machine.state / "identity")
    printed = result.stdout.split("Fingerprint of this instance's signing key:")[1]
    assert FINGERPRINT.findall(printed) == [own.fingerprint] and echoed not in result.stdout
    assert "WARNING" in result.stderr and "do not approve" in result.stderr


def test_enrol_says_why_the_door_refused(machine: Machine) -> None:
    refused = machine.run("enrol", "--token", "a-token-nobody-issued-000")
    assert refused.exit_code == 1 and "invalid_enrolment_token" in refused.stderr
    machine.door.serve(current=3, minimum=2)
    old = machine.run("enrol", "--token", machine.door.enrolment_token())
    assert old.exit_code == 1 and "protocol_unsupported" in old.stderr
    no_token = machine.run("enrol")
    assert no_token.exit_code == 2 and "no enrolment token" in no_token.stderr


@pytest.mark.parametrize("verb", ["enrol", "run"])
def test_the_daemon_does_not_start_on_an_invalid_policy_door_keys_included(
    machine: Machine, verb: str
) -> None:
    document = policy_document(machine.door, machine.root)
    del document["door_keys"]
    write_policy(machine.root, document)
    result = machine.run(verb, *(["--token", machine.door.enrolment_token()] if verb == "enrol" else []))
    assert result.exit_code == 2
    assert "is not a valid policy" in result.stderr and "door_keys: is required" in result.stderr
    assert not (machine.state / "identity").exists() and machine.door.received == []

    write_policy(machine.root, policy_document(machine.door, machine.root) | {"door_keys": ["not-a-key"]})
    result = machine.run(verb, *(["--token", machine.door.enrolment_token()] if verb == "enrol" else []))
    assert result.exit_code == 2 and "door_keys.0" in result.stderr and machine.door.received == []


def test_run_does_not_start_without_an_enrolled_identity_it_can_call_its_own(machine: Machine) -> None:
    nothing = machine.run("run")
    assert nothing.exit_code == 2 and "tranibor-outpost enrol" in nothing.stderr
    identities.create(machine.state / "identity")
    never_enrolled = machine.run("run")
    assert never_enrolled.exit_code == 2 and "never enrolled" in never_enrolled.stderr
    (machine.state / "identity" / "signing.key").chmod(0o644)
    exposed = machine.run("run")
    assert exposed.exit_code == 2 and "open to others" in exposed.stderr
    assert not any(verb == "poll" for verb, _, _ in machine.door.received)


def test_doctor_prints_one_line_per_check_and_fails_when_one_does(machine: Machine) -> None:
    # The alias's server is not there (nothing listens on its port): that one check fails, and the
    # others say what they saw.
    nowhere = f"http://127.0.0.1:{closed_port()}/mcp"
    write_policy(machine.root, policy_document(machine.door, machine.root, url=nowhere))
    result = machine.run("doctor")
    assert result.exit_code == 1
    lines = {
        line.split()[1]: line for line in result.output.splitlines() if line.startswith(("ok", "skipped"))
    }
    assert set(lines) == {
        "policy",
        "identity",
        "subscription",
        "records",
        "dns",
        "proxy",
        "tls",
        "door",
        "clock",
    }
    assert (
        lines["policy"].startswith("ok")
        and lines["door"].startswith("ok")
        and lines["clock"].startswith("ok")
    )
    assert lines["tls"].startswith("skipped") and "plain `http`" in lines["tls"]
    assert (
        "FAILED  endpoint tracker" in result.output and "-> check its `url` and its `auth`" in result.output
    )
    as_json = json.loads(machine.run("doctor", "--json").output)
    assert as_json["ok"] is False and [check["name"] for check in as_json["checks"]][-1] == "endpoint tracker"
    # It took nobody's place at the door: it signed nothing.
    assert machine.door.received and all(claims is None for _, claims, _ in machine.door.received)

    write_policy(machine.root, policy_document(machine.door, machine.root) | {"door_keys": []})
    broken = machine.run("doctor")
    assert broken.exit_code == 1 and "FAILED  policy" in broken.output and "door_keys" in broken.output


# ───────────────────────── a person's runner (S89-25) ─────────────────────────

#: What `claude setup-token` prints: an OAuth token of a Claude subscription.
CLAUDE_TOKEN = "sk-ant-oat01-" + "Kc3" * 30
#: The runs network the runner's policy names: not the default, so that a host on another is seen.
RUNS_NETWORK = "my_runs"


def _runner(machine: Machine, **runs: Any) -> None:
    """The machine becomes a person's own runner: its door is a person's, its policy enables runs."""
    origin = machine.door.origin
    machine.door = FakeDoor(personal=True)
    machine.door.origin = origin
    document = {
        "control_plane": origin,
        "door_keys": [machine.door.public_key],
        "endpoints": {},
        "runs": {
            "enabled": True,
            "mode": "docker",
            "max_concurrent": 1,
            "image": "registry.example/tranibor-runner:1",
            "network": RUNS_NETWORK,
            **runs,
        },
        "audit": {"file": str(machine.root / "log" / "audit.jsonl")},
    }
    machine.policy = write_policy(machine.root, document)


def _docker_on_path(machine: Machine, monkeypatch: pytest.MonkeyPatch, *, internal: bool = True) -> Docker:
    """A scripted `docker` first on the PATH, holding the runs network the policy names."""
    docker = Docker(machine.root / "bin")
    docker.network(RUNS_NETWORK, internal=internal)
    monkeypatch.setenv("PATH", f"{docker.path.parent}{os.pathsep}{os.environ.get('PATH', '')}")
    return docker


def test_a_runners_enrolment_speaks_protocol_2_and_announces_runs(machine: Machine) -> None:
    _runner(machine)
    result = machine.run("enrol", "--token", machine.door.enrolment_token())
    assert result.exit_code == 0, result.output
    sent = json.loads(next(body for verb, _, body in machine.door.received if verb == "enrol"))
    assert (sent["protocol"], sent["capabilities"]) == (2, ["runs"])


def test_run_serves_a_persons_runner_on_its_policys_network(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _runner(machine)
    docker = _docker_on_path(machine, monkeypatch)
    assert machine.run("enrol", "--token", machine.door.enrolment_token()).exit_code == 0
    (instance,) = machine.door.instances.values()
    machine.door.approve(instance.id, instance.fingerprint)
    monkeypatch.setattr(vendor_secrets, "system_keychain", lambda: None)
    vendor_secrets.VendorSecrets(machine.state, None).store(SubscriptionProvider.ANTHROPIC, CLAUDE_TOKEN)
    served: list[Daemon] = []

    class Served(Daemon):
        def __init__(self, **keywords: Any) -> None:
            super().__init__(**keywords)
            served.append(self)

    monkeypatch.setattr(cli, "Daemon", Served)
    settings = Settings(machine.policy, machine.state)
    logs.configure("DEBUG")  # the enrolment's runner closed the output its log was given

    async def until_polled() -> int:
        task = asyncio.create_task(
            cli._serve(
                settings,
                policies.load(machine.policy),
                identities.load(settings.identity_dir),
                instance.id,
                1.0,
            )
        )
        async with asyncio.timeout(10):
            while not machine.door.poll_documents:
                await asyncio.sleep(0.01)
        served[0].stop()
        code = await task
        await asyncio.sleep(4 * machine.door.max_wait_s)  # the poll it left answers before the door closes
        return code

    assert asyncio.run(until_polled()) == 0
    poll = machine.door.poll_documents[0]
    assert (poll["protocol"], poll["capabilities"]) == (2, ["runs"])
    assert poll["runner"]["modes"] == ["docker"] and poll["runner"]["subscriptions"] == ["anthropic"]
    host = served[0].runs.host if served[0].runs is not None else None
    assert isinstance(host, DockerRunHost) and host.network == RUNS_NETWORK
    assert ["network", "inspect", RUNS_NETWORK] in docker.argvs("network")
    assert served[0].runs is not None and isinstance(served[0].runs._awake, Awake), "S89-53: a real Awake"


@pytest.mark.parametrize(
    ("case", "said"),
    [
        ("a network that reaches outside", "not internal"),
        ("no such network", "does not exist"),
        ("no published image for this release", "runs.image"),
    ],
)
def test_run_does_not_serve_a_runner_it_cannot_keep_in(
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    case: str,
    said: str,
) -> None:
    _runner(machine, **({"image": None} if case == "no published image for this release" else {}))
    docker = _docker_on_path(machine, monkeypatch, internal=case != "a network that reaches outside")
    if case == "no such network":
        docker.forget_network(RUNS_NETWORK)
    monkeypatch.setattr(runhost_docker, "__version__", "0.0.0+local")
    own = identities.create(machine.state / "identity")
    settings = Settings(machine.policy, machine.state)

    async def refused() -> int | None:
        """What `run` exits with, None when it is still serving: a daemon that serves never returns, and a
        test of its refusal fails on the bound, not on the CI job's own timeout."""
        try:
            async with asyncio.timeout(10):
                return await cli._serve(settings, policies.load(machine.policy), own, "instance-1", 1.0)
        except TimeoutError:
            return None

    code = asyncio.run(refused())
    assert code is not None, f"{case}: it served on a network it cannot keep the agent in"
    assert code == cli.CANNOT_START
    assert said in capsys.readouterr().err
    assert not any(verb == "poll" for verb, _, _ in machine.door.received), "it never polled"


def test_signing_out_on_a_runner_removes_the_ended_runs_that_hold_the_token(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _runner(machine)
    docker = _docker_on_path(machine, monkeypatch)
    monkeypatch.setattr(vendor_secrets, "system_keychain", lambda: None)
    kept = vendor_secrets.VendorSecrets(machine.state, None)
    kept.store(SubscriptionProvider.ANTHROPIC, CLAUDE_TOKEN)
    host = DockerRunHost(image="registry.example/runner:1", network=RUNS_NETWORK)
    for run_id in ("run-ended", "run-live"):
        run = OutpostRun.model_validate(FakeDoor(personal=True).run_plaintext(run_id))
        asyncio.run(host.start(run, vendor_secrets.child_environment(run, outpost="i-1", secrets=kept)))
    ended = host._executor.container("run-ended")
    docker.set(ended, Status="exited", Running=False, ExitCode=0)  # it ended while no daemon watched it
    result = machine.run("personal", "logout", "claude")
    assert result.exit_code == 0, result.output
    assert "Signed out of claude." in result.output
    assert "Removed 1 ended run(s)" in result.output and "1 run(s) still running" in result.output
    live = host._executor.container("run-live")
    assert set(docker.containers()) == {live, f"{live}-agent"}, (
        "the run still running, and its agent, are kept"
    )


def _ended_runs(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, *run_ids: str
) -> tuple[Docker, DockerRunHost]:
    """A runner signed in to Claude whose Docker holds these runs' containers, each one ended."""
    _runner(machine)
    docker = _docker_on_path(machine, monkeypatch)
    monkeypatch.setattr(vendor_secrets, "system_keychain", lambda: None)
    kept = vendor_secrets.VendorSecrets(machine.state, None)
    kept.store(SubscriptionProvider.ANTHROPIC, CLAUDE_TOKEN)
    host = DockerRunHost(image="registry.example/runner:1", network=RUNS_NETWORK)
    for run_id in run_ids:
        run = OutpostRun.model_validate(FakeDoor(personal=True).run_plaintext(run_id))
        asyncio.run(host.start(run, vendor_secrets.child_environment(run, outpost="i-1", secrets=kept)))
        docker.set(host._executor.container(run_id), Status="exited", Running=False, ExitCode=3)
    return docker, host


def _journal_that_started(machine: Machine, run_id: str) -> Journal:
    """The journal of a daemon that started `run_id` and has not read its end yet, still held, as a running
    daemon holds it: the caller closes it."""
    journal = Journal(Settings(machine.policy, machine.state).journal_dir)

    async def started() -> None:
        await journal.open(time.time())
        await journal.take_run(run_id, keep_until=time.time() + 3600)
        await journal.start_run(run_id)

    asyncio.run(started())
    return journal


def test_signing_out_leaves_a_running_daemon_the_ended_runs_it_has_yet_to_read(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker, host = _ended_runs(machine, monkeypatch, "run-ended", "run-other")
    journal = _journal_that_started(machine, "run-ended")
    try:
        result = machine.run("personal", "logout", "claude")
    finally:
        journal.close()
    assert result.exit_code == 0, result.output
    ended, other = host._executor.container("run-ended"), host._executor.container("run-other")
    assert ended in docker.containers(), (
        "a run the running daemon holds and has not read the end of is left to it: removed here, it would be "
        "lost, and the platform would never receive its exit code"
    )
    assert other not in docker.containers(), "a run the journal does not hold is removed"
    assert "Removed 1 ended run(s)" in result.output
    assert "1 ended run(s) the running daemon has yet to read" in result.output
    read = asyncio.run(host.state("run-ended"))
    assert read.exit_code == 3, "the daemon reads its exit code, then removes it"
    assert ended not in docker.containers()


def test_signing_out_with_no_daemon_running_removes_the_ended_runs_its_journal_holds(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker, host = _ended_runs(machine, monkeypatch, "run-ended")
    _journal_that_started(machine, "run-ended").close()  # the daemon stopped: nobody reads its end now
    lock = Settings(machine.policy, machine.state).journal_dir / "lock"
    monkeypatch.setenv("FAKE_DOCKER_PROBE_LOCK", str(lock))
    result = machine.run("personal", "logout", "claude")
    assert result.exit_code == 0, result.output
    assert host._executor.container("run-ended") not in docker.containers()
    assert docker.holding_a_secret() == []
    assert "Removed 1 ended run(s)" in result.output
    removals = [call for call in docker.calls() if call["argv"][0] == "rm"]
    assert removals and all(call["lock_free"] is False for call in removals), (
        "the journal's lock is kept while the containers go: a daemon that started meanwhile would ask after "
        "a run whose container is going, and lose it"
    )


def test_signing_out_removes_nothing_while_it_cannot_read_what_the_running_daemon_holds(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker, host = _ended_runs(machine, monkeypatch, "run-ended")
    journal = _journal_that_started(machine, "run-ended")
    with journal.runs_path.open("a", encoding="utf-8") as runs_file:
        runs_file.write("not a record\n")
    try:
        result = machine.run("personal", "logout", "claude")
    finally:
        journal.close()
    assert result.exit_code == 0, result.output
    assert "Signed out of claude." in result.output
    assert host._executor.container("run-ended") in docker.containers(), (
        "which ended runs the daemon still has to read is unknown: none is removed"
    )
    assert "no container was removed" in result.output


def test_signing_out_removes_nothing_while_it_cannot_take_the_journal_s_lock(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether a daemon holds the journal is unknown when its lock cannot even be opened (a permission fault,
    a `lock` that is not a file): the ended runs are left, and the command says so instead of a traceback."""
    docker, host = _ended_runs(machine, monkeypatch, "run-ended")
    journal_dir = Settings(machine.policy, machine.state).journal_dir
    journal_dir.mkdir(parents=True, exist_ok=True)
    (journal_dir / "lock").mkdir()  # `os.open(…, O_WRONLY)` fails: EISDIR, even for root
    result = machine.run("personal", "logout", "claude")
    assert result.exit_code == 0, result.output
    assert "Signed out of claude." in result.output
    assert "no container was removed" in result.output
    assert host._executor.container("run-ended") in docker.containers(), (
        "whether a daemon still has to read the run is unknown: its container is not removed"
    )
    assert not [call for call in docker.calls() if call["argv"][0] == "rm"], "nothing is removed"
