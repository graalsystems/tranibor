# SPDX-License-Identifier: Apache-2.0
"""The domains the page of a server's own interface may use (ADR 0353), as its policy names them."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class InterfaceSources:
    """By what for, each `https://host`, `https://*.host` or, to connect to, the same in `wss`; and the ones
    the server asked for that nobody approved, which no policy names."""

    connect: tuple[str, ...] = ()
    resource: tuple[str, ...] = ()
    frame: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
