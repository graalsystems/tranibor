# SPDX-License-Identifier: Apache-2.0
"""The release that last migrated a data directory, and the refusal to go back past it (ADR 0243 section 9).

A new release migrates the database when its stack starts, and an older release cannot read what a newer one
wrote. The desktop app's updater changes the CLI, so the stack's version: an update must never be the way a
person ends up starting an older stack on newer data. `up` writes `migrated-by` once the stack is healthy
(the migrations have run by then), and an older CLI refuses `up` before it saves, writes or starts anything.
The way back is a restore of a backup made before the upgrade (`tranibor local restore`).
"""

from __future__ import annotations

import re

from . import envfile
from .engine import LocalError
from .paths import Layout

CODE = "local_downgrade_refused"
#: Semantic versioning: build metadata (`+x`) is accepted and takes no part in the order, as in the desktop
#: app's updater (`updater.rs` compares with the build stripped).
_SHAPE = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")


def _key(version: str) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]]:
    """Semantic-version order: numeric parts as numbers, a pre-release before its release."""
    match = _SHAPE.fullmatch(version)
    if match is None:
        raise LocalError(f"{version!r} is no release version")
    major, minor, patch, pre = match.groups()
    parts = tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")) if pre else ()
    return int(major), int(minor), int(patch), 0 if pre else 1, parts


def is_older(version: str, than: str) -> bool:
    return _key(version) < _key(than)


def recorded(layout: Layout) -> str | None:
    """The release that last migrated the data, or None (never started, or a directory from before this)."""
    if not layout.migrated_by.is_file():
        return None
    text = layout.migrated_by.read_text(encoding="utf-8").strip()
    return text if _SHAPE.fullmatch(text) else None


def refuse_downgrade(layout: Layout, cli_version: str) -> None:
    """`LocalError` when this CLI is older than the release that migrated the data."""
    last = recorded(layout)
    if last is None or not _SHAPE.fullmatch(cli_version) or not is_older(cli_version, last):
        return
    raise LocalError(
        f"{CODE}: this data directory was migrated by {last}, and this CLI is {cli_version}: an older "
        "release cannot read what a newer one wrote, so nothing was started. Install the release "
        f"{last} or newer. To go back on purpose, `tranibor local restore` a backup made before the "
        "upgrade (`tranibor local restore --list`)."
    )


def record(layout: Layout, version: str) -> None:
    """Called when the stack of `version` is healthy: its migrations have run."""
    envfile.write_private(layout.migrated_by, version + "\n", replace=True)


def restored(layout: Layout, version: str | None) -> None:
    """Called when a backup of `version` was put back: the data is that release's again, so the record follows
    it (the way back `refuse_downgrade` names). An unknown version leaves nothing to compare, so no record."""
    if version is not None and _SHAPE.fullmatch(version):
        record(layout, version)
    else:
        layout.migrated_by.unlink(missing_ok=True)
