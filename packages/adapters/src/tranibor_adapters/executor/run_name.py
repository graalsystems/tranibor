# SPDX-License-Identifier: Apache-2.0
"""The name of the object an executor makes for a run, from the run's id.

A run id is `<work item id>-<transition id>-<attempt>`: what tells two runs apart is at its END, so a name
that cuts the id loses it. A name is `prefix + id` while that fits and the id is already a plain DNS label
(lowercase letters and digits joined by single dashes): every run that never collided keeps its name. Any
other id takes `prefix + head + "-" + digest`, the digest being taken from the id as it is, so that two ids
the lowering or the cut would merge still get two names (ADR TRANIBOR-14)."""

from __future__ import annotations

import hashlib
import re
from typing import Final

DIGEST_LENGTH: Final = 12
_PLAIN: Final = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_NOT_ALNUM: Final = re.compile(r"[^a-z0-9]+")


def run_name(run_id: str, *, prefix: str, limit: int) -> str:
    """At most `limit` characters, a valid DNS label, no `--`, and one name per run id (up to the digest)."""
    if len(prefix) + len(run_id) <= limit and _PLAIN.fullmatch(run_id):
        return prefix + run_id
    digest = hashlib.sha256(run_id.encode()).hexdigest()[:DIGEST_LENGTH]
    room = limit - len(prefix) - DIGEST_LENGTH - 1
    head = _NOT_ALNUM.sub("-", run_id.lower()).lstrip("-")[:room].rstrip("-")
    return f"{prefix}{head}-{digest}" if head else prefix + digest
