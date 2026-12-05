# SPDX-License-Identifier: Apache-2.0
"""The bundle the CLI ships: `deploy/personal/`, byte for byte (ADR 0243 §2), written into the data directory.

Compose binds `Caddyfile`, `Caddyfile.relay` and `initdb/` by path, and the containers restart on their own
after a reboot, so the files cannot stay where the CLI's binary unpacks itself: `up` writes them under
`<data>/bundle/` each time, and runs that compose file.
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

#: The bundle's files, relative to its directory. `tests/` checks this is `deploy/personal/`, all of it.
FILES = ("compose.yaml", "Caddyfile", "Caddyfile.relay", "initdb/01-roles.sh", "backup.py")
EXECUTABLE_SUFFIX = ".sh"


def _source(name: str) -> bytes:
    node = resources.files("tranibor_cli.local").joinpath("bundle")
    for part in name.split("/"):
        node = node.joinpath(part)
    return node.read_bytes()


def load_backup() -> Any:
    """`backup.py` of the bundle as a module: one implementation, also run by hand.

    Standard library only, so nothing server-side is imported by loading it."""
    import sys
    import types

    module = sys.modules.get("tranibor_local_backup")
    if module is None:
        module = types.ModuleType("tranibor_local_backup")
        module.__file__ = "backup.py"
        sys.modules[module.__name__] = module  # dataclasses read their module's namespace
        exec(compile(_source("backup.py"), "backup.py", "exec"), module.__dict__)  # noqa: S102 - the bundle's own file
    return module


def compose_text() -> str:
    return _source("compose.yaml").decode("utf-8")


def compose_document() -> dict[str, Any]:
    document = yaml.safe_load(compose_text())
    assert isinstance(document, dict)
    return document


def secret_names() -> tuple[list[str], list[str]]:
    """`(required, optional)` of the bundle's `x-secrets-env`."""
    declared = compose_document()["x-secrets-env"]
    return list(declared["required"]), list(declared.get("optional") or [])


def release_names() -> list[str]:
    """The variables of the bundle's `x-release-env`, which `release.env` must set."""
    return [str(n) for n in compose_document()["x-release-env"]]


def referenced_variables() -> set[str]:
    """Every `${NAME…}` the compose file reads: what the shell never hands it (`engine.environment`)."""
    return set(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)", compose_text()))


def service_profiles() -> dict[str, list[str]]:
    """Each service of the bundle and its profiles (empty: always started)."""
    services = compose_document()["services"]
    return {name: list(body.get("profiles") or []) for name, body in services.items()}


def one_shot_services() -> set[str]:
    """The services that run once and end (`restart: "no"`): `migrate`, the bucket's maker."""
    return {n for n, body in compose_document()["services"].items() if body.get("restart") == "no"}


def extract(target: Path) -> Path:
    """Write the bundle under `target`, replacing what is there; returns the compose file."""
    for name in FILES:
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        path.parent.chmod(0o755)
        path.write_bytes(_source(name))
        path.chmod(0o755 if name.endswith(EXECUTABLE_SUFFIX) else 0o644)
    return target / "compose.yaml"
