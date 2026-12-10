# SPDX-License-Identifier: Apache-2.0
"""`tranibor-outpost enrol | run | health | doctor | personal`: the program an outpost's operator installs.

- `enrol` makes the instance's keys if it has none, presents an enrolment token to the door, and
  prints the fingerprint a person compares in the console before approving the instance.
- `run` polls the door and makes the calls its policy file allows. It does not start on an invalid
  policy, nor without an enrolled identity, nor when it cannot write its journal or its audit log.
- `health` says whether the door answered the running daemon lately, from the time of a file `run` touches
  at each answer (`heartbeat`, in the state directory): a container's health check or a supervisor's. It
  dials nothing, since the daemon listens on nothing (ADR 0147, ADR 0280).
- `doctor` checks what stands between this machine and a working outpost, one line per check.
- `personal login claude` keeps the token `claude setup-token` printed, read from standard input only, for
  the person's own subscription runs; `personal logout claude` forgets it, and removes the ended runs
  whose container still holds it, but those a running daemon has yet to read the end of: that daemon removes
  them as it reads it (`secrets.py`, `runhost_docker.py`, `journal.take_lock`, ADR 0264 §4).
- `personal enrol --url <platform> --org <org>` enrols this machine as the person's own runner on a hosted
  deployment, through the device flow: the person approves it on the console's `/device` page, and no
  session token is kept (`personal.py`, ADR 0248 §10). With `--json` it prints one document per line of
  `outpost-personal-enrol.schema.json` (`pending`, then `enrolled`) and no prose: the desktop app's reading.

Exit codes of `run`: 0 stopped on request; 2 it could not start (the policy, the identity, the
files); 3 the door no longer serves this daemon's protocol (upgrade it); 4 the instance or its
outpost was revoked; 5 the disk refused the journal or the audit log. `personal login` exits 2 on
anything but one token of the vendor's shape on standard input, and keeps nothing then. `personal enrol`
exits 2 on an address it will not send a sign-in to, and 1 when the enrolment stopped.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import platform
import signal
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
import typer
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_contracts.outpost import OutpostEnrolmentAnswer, OutpostPolicy, OutpostRunsPolicy

from . import PROTOCOL, RUNS_PROTOCOL, __version__, doctor, identity, logs, policy, runs, uplink
from . import personal as runner_enrolment
from . import secrets as vendor_secrets
from .audit import AuditLog, AuditWriteError
from .awake import Awake
from .classifications import ClassificationError, Classifications
from .daemon import Daemon, Exit
from .journal import Journal, JournalError, held_run_ids
from .journal import take_lock as journal_lock
from .runhost_docker import DockerRunHost, forget_subscription_copies
from .runhost_native import NativeRunHost, NativeUnavailableError
from .settings import DEFAULT_POLICY, DEFAULT_STATE_DIR, Settings, SettingsError
from .toolhost import ToolHost

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="The Tranibor outpost daemon: it only dials out, and makes the calls its own policy allows.",
)

#: `run` could not start: the policy, the identity or the files are not usable.
CANNOT_START = 2
_SEQUENCE_FILE = "sequence"
_FINAL_WORDS = {
    Exit.UPGRADE_REQUIRED: "the door no longer serves this daemon's protocol: it stopped polling. Upgrade.",
    Exit.REVOKED: "the instance, or its outpost, was revoked: the daemon stopped.",
    Exit.CANNOT_RECORD: "the disk refused the journal or the audit log: the daemon stopped, and executed "
    "nothing it could not record.",
}


def _say(text: str) -> None:
    typer.echo(text)


def _fail(text: str, code: int = 1) -> typer.Exit:
    typer.echo(f"tranibor-outpost: {text}", err=True)
    return typer.Exit(code)


def _version(value: bool) -> None:
    if value:
        _say(f"tranibor-outpost {__version__} (protocol {PROTOCOL}, {RUNS_PROTOCOL} for a person's runner)")
        raise typer.Exit


@app.callback()
def main_options(
    context: typer.Context,
    policy_file: Annotated[
        Path, typer.Option("--policy", envvar="TRANIBOR_OUTPOST_POLICY", help="The policy file.")
    ] = DEFAULT_POLICY,
    state_dir: Annotated[
        Path,
        typer.Option(
            "--state-dir",
            envvar="TRANIBOR_OUTPOST_STATE_DIR",
            help="Where the identity and the journal live.",
        ),
    ] = DEFAULT_STATE_DIR,
    identity_dir: Annotated[
        Path | None,
        typer.Option(
            "--identity-dir",
            envvar="TRANIBOR_OUTPOST_IDENTITY_DIR",
            help="Where the keys live, when not under the state directory.",
        ),
    ] = None,
    ca_file: Annotated[
        Path | None,
        typer.Option(
            "--ca-file",
            envvar="TRANIBOR_OUTPOST_CA_FILE",
            help="An authority to trust besides the system's: an inspecting proxy's, a private one.",
        ),
    ] = None,
    proxy: Annotated[
        str | None,
        typer.Option(
            "--proxy",
            envvar="TRANIBOR_OUTPOST_PROXY",
            help="The outbound proxy towards the door; HTTPS_PROXY and NO_PROXY apply otherwise.",
        ),
    ] = None,
    log_level: Annotated[str, typer.Option("--log-level", envvar="TRANIBOR_OUTPOST_LOG_LEVEL")] = "INFO",
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Print the version and exit.")
    ] = False,
) -> None:
    context.obj = Settings(policy_file, state_dir, identity_dir, ca_file, proxy)
    logs.configure(log_level)


def _policy(settings: Settings) -> OutpostPolicy:
    try:
        return policy.load(settings.policy, settings.state_dir)
    except policy.PolicyError as error:
        typer.echo(f"tranibor-outpost: {settings.policy} is not a valid policy:", err=True)
        for fault in error.faults:
            typer.echo(f"  - {fault}", err=True)
        raise typer.Exit(CANNOT_START) from error


def _http(settings: Settings, control_plane: str) -> httpx.AsyncClient:
    try:
        return uplink.client(verify=settings.trust(), proxy=settings.proxy_for(control_plane))
    except SettingsError as error:
        raise _fail(str(error), CANNOT_START) from error


def _facts() -> dict[str, str]:
    """Facts about this instance, for the person who approves it: a host name, a platform."""
    return {
        "hostname": socket.gethostname()[:256],
        "platform": f"{platform.system().lower()}/{platform.machine().lower()}"[:256],
    }


def _token(token: str | None, token_file: Path | None) -> str:
    if token_file is not None:
        try:
            return token_file.read_text(encoding="utf-8").strip()
        except OSError as error:
            raise _fail(f"{token_file}: {error.strerror or error}", CANNOT_START) from error
    if token:
        return token.strip()
    if sys.stdin.isatty():
        return str(typer.prompt("Enrolment token", hide_input=True)).strip()
    raise _fail("no enrolment token: give `--token`, `--token-file` or TRANIBOR_OUTPOST_ENROLMENT_TOKEN", 2)


@app.command()
def enrol(
    context: typer.Context,
    token: Annotated[
        str | None,
        typer.Option("--token", envvar="TRANIBOR_OUTPOST_ENROLMENT_TOKEN", help="The enrolment token."),
    ] = None,
    token_file: Annotated[
        Path | None, typer.Option("--token-file", help="A file that holds the token.")
    ] = None,
    no_facts: Annotated[
        bool,
        typer.Option("--no-facts", help="Send no fact about this machine (its host name, its platform)."),
    ] = False,
) -> None:
    """Enrol this instance with a one-time token, and print the fingerprint to compare."""
    settings: Settings = context.obj
    loaded = _policy(settings)
    secret = _token(token, token_file)
    try:
        own, new = identity.load_or_create(settings.identity_dir)
    except identity.IdentityError as error:
        raise _fail(str(error), CANNOT_START) from error

    async def present() -> OutpostEnrolmentAnswer:
        async with _http(settings, loaded.control_plane) as http:
            door = uplink.Uplink(loaded.control_plane, own, http)
            return await door.enrol(
                secret,
                {} if no_facts else _facts(),
                protocol=runs.protocol_of(loaded),
                capabilities=runs.capabilities_of(loaded),
            )

    try:
        answer = asyncio.run(present())
    except uplink.DoorRefusedError as refused:
        raise _fail(f"the door refused the enrolment: {refused}") from refused
    except uplink.DoorUnreachableError as error:
        raise _fail(f"the door at {loaded.control_plane} did not answer: {error}") from error
    try:
        identity.save_enrolment(
            settings.identity_dir,
            identity.Enrolment(
                instance_id=answer.instance_id,
                organisation=answer.organisation,
                outpost=answer.outpost,
                control_plane=loaded.control_plane,
                enrolled_at=datetime.now(UTC).isoformat(),
            ),
        )
    except identity.IdentityError as error:
        raise _fail(str(error), CANNOT_START) from error
    _say(
        f"Enrolled as instance {answer.instance_id} of outpost {answer.organisation}/{answer.outpost}: "
        "pending."
    )
    _say("The keys were made on this machine." if new else "The keys this machine already had were enrolled.")
    _say("")
    _say("Fingerprint of this instance's signing key:")
    _say("")
    _say(f"    {own.fingerprint}")
    _say("")
    _say("Approve the instance in the console only if the fingerprint shown there is this one.")
    _say("Then start the daemon: tranibor-outpost run")
    if answer.fingerprint != own.fingerprint:
        # The fingerprint printed above is this machine's own. What the answer echoes is not signed.
        typer.echo(
            f"tranibor-outpost: WARNING: the answer echoed another fingerprint ({answer.fingerprint}). "
            "Something between this machine and the door rewrote the enrolment: do not approve it.",
            err=True,
        )
    if answer.protocol.minimum > runs.protocol_of(loaded):
        typer.echo(
            f"tranibor-outpost: WARNING: the door serves protocol {answer.protocol.minimum} and above; this "
            f"daemon speaks {runs.protocol_of(loaded)}. Upgrade it before it runs.",
            err=True,
        )


def native_host(settings: Settings, asked: OutpostRunsPolicy) -> NativeRunHost:
    """The host of a native policy: the machine's own write roots are the only ones its runs are given."""
    return NativeRunHost(directory=settings.state_dir / "native", write_roots=tuple(asked.write_roots))


async def _serve(
    settings: Settings, loaded: OutpostPolicy, own: identity.Identity, instance_id: str, grace_s: float
) -> int:
    journal = Journal(settings.journal_dir)
    audit = AuditLog(Path(loaded.audit.file))
    try:
        await journal.open(time.time())
        await audit.check()
    except (JournalError, AuditWriteError) as error:
        typer.echo(f"tranibor-outpost: {error}", err=True)
        journal.close()
        return int(Exit.CANNOT_RECORD)
    host: runs.RunHost | None = None
    if (asked := runs.runs_on(loaded)) is not None:
        if asked.mode == "native":
            try:
                native = native_host(settings, asked)
                native.check()
            except NativeUnavailableError as error:
                typer.echo(f"tranibor-outpost: {error}", err=True)
                journal.close()
                return CANNOT_START
            host = native
        else:
            try:
                docker = DockerRunHost.of(asked)
                fault = await docker.network_fault()
            except ValueError as error:
                fault = str(error)
            except runs.HostUnavailableError as error:
                # Docker is not up yet: the daemon serves, and each run's start checks its network again.
                typer.echo(
                    f"tranibor-outpost: Docker does not answer yet ({error}): runs wait for it", err=True
                )
                fault = None
            if fault is not None:
                typer.echo(f"tranibor-outpost: {fault}", err=True)
                journal.close()
                return CANNOT_START
            host = docker
    door = uplink.Uplink(
        loaded.control_plane,
        own,
        _http(settings, loaded.control_plane),
        instance_id=instance_id,
        sequence=uplink.Sequence(settings.journal_dir / _SEQUENCE_FILE),
    )
    daemon = Daemon(
        policy=loaded,
        identity=own,
        instance_id=instance_id,
        uplink=door,
        journal=journal,
        audit=audit,
        tools=ToolHost(loaded, verify=settings.trust()),
        classifications=Classifications(settings.journal_dir),
        grace_s=grace_s,
        host=host,
        secrets=vendor_secrets.VendorSecrets.at(settings.state_dir),
        awake=Awake(),
        heartbeat=settings.heartbeat_file,
    )
    loop = asyncio.get_running_loop()
    for wanted in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(wanted, daemon.stop)
    try:
        result = await daemon.run()
    finally:
        await door.aclose()
        journal.close()
    if result in _FINAL_WORDS:
        typer.echo(f"tranibor-outpost: {_FINAL_WORDS[result]}", err=True)
    return int(result)


@app.command()
def run(
    context: typer.Context,
    grace_s: Annotated[
        float,
        typer.Option(
            "--grace", envvar="TRANIBOR_OUTPOST_GRACE_S", help="Seconds calls in progress have to finish."
        ),
    ] = 20.0,
) -> None:
    """Poll the door and make the calls the policy file allows, until told to stop."""
    settings: Settings = context.obj
    loaded = _policy(settings)
    try:
        own = identity.load(settings.identity_dir)
        enrolment = identity.load_enrolment(settings.identity_dir)
        settings.trust()
    except (identity.IdentityError, SettingsError) as error:
        raise _fail(str(error), CANNOT_START) from error
    if enrolment is None:
        raise _fail(
            f"{settings.identity_dir} holds keys that never enrolled: run `tranibor-outpost enrol`", 2
        )
    raise typer.Exit(asyncio.run(_serve(settings, loaded, own, enrolment.instance_id, grace_s)))


@app.command("accept-read")
def accept_read(
    context: typer.Context,
    endpoint: Annotated[str, typer.Option("--endpoint", help="The endpoint's alias in the policy file.")],
    tool: Annotated[str, typer.Option("--tool", help="The tool its server now lists as read-only.")],
) -> None:
    """Accept that a tool this outpost keeps as a write now reads (ADR 0254 §6).

    The outpost keeps as a write every tool its server ever listed as one, whatever a later listing says.
    Run this after checking that the tool really changed: from then on its server's listing decides again.
    """
    settings: Settings = context.obj
    store = Classifications(settings.journal_dir)
    try:
        accepted = store.accept_read(endpoint, tool)
    except ClassificationError as error:
        raise _fail(str(error), CANNOT_START) from error
    if not accepted:
        raise _fail(f"`{tool}` of `{endpoint}` is not kept as a write: nothing to accept")
    logs.get_logger().warning("tool.read_accepted", endpoint=endpoint, tool=tool)
    _say(f"`{tool}` of `{endpoint}`: its server's listing decides again whether it writes.")


#: How long `health` accepts without an answer of the door: a poll waits 25 s, and an unreachable door is
#: asked again after a wait that doubles up to a minute.
HEALTH_MAX_AGE_S = 120.0


@app.command()
def health(
    context: typer.Context,
    max_age_s: Annotated[
        float,
        typer.Option(
            "--max-age",
            envvar="TRANIBOR_OUTPOST_HEALTH_MAX_AGE_S",
            min=1.0,
            help="Seconds without an answer of the door after which the daemon is unhealthy.",
        ),
    ] = HEALTH_MAX_AGE_S,
) -> None:
    """Exit 0 when the door answered the running daemon within `--max-age` seconds, 1 otherwise.

    It reads the time of the file `run` touches at each answer of the door (a pending instance's included)
    and dials nothing: a container's health check, beside the daemon, on the same state directory.
    """
    settings: Settings = context.obj
    try:
        age = time.time() - settings.heartbeat_file.stat().st_mtime
    except FileNotFoundError:
        raise _fail(
            "the door has not answered this daemon since it started, or no daemon runs here"
        ) from None
    except OSError as error:
        raise _fail(f"{settings.heartbeat_file}: {error.strerror or error}") from error
    if age > max_age_s:
        raise _fail(
            f"the door last answered {age:.0f} s ago, more than {max_age_s:.0f} s: "
            "read the daemon's log (`door.unreachable`, `door.refused`, `outpost.clock_drift`)"
        )
    _say(f"ok: the door answered {max(age, 0.0):.0f} s ago")


@app.command("doctor")
def doctor_command(
    context: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", help="Print the checks as JSON.")] = False,
) -> None:
    """Check the policy, the path to the door, the clock and each endpoint; exit 1 if one fails."""
    checks = asyncio.run(doctor.diagnose(context.obj))
    _say(doctor.as_json(checks) if as_json else doctor.render(checks))
    if any(check.failed for check in checks):
        raise typer.Exit(1)


personal = typer.Typer(
    no_args_is_help=True,
    help="A person's own runner: the vendor sign-in its subscription runs use, kept on this machine only.",
)
app.add_typer(personal, name="personal")


#: Every word after the command reaches it, an unknown option included, and is refused by hand: Click would
#: print it back (a `Choice` that does not match, "Got unexpected extra argument"), and a word typed there may
#: be the token, which must then reach no terminal, no log and no screen recording.
_EXTRA = {"allow_extra_args": True, "ignore_unknown_options": True}
#: Why a token is never a word of the command line.
_STANDARD_INPUT_ONLY = (
    "A token is read from standard input only, never from an argument or an option: those stay in the "
    "shell's history and the process list."
)


def _provider_of(context: typer.Context, command: str, vendor: str) -> SubscriptionProvider:
    """The provider of the vendor named on the command line, checked by hand. A refusal names what is
    expected and never repeats what was given, which may be a token typed in the wrong place: neither the
    vendor's word nor any other word or option of the command."""
    expected = ", ".join(f"`{name}`" for name in vendor_secrets.VENDORS)
    then = " Run `tranibor-outpost personal login claude` and paste it when asked, or pipe it in."
    if context.args:
        raise _fail(
            f"`personal {command}` takes the vendor's name and nothing else (what else was given is not "
            f"repeated here). {_STANDARD_INPUT_ONLY}{then if command == 'login' else ''}",
            2,
        )
    provider = vendor_secrets.VENDORS.get(vendor)
    if provider is None:
        raise _fail(
            f"`personal {command}` takes the vendor's name: one of {expected} (what was given is not "
            f"repeated here). {_STANDARD_INPUT_ONLY}{then if command == 'login' else ''}",
            2,
        )
    return provider


@personal.command("login", context_settings=_EXTRA)
def personal_login(
    context: typer.Context,
    vendor: Annotated[
        str,
        typer.Argument(metavar="VENDOR", help="The vendor whose CLI the subscription runs use: `claude`."),
    ],
) -> None:
    """Keep the token `claude setup-token` printed, read from standard input only."""
    settings: Settings = context.obj
    provider = _provider_of(context, "login", vendor)
    secrets = vendor_secrets.VendorSecrets.at(settings.state_dir)
    try:
        where = secrets.store(provider, vendor_secrets.read_token(sys.stdin, sys.stderr, provider))
    except vendor_secrets.SecretError as error:
        raise _fail(f"nothing was kept: {error}", 2) from error
    except OSError as error:
        raise _fail(f"nothing was kept: {error.strerror or error}", CANNOT_START) from error
    _say(f"Signed in to {vendor}: the token is kept in {where}, and nowhere else.")
    _say(f"This runner announces `{provider.value}` to the platform while it is there, by name only.")


@personal.command("logout", context_settings=_EXTRA)
def personal_logout(
    context: typer.Context,
    vendor: Annotated[str, typer.Argument(metavar="VENDOR", help="The vendor to sign out of: `claude`.")],
) -> None:
    """Forget the vendor's token: this runner no longer announces its subscription, and the ended runs that
    still hold it in their container are removed."""
    settings: Settings = context.obj
    provider = _provider_of(context, "logout", vendor)
    removed = vendor_secrets.VendorSecrets.at(settings.state_dir).remove(provider)
    _say(f"Signed out of {vendor}." if removed else f"No {vendor} token was kept here.")
    _forget_copies(settings)


def _forget_copies(settings: Settings) -> None:
    """On a runner whose policy runs runs in Docker: each run's container holds the token in its configuration
    while it runs, and the daemon removes it as the run ends. One that ended while no daemon watched it is
    removed here; one still running keeps it until it ends.

    One that ended while the daemon runs is that daemon's: it reads the run's exit code, then removes its
    container, at its next look. Removed here before, the run would be lost and its end never reported. So
    the journal's lock is taken without waiting: held by a daemon, the ended runs its journal holds are left
    to it; taken, it is kept while the containers are removed, so that no daemon starts meanwhile and asks
    after one that is going."""
    try:
        loaded = policy.load(settings.policy, settings.state_dir)
    except policy.PolicyError:
        return  # no runner's policy here: this machine starts no run
    asked = runs.runs_on(loaded)
    if asked is None or asked.mode != "docker":
        return
    directory = settings.journal_dir
    lock: int | None = None
    held: Callable[[], frozenset[str]] | None = None
    if directory.is_dir():  # no daemon ever ran here otherwise
        try:
            lock = journal_lock(directory)
        except OSError as error:
            typer.echo(
                f"tranibor-outpost: {directory}: {error.strerror or error}: whether a daemon still has to "
                "read an ended run is unknown, so no container was removed. Sign out again once it can be "
                "read.",
                err=True,
            )
            return
        if lock is None:
            held = functools.partial(held_run_ids, directory)
    try:
        copies = asyncio.run(forget_subscription_copies(held=held))
    except runs.HostUnavailableError as error:
        typer.echo(
            f"tranibor-outpost: Docker does not answer ({error}): the containers of ended runs were not "
            "checked. Sign out again once it answers.",
            err=True,
        )
        return
    except JournalError as error:
        typer.echo(
            f"tranibor-outpost: {error}: which ended runs the running daemon still has to read is unknown, "
            "so no container was removed. Sign out again once it can be read.",
            err=True,
        )
        return
    finally:
        if lock is not None:
            os.close(lock)
    if copies.removed:
        _say(f"Removed {len(copies.removed)} ended run(s) whose container still held the token.")
    if copies.left:
        _say(
            f"{len(copies.left)} ended run(s) the running daemon has yet to read hold the token until it "
            "reads their exit code, at its next look; it removes each one then."
        )
    if copies.running:
        _say(
            f"{len(copies.running)} run(s) still running hold the token until they end; the daemon removes "
            "each one as it ends."
        )


@personal.command("enrol")
def personal_enrol(
    context: typer.Context,
    url: Annotated[
        str,
        typer.Option(
            "--url",
            envvar="TRANIBOR_OUTPOST_PLATFORM_URL",
            help="The platform's address, as you open its console: https://<its host>.",
        ),
    ],
    org: Annotated[str, typer.Option("--org", help="The organisation whose runner this machine joins.")],
    no_facts: Annotated[
        bool,
        typer.Option("--no-facts", help="Send no fact about this machine (its host name, its platform)."),
    ] = False,
    as_json: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Print one JSON document per line (outpost-personal-enrol.schema.json) and no prose.",
        ),
    ] = False,
) -> None:
    """Enrol this machine as your own runner: you approve it on the console's device page."""
    settings: Settings = context.obj
    try:
        origin = runner_enrolment.platform_origin(url)
    except runner_enrolment.EnrolmentError as error:
        raise _fail(str(error), CANNOT_START) from error

    def event(document: dict[str, object]) -> None:
        typer.echo(json.dumps(document, separators=(",", ":")))

    def pending(codes: runner_enrolment.Pending) -> None:
        event({"event": "pending", **asdict(codes)})

    async def go() -> runner_enrolment.Enrolled:
        async with _http(settings, origin) as http:
            wiring = runner_enrolment.Wiring(
                http=http,
                door_http=lambda control_plane: _http(settings, control_plane),
                say=(lambda _: None) if as_json else _say,
                pending=pending if as_json else None,
            )
            return await runner_enrolment.enrol(
                origin,
                org,
                identity_dir=settings.identity_dir,
                wiring=wiring,
                client_name=f"tranibor-outpost on {socket.gethostname()}"[:80],
                facts={} if no_facts else _facts(),
            )

    try:
        enrolled = asyncio.run(go())
    except runner_enrolment.EnrolmentError as error:
        raise _fail(str(error)) from error
    if as_json:
        event({"event": "enrolled", **asdict(enrolled)})
        return
    _say("")
    _say(
        f"Approved: instance {enrolled.instance_id} of your runner "
        f"{enrolled.organisation}/{enrolled.outpost} "
        "is active. The sign-in that enrolled it is ended, and nothing of it was kept on this machine."
    )
    _say(
        "The keys were made on this machine." if enrolled.new_keys else "The keys this machine had were kept."
    )
    _say("")
    _say(f"Pin the door in the policy file `run` reads ({settings.policy}):")
    _say("")
    _say(f"    control_plane: {enrolled.control_plane}")
    _say("    door_keys:")
    for key in enrolled.door_keys:
        _say(f"      - {key}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
