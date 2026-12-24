# SPDX-License-Identifier: Apache-2.0
"""Reading `WorkItem.failure`: an interpreter that died, or one that waits for an unreachable service.

One column holds both, told apart by `waiting`: a waiting work item is alive and resumes by itself, so
nothing that reports or offers a restart of a dead one may count it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def died(failure: Mapping[str, Any] | None) -> bool:
    """Whether the record says the interpreter died."""
    return bool(failure) and not (failure or {}).get("waiting")


def waiting(failure: Mapping[str, Any] | None) -> bool:
    """Whether the record says the interpreter waits for a service."""
    return bool(failure) and bool((failure or {}).get("waiting"))
