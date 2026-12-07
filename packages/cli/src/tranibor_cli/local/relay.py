# SPDX-License-Identifier: Apache-2.0
"""`tranibor local relay enable | disable | status` (ADR 0244 §6, ADR 0243 §2).

`enable` pairs this installation with a relay and makes it reachable from the owner's phone:

1. it runs the relay agent's `pair` in a container of the bundle (`docker compose run`, the agent's own
   image at the release's digest): the agent makes its Ed25519 key in its own volume, asks the relay for a
   device code and prints it, and `enable` shows the owner the user code and where to enter it
   (`relay-pairing.json` holds it for `status` meanwhile);
2. once the owner entered it in their relay account the relay drew the id (nobody chooses it) and the agent
   keeps it; `enable` writes the relay and the hostname into `local.json`;
3. it recreates the stack with `--profile relay`: `TRANIBOR_PUBLIC_URL` is now `https://<id>.<relay-domain>`
   for the API and the console, the relay door's edge starts and obtains its certificate by ACME TLS-ALPN-01
   through the passthrough, and the agent holds its control session.

`disable` stops the agent and the relay door, forgets the agent's key (the next pairing is another
installation to the relay), and recreates the stack on the loopback URL. Passkeys are bound to the hostname
(ADR 0242 §4): a person who enables, disables or changes relay registers them again.

Every call is a subprocess of Compose, as the rest of `local`: this module imports no server module and
nothing of the relay's package; it reads the agent's lines of JSON.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import typer

from . import bundle, envfile, status
from .engine import LocalError, compose_args, environment, find, own_variables, run, stream
from .paths import Layout, Settings, read_settings, write_settings
from .refusal import refuse_values

relay_app = typer.Typer(
    name="relay",
    help="Reach this installation from your phone, through a relay that passes TLS through unread.",
    no_args_is_help=True,
)

DataDir = Annotated[Path | None, typer.Option("--data-dir", help="The data directory.")]

#: The agent's service of the bundle, and the one command it is run with for a pairing.
AGENT = "relay-agent"
#: The pairing container's name: `enable` removes it whatever happened, so that a client killed on a timeout
#: or an interrupt leaves no container polling the relay (it would write an enrolment nobody expects).
PAIRING_CONTAINER = "tranibor-relay-pair"
#: How long `enable` waits for the owner to enter the code: the relay's own limit is ten minutes.
PAIRING_TIMEOUT_S = 660.0
#: The hostname `compose` is given while pairing, before the relay drew the real one (only `edge-relay`
#: reads it, and it is not started).
PAIRING_HOST = "pairing.invalid"
HOSTNAME = re.compile(r"[a-z2-7]{12}(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+")
RELAY_ENV = "TRANIBOR_RELAY_URL"


def relay_origin(value: str) -> str:
    """The relay's own host as an `https://` origin, or a `LocalError`. A relay is named, never assumed."""
    parts = urlsplit(value.strip())
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise LocalError(
            f"{value!r} is not a relay: name its own host as https://<host>[:port] (a relay never "
            "carries a path, and an installation never dials one in clear)"
        )
    if parts.username or parts.password:
        raise LocalError("a relay's address holds no user name or password")
    return f"https://{parts.netloc}"


def _events(lines: list[str]) -> list[dict[str, Any]]:
    found = []
    for line in lines:
        try:
            loaded = json.loads(line)
        except ValueError:
            continue
        if isinstance(loaded, dict) and isinstance(loaded.get("event"), str):
            found.append(loaded)
    return found


def _refusal(lines: list[str]) -> str | None:
    return next((str(e.get("reason")) for e in reversed(_events(lines)) if e["event"] == "refused"), None)


def _agent_argv(engine: Any, layout: Layout, *command: str, name: str | None = None) -> list[str]:
    """`docker compose … run --rm --no-deps -T relay-agent <command>`: the agent's image, its volume, its
    networks, and nothing else of the bundle started."""
    return [
        *compose_args(engine, layout),
        "--profile",
        "relay",
        "run",
        "--rm",
        "--no-deps",
        "-T",
        *(["--name", name] if name else []),
        AGENT,
        *command,
    ]


def _pairing_environment(layout: Layout, settings: Settings, engine: Any, url: str) -> dict[str, str]:
    env = environment(layout, settings, engine)
    env |= {RELAY_ENV: url, "TRANIBOR_RELAY_HOST": PAIRING_HOST}
    return env


def _remove_pairing_container(engine: Any, env: dict[str, str]) -> None:
    run([engine.docker, "rm", "-f", PAIRING_CONTAINER], env=env)


def _pair(layout: Layout, engine: Any, env: dict[str, str]) -> tuple[int, list[str], dict[str, Any]]:
    """One `agent pair` in a named container, removed afterwards whatever became of the client."""
    lines: list[str] = []
    paired: dict[str, Any] = {}

    def read(line: str) -> None:
        lines.append(line)
        for event in _events([line]):
            if event["event"] == "code":
                _shown(layout, event)
            elif event["event"] == "paired":
                paired.update(event)

    _remove_pairing_container(engine, env)
    try:
        code = stream(
            _agent_argv(engine, layout, "agent", "pair", name=PAIRING_CONTAINER),
            env=env,
            timeout=PAIRING_TIMEOUT_S,
            on_line=read,
        )
    finally:
        _remove_pairing_container(engine, env)
        layout.relay_pairing.unlink(missing_ok=True)
    return code, lines, paired


def _forget(layout: Layout, engine: Any, env: dict[str, str]) -> None:
    done = run(_agent_argv(engine, layout, "agent", "forget"), env=env)
    if done.returncode != 0:
        raise LocalError("the agent's key could not be forgotten: see `docker compose` above")


def _shown(layout: Layout, event: dict[str, Any]) -> None:
    code, uri, expires = event.get("user_code"), event.get("verification_uri"), event.get("expires_at")
    envfile.write_private(
        layout.relay_pairing,
        json.dumps({"user_code": code, "verification_uri": uri, "expires_at": expires}) + "\n",
        mode=0o644,
        replace=True,
    )
    typer.echo(f"Enter this code in your relay account:  {code}")
    typer.echo(f"  at {uri}" + (f"  (valid until {expires})" if expires else ""))
    typer.echo("Waiting for you to enter it...")


def _require_started(layout: Layout) -> None:
    """The release the agent runs at is the one `up` wrote: without it compose cannot name the image."""
    if not layout.release_env.is_file() or not layout.compose_file.is_file():
        raise LocalError("this installation was never started: run `tranibor local up` first")
    if "TRANIBOR_RELAY_DIGEST" not in envfile.names_in(layout.release_env.read_text(encoding="utf-8")):
        raise LocalError(
            "this installation was started by a version without the relay agent: run `tranibor local up` "
            "with this version first"
        )


@relay_app.command("enable")
def enable(
    relay: Annotated[
        str | None,
        typer.Option(
            "--relay",
            envvar=RELAY_ENV,
            help="The relay's own host, https://<host>. No default: a relay is named, never assumed.",
        ),
    ] = None,
    data_dir: DataDir = None,
    timeout: Annotated[float, typer.Option("--timeout", help="Seconds to wait for the stack.")] = 300.0,
) -> None:
    """Pair this installation with a relay and set its public URL to the name the relay draws for it."""
    from . import _layout, _loaded, _wait  # the commands share the data directory's own helpers

    layout = _layout(data_dir)
    try:
        settings = _loaded(layout)
        if settings.relay_enabled:
            typer.echo(
                f"already enabled: https://{settings.relay_hostname} (`relay disable` first to change)"
            )
            return
        if not relay:
            raise LocalError(f"name the relay: --relay https://<host> (or {RELAY_ENV})")
        url = relay_origin(relay)
        _require_started(layout)
        refuse_values("the variables `tranibor local relay enable` sets", {RELAY_ENV: url})
        engine = find()
        env = _pairing_environment(layout, settings, engine, url)
        code, lines, paired = _pair(layout, engine, env)
        if code != 0 and _refusal(lines) is not None and "already paired" in str(_refusal(lines)):
            # A pairing an earlier `enable` made and never finished (interrupted, refused hostname, a
            # stack that did not come up): the installation is not enabled, so nothing uses that key.
            typer.echo("an earlier pairing was left unfinished: forgetting it, then pairing again")
            _forget(layout, engine, env)
            code, lines, paired = _pair(layout, engine, env)
        if code != 0 or not paired:
            raise LocalError(f"the relay was not paired: {_refusal(lines) or f'the agent exited {code}'}")
        hostname = str(paired.get("hostname", ""))
        if not HOSTNAME.fullmatch(hostname):
            raise LocalError("the relay answered a hostname that is no installation's name: refusing it")
        settings = replace(settings, relay_url=url, relay_hostname=hostname)
        refuse_values("the variables `tranibor local relay enable` sets", own_variables(layout, settings))
        write_settings(layout, settings)
        _recreate(layout, settings, engine, timeout, _wait)
    except LocalError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from None
    typer.echo(
        f"enabled: https://{hostname}\n"
        "Passkeys are bound to this name: register yours again here. The loopback door is unchanged."
    )


def _recreate(layout: Layout, settings: Settings, engine: Any, timeout: float, wait: Any) -> None:
    """The stack up again on `settings`: what reads `TRANIBOR_PUBLIC_URL` is recreated."""
    bundle.extract(layout.bundle)
    env = environment(layout, settings, engine)
    done = run([*compose_args(engine, layout, settings), "up", "-d"], env=env, capture=False)
    if done.returncode != 0:
        raise LocalError(f"`docker compose up` failed ({done.returncode})")
    wait(engine, layout, settings, timeout)


@relay_app.command("disable")
def disable(
    data_dir: DataDir = None,
    timeout: Annotated[float, typer.Option("--timeout", help="Seconds to wait for the stack.")] = 300.0,
) -> None:
    """Stop the relay agent and the relay door, forget the agent's key, and go back to the loopback URL."""
    from . import _layout, _loaded, _wait

    layout = _layout(data_dir)
    try:
        settings = _loaded(layout)
        if not settings.relay_enabled:
            # An `enable` that stopped after the pairing leaves a key in the agent's volume and no
            # settings: forgetting it here is how that state is undone.
            if layout.release_env.is_file() and layout.compose_file.is_file():
                engine = find()
                _forget(layout, engine, environment(layout, settings, engine))
                typer.echo(
                    "the relay is not enabled: nothing to disable (a half-finished pairing is forgotten)"
                )
            else:
                typer.echo("the relay is not enabled: nothing to disable")
            return
        _require_started(layout)
        engine = find()
        env = environment(layout, settings, engine)
        base = compose_args(engine, layout, settings)
        # The agent first, so that nothing dials the relay while its key is forgotten.
        run([*base, "rm", "--stop", "--force", AGENT, "edge-relay"], env=env, capture=False)
        _forget(layout, engine, env)
        settings = replace(settings, relay_url=None, relay_hostname=None)
        write_settings(layout, settings)
        _recreate(layout, settings, engine, timeout, _wait)
    except LocalError as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(1) from None
    typer.echo(
        "disabled: the console is back on the loopback URL. Remove this installation from your relay "
        "account too: the relay keeps the name until you do."
    )


@relay_app.command("status")
def relay_status(
    data_dir: DataDir = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the `relay` object of the status document.")
    ] = False,
) -> None:
    """Whether this installation is paired with a relay, under which name, or waiting for the owner's code."""
    from . import _layout

    layout = _layout(data_dir)
    settings = read_settings(layout) if layout.initialised() else None
    section = status.relay_section(layout, settings)
    if as_json:
        typer.echo(json.dumps(section, indent=2))
        return
    if section["enabled"]:
        typer.echo(f"relay: enabled, https://{section['hostname']}")
    elif section["pairing"]:
        shown = section["pairing"]
        typer.echo(f"relay: waiting for the code {shown['user_code']} at {shown['verification_uri']}")
    else:
        typer.echo("relay: not enabled (`tranibor local relay enable --relay https://<host>`)")
