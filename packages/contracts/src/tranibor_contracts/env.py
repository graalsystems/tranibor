# SPDX-License-Identifier: Apache-2.0
"""The former `CHOREGOS_*` environment variables are no longer read (ADR 0176 R4, closed in 0.32.0).

`TRANIBOR_<NAME>` is the only name a process of the platform reads, and the only one it hands to another
process (a run's, a job's, an agent's, a plugin server's). From 0.27.17 to 0.31.x a `CHOREGOS_<NAME>` was
adopted under the new name when a package was imported; that adoption is gone, and nothing gives a
former variable's value to anything.

Left in a deployment (a values file, a `.env`, an image's `ENV`), a former variable would now be ignored
without a word, the setting it carried silently back to its default. `report_former_variables` runs when
a package of the platform is imported and says so, once per variable and process, naming the variable to
set (never the value). It changes nothing.

A Kubernetes service link is not an old setting (#2057, #2084): a Service named `choregos-pg` gives every
pod of its namespace that does not set `enableServiceLinks: false` `CHOREGOS_PG_SERVICE_HOST`,
`CHOREGOS_PG_PORT=tcp://...` and the like. Whatever has their shape (`is_service_link`) is not reported.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path

__all__ = ["FORMER_PREFIX", "PREFIX", "is_service_link", "report_former_variables"]

PREFIX = "TRANIBOR_"
FORMER_PREFIX = "CHOREGOS_"  # compat-ok

_log = logging.getLogger("tranibor.env")
#: The variables already reported in this process: one warning each, however many packages import.
_reported: set[str] = set()

#: The names Kubernetes gives a Service's link variables, whatever their value.
_SERVICE_LINK_NAME = re.compile(
    r"_SERVICE_HOST$|_SERVICE_PORT(_[A-Z0-9_]+)?$|_PORT_[0-9]+_(TCP|UDP|SCTP)(_PROTO|_PORT|_ADDR)?$"
)
#: `<SERVICE>_PORT` is a link by its value only: `<SERVICE>_PORT=3128` may be a setting, and
#: `<SERVICE>_PORT=tcp://10.43.0.9:3128` is a link.
_SERVICE_LINK_URL = re.compile(r"^(tcp|udp|sctp)://")


def is_service_link(name: str, value: str) -> bool:
    """Whether `name=value` has the shape of a variable Kubernetes derives from a Service."""
    if _SERVICE_LINK_NAME.search(name):
        return True
    return name.endswith("_PORT") and bool(_SERVICE_LINK_URL.match(value))


def _dotenv(path: Path) -> dict[str, str]:
    """The `KEY=value` pairs of a `.env` (the settings classes read it too), `{}` if unreadable."""
    try:
        from dotenv import dotenv_values

        return {k: v for k, v in dotenv_values(path).items() if v is not None}
    except Exception:
        return {}


def report_former_variables(
    environ: Mapping[str, str] | None = None, dotenv: Mapping[str, str] | None = None
) -> list[str]:
    """Warn about each `CHOREGOS_X` of the environment (and of the working directory's `.env`): it is not
    read, `TRANIBOR_X` is. Returns the former names reported this call; reads and writes nothing else."""
    source = os.environ if environ is None else environ
    file_values = _dotenv(Path(".env")) if dotenv is None and environ is None else dict(dotenv or {})
    reported: list[str] = []
    for name, value in sorted({**file_values, **source}.items()):
        if not name.startswith(FORMER_PREFIX) or is_service_link(name, value) or name in _reported:
            continue
        _reported.add(name)
        new = PREFIX + name[len(FORMER_PREFIX) :]
        _log.warning("%s is no longer read since 0.32.0 (ADR 0176 R4): set %s instead", name, new)
        reported.append(name)
    return reported
