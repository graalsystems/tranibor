# SPDX-License-Identifier: Apache-2.0
"""`tranibor local backup` and `restore`: the CLI's side of `deploy/personal/backup.py` (S89-30).

The bundle's `backup.py` is the one implementation (a person without the CLI runs it by hand); this module
gives it the CLI's engine and the data directory's settings, and serves the three places that care: `up` (a
backup before an upgrade), `status` (the last backup) and `doctor` (an old backup, a backup on the data's own
disk).
"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import bundle, envfile, release
from .engine import Engine, LocalError, compose_args, environment, run
from .paths import Layout, Settings, read_settings

#: A nightly backup is skipped when a complete one is younger than this; `doctor` warns past `STALE`.
FRESH = timedelta(hours=20)
STALE = timedelta(hours=36)
#: The named volume of the database: a stack that has none holds no data yet, and has nothing to back up.
DATABASE_VOLUME = "tranibor-personal-pgdata"
#: `doctor`'s checks of this module: warnings, which never make `doctor` exit 1 (the person acts on them).
WARNING_PREFIX = "backup."


def module() -> Any:
    return bundle.load_backup()


def location(layout: Layout, settings: Settings | None = None, override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser().resolve()
    if settings is None and layout.settings.is_file():
        settings = read_settings(layout)
    if settings is not None and settings.backup_dir:
        return Path(settings.backup_dir).expanduser().resolve()
    return layout.backups


def version_of(layout: Layout) -> str | None:
    if not layout.release_env.is_file():
        return None
    return envfile.names_in(layout.release_env.read_text("utf-8")).get(release.VERSION_VARIABLE)


def stack(layout: Layout, settings: Settings, engine: Engine) -> Any:
    """The installation as `backup.py` reaches it: the CLI's compose arguments and clean environment."""
    return module().Stack(
        compose=compose_args(engine, layout),
        env=environment(layout, settings, engine),
        version=version_of(layout),
    )


def has_data(engine: Engine, settings: Settings, layout: Layout) -> bool:
    """Whether the database's volume exists: before the first `up` there is nothing to save."""
    done = run(
        [engine.docker, "volume", "inspect", DATABASE_VOLUME], env=environment(layout, settings, engine)
    )
    return done.returncode == 0


def make(layout: Layout, settings: Settings, engine: Engine, *, kind: str, to: Path | None = None) -> Path:
    """One backup; the data services are started first when they are down (`up -d --wait` is idempotent)."""
    target = stack(layout, settings, engine)
    try:
        target.call("up", "-d", "--wait", *module().DATA_SERVICES)
        return Path(module().create(target, location(layout, settings, to), kind=kind))
    except module().BackupError as error:
        raise LocalError(f"backup failed: {error}") from None


def before_upgrade(layout: Layout, settings: Settings, engine: Engine, new_version: str) -> Path | None:
    """ADR 0243 §9: a stack of another release than the one that ran is saved first; a failure stops `up`.

    Nothing to save before the first start (no `release.env`, no database volume), and nothing when the
    version is the same."""
    current = version_of(layout)
    if current is None or current == new_version or not has_data(engine, settings, layout):
        return None
    return make(layout, settings, engine, kind="pre-upgrade")


def newest(layout: Layout, settings: Settings | None = None) -> Any | None:
    return module().newest_complete(location(layout, settings))


def fresh_enough(
    layout: Layout, settings: Settings, to: Path | None = None, now: datetime | None = None
) -> Any:
    """The newest complete backup when it is younger than `FRESH` (a nightly run then does nothing)."""
    found = module().newest_complete(location(layout, settings, to))
    if found is not None and (now or datetime.now(UTC)) - found.finished_at < FRESH:
        return found
    return None


def checks(layout: Layout, now: datetime | None = None) -> list[dict[str, Any]]:
    """The two warnings of `doctor`: a backup that is old (or none), and one on the data's own disk."""
    if not layout.release_env.is_file():
        return []  # never started: nothing yet to lose
    where = location(layout)
    found = newest(layout)
    out: list[dict[str, Any]] = []
    if found is None:
        out.append(
            {
                "name": "backup.recent",
                "ok": False,
                "detail": "no complete backup: run `tranibor local backup`",
            }
        )
    else:
        age = (now or datetime.now(UTC)) - found.finished_at
        detail = f"the last one is {int(age.total_seconds() // 3600)} h old ({found.stamp})"
        ok = age <= STALE
        out.append(
            {
                "name": "backup.recent",
                "ok": ok,
                "detail": detail if ok else f"{detail}: run `tranibor local backup`",
            }
        )
    same = same_disk(where, layout.root)
    detail = (
        f"{where} is on the data directory's own disk, so a lost disk loses both: "
        "set `backup_dir` in local.json"
        if same
        else str(where)
    )
    out.append({"name": "backup.location", "ok": not same, "detail": detail})
    return out


def same_disk(backups: Path, data: Path) -> bool:
    """Both on one device; the nearest directory that exists decides, so a place not yet made counts."""

    def device(path: Path) -> int:
        probe = path
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return os.stat(probe).st_dev

    return device(backups) == device(data)


def schedule_text(layout: Layout) -> str:
    """What runs `backup --nightly` each night, printed and never installed: the person chooses."""
    command = f"{shutil.which('tranibor') or sys.argv[0]} local backup --nightly --data-dir {layout.root}"
    if sys.platform.startswith("linux"):
        return (
            "# ~/.config/systemd/user/tranibor-backup.service\n"
            f"[Unit]\nDescription=Tranibor nightly backup\n[Service]\nType=oneshot\nExecStart={command}\n\n"
            "# ~/.config/systemd/user/tranibor-backup.timer\n"
            "[Unit]\nDescription=Tranibor nightly backup\n"
            "[Timer]\nOnCalendar=*-*-* 02:30:00\nPersistent=true\n"
            "RandomizedDelaySec=15m\n[Install]\nWantedBy=timers.target\n\n"
            "# then: systemctl --user daemon-reload && systemctl --user enable --now tranibor-backup.timer\n"
        )
    return f"# crontab -e (launchd or Task Scheduler elsewhere: the same command)\n30 2 * * * {command}\n"
