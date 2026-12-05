# SPDX-License-Identifier: Apache-2.0
"""`status` and `doctor`: the document `local-status.schema.json` describes (the desktop app reads it).

It carries no secret and no value of `secrets.env`: names, states and versions only.
"""

from __future__ import annotations

import json
import socket
import stat
import sys
from datetime import UTC, datetime
from typing import Any

from tranibor_core.owner_ticket import load_private_key, load_public_key
from tranibor_core.subscription_credentials import SUBSCRIPTION_VARIABLES, shapes_in

from .. import __version__
from . import backup, bundle, envfile, release, runner
from .engine import Engine, LocalError, compose_args, environment, find, run
from .paths import Layout, Settings, read_settings

HEALTH = {"healthy", "unhealthy", "starting"}
STATES = {"running", "created", "restarting", "paused", "exited", "dead", "removing"}
#: The states of a long-running service that are a fault, not a start.
FAULTS = {"exited", "dead", "paused", "restarting"}


def compose_ps(engine: Engine, layout: Layout, settings: Settings) -> list[dict[str, Any]] | None:
    """`docker compose ps --all --format json`: one object per line (Compose 2.21+) or one array.

    `[]` is a stack with no container; `None` is a `ps` that failed (a daemon timeout, a variable compose
    cannot read): nothing is known, which is not `stopped`."""
    if not layout.release_env.is_file():
        return []  # never started: compose cannot even read the file without the release
    done = run(
        [*compose_args(engine, layout, settings), "ps", "--all", "--format", "json"],
        env=environment(layout, settings, engine),
    )
    if done.returncode != 0:
        return None
    text = done.stdout.strip()
    if not text:
        return []
    try:
        loaded = json.loads(text)
        return [loaded] if isinstance(loaded, dict) else [c for c in loaded if isinstance(c, dict)]
    except ValueError:
        return [json.loads(line) for line in text.splitlines() if line.strip().startswith("{")]


def service_rows(containers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each service of the bundle once: its container's state and health, or `missing`."""
    by_name = {str(c.get("Service")): c for c in containers}
    rows = []
    for name, profiles in bundle.service_profiles().items():
        container = by_name.get(name)
        if container is None:
            if not profiles:
                rows.append({"name": name, "state": "missing", "health": None})
            continue
        state = str(container.get("State", "")).lower()
        health = str(container.get("Health") or "").lower()
        rows.append(
            {
                "name": name,
                "state": state if state in STATES else "dead",
                "health": health if health in HEALTH else None,
            }
        )
    return rows


def stack_state(rows: list[dict[str, Any]], containers: list[dict[str, Any]]) -> str:
    """`stopped`: no container; `degraded`: a fault; `starting`: one is not up yet; else `running`."""
    present = [r for r in rows if r["state"] != "missing"]
    if not present:
        return "stopped"
    one_shot = bundle.one_shot_services()
    exit_codes = {str(c.get("Service")): c.get("ExitCode", 0) for c in containers}
    starting = False
    for row in present:
        name, state, health = row["name"], row["state"], row["health"]
        if name in one_shot:
            if state == "exited" and exit_codes.get(name, 0) not in (0, None):
                return "degraded"
            starting = starting or state != "exited"
            continue
        if health == "unhealthy" or state in FAULTS:
            return "degraded"
        starting = starting or state in {"created", "removing"} or health == "starting"
    missing = any(r["state"] == "missing" for r in rows)
    return "starting" if starting else ("degraded" if missing else "running")


def checks_of(layout: Layout) -> list[dict[str, Any]]:
    """What `doctor` looks at, each once: name, whether it passed, and what it found (never a value)."""
    found: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        found.append({"name": name, "ok": ok, "detail": detail})

    try:
        engine = find()
        add("engine", True, f"{engine.kind}, Compose {engine.compose_version}")
    except LocalError as error:
        add("engine", False, str(error))
    add(
        "data_dir",
        layout.initialised(),
        str(layout.root) if layout.initialised() else "not initialised: run `tranibor local init`",
    )
    if layout.secrets_env.is_file():
        text = layout.secrets_env.read_text(encoding="utf-8")
        values = envfile.names_in(text)
        required, _ = bundle.secret_names()
        absent = [n for n in required if not values.get(n)]
        add(
            "secrets_env.complete",
            not absent,
            "every secret is set" if not absent else f"missing: {', '.join(absent)}",
        )
        shaped = shapes_in(text) or [n for n in SUBSCRIPTION_VARIABLES if values.get(n)]
        add(
            "secrets_env.no_subscription",
            not shaped,
            "none" if not shaped else f"holds a model subscription credential ({', '.join(shaped)})",
        )
        add(
            "secrets_env.mode",
            _private(layout.secrets_env),
            "0600" if _private(layout.secrets_env) else "readable by others: chmod 600",
        )
    if layout.owner_key.is_file():
        add(
            "owner_key.mode",
            _private(layout.owner_key),
            "0600" if _private(layout.owner_key) else "readable by others: chmod 600",
        )
        add("owner_key.pair", *_pair(layout))
    if layout.bundle.is_dir():
        current = all(
            (layout.bundle / n).is_file() and (layout.bundle / n).read_bytes() == bundle._source(n)
            for n in bundle.FILES
        )
        add(
            "bundle.current",
            current,
            "the CLI's own" if current else "differs from this CLI's: `tranibor local up` rewrites it",
        )
    try:
        source = "the release manifest this CLI ships" if release.shipped_manifest() is not None else "cosign"
        if source == "cosign":
            from shutil import which

            if which("cosign") is None:
                raise LocalError("no release manifest ships with this CLI and cosign is not installed")
        add("release.source", True, source)
    except LocalError as error:
        add("release.source", False, str(error))
    found.extend(backup.checks(layout))
    return found


def _private(path: Any) -> bool:
    return sys.platform.startswith("win") or not stat.S_IMODE(path.stat().st_mode) & 0o077


def _pair(layout: Layout) -> tuple[bool, str]:
    try:
        private = load_private_key(layout.owner_key.read_bytes())
        public = load_public_key(layout.owner_pub.read_bytes())
    except (ValueError, OSError):
        return False, "owner.key or owner.pub is missing or not an Ed25519 key"
    from cryptography.hazmat.primitives import serialization as s

    raw = s.Encoding.Raw, s.PublicFormat.Raw
    same = private.public_key().public_bytes(*raw) == public.public_bytes(*raw)
    return (
        same,
        "owner.pub is the public half of owner.key"
        if same
        else "owner.pub is not the public half of owner.key",
    )


def _backups(layout: Layout, settings: Settings | None) -> dict[str, Any]:
    if settings is None:
        return {"last": None, "location": None}
    found = backup.newest(layout, settings)
    return {
        "last": found.finished_at.isoformat() if found else None,
        "location": str(backup.location(layout, settings)),
    }


def port_free(port: int) -> tuple[bool, str]:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False, f"127.0.0.1:{port} is taken"
    return True, f"127.0.0.1:{port} is free"


def relay_section(layout: Layout, settings: Settings | None) -> dict[str, Any]:
    """The document's `relay`: off, being paired (`relay enable` is waiting for the owner's code), or on."""
    if settings is not None and settings.relay_enabled:
        return {"enabled": True, "hostname": settings.relay_hostname, "pairing": None}
    pairing = None
    try:
        shown = json.loads(layout.relay_pairing.read_text(encoding="utf-8"))
        pairing = {k: shown[k] for k in ("user_code", "verification_uri", "expires_at") if shown.get(k)}
        if set(pairing) != {"user_code", "verification_uri", "expires_at"} or (
            datetime.fromisoformat(pairing["expires_at"].replace("Z", "+00:00")) <= datetime.now(UTC)
        ):
            pairing = None  # a code that expired is not one the owner can still enter
    except (OSError, ValueError, TypeError, KeyError):
        pairing = None
    return {"enabled": False, "hostname": None, "pairing": pairing}


def build(layout: Layout, *, doctor: bool) -> dict[str, Any]:
    """The whole document: `status` (no checks) or `doctor` (every check)."""
    rows: list[dict[str, Any]] = []
    if not layout.initialised():
        state, engine_name, version, url = "not_initialised", None, None, None
        settings = None
    else:
        settings = read_settings(layout)
        url = settings.url
        version = (
            envfile.names_in(layout.release_env.read_text("utf-8")).get(release.VERSION_VARIABLE)
            if layout.release_env.is_file()
            else None
        )
        try:
            engine = find()
        except LocalError:
            state, engine_name = "unavailable", None
        else:
            containers = compose_ps(engine, layout, settings)
            engine_name = engine.kind
            if containers is None:
                state = "unavailable"
            else:
                rows = service_rows(containers)
                state = stack_state(rows, containers)
    checks = checks_of(layout) if doctor else []
    if doctor and settings is not None and state in {"stopped", "unavailable", "not_initialised"}:
        ok, detail = port_free(settings.loopback_port)
        checks.append({"name": "loopback_port", "ok": ok, "detail": detail})
    return {
        "cli_version": __version__,
        "stack": {
            "state": state,
            "version": version,
            "engine": engine_name,
            "url": url if state in {"starting", "running", "degraded"} else None,
        },
        "services": rows,
        "runner": runner.state(layout, settings)
        if settings is not None
        else {"state": "not_installed", "version": None, "providers": []},
        "relay": relay_section(layout, settings),
        "backups": _backups(layout, settings),
        "checks": checks,
    }
