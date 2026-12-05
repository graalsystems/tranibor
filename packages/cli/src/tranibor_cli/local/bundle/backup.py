# SPDX-License-Identifier: Apache-2.0
"""Backups and restore of a personal installation (ADR 0242 §7, ADR 0243 §2; S89-30).

Standard library only: `tranibor local backup|restore` loads this file from the bundle it ships, and a person
without the CLI runs it by hand (`python backup.py --data-dir <dir> backup`), the same way they start the
bundle without the CLI. Every call to the engine is `docker compose …` as a child process, no shell.

What a backup is: a directory `<backups>/<stamp>/` holding

- `MANIFEST.json`, written FIRST: what is about to be saved (the databases, the bucket, the release, the
  finished work items seen) and the files the backup will hold;
- `postgres/<database>.dump`, one `pg_dump -Fc --create` per database (the platform's, Temporal's two, the
  gateway's), and `objects/`, a copy of the object store's bucket;
- `COMPLETE`, written LAST: the SHA-256 of the manifest and of every file. A directory without it is a backup
  that did not finish: never restored, never counted, removed at the next prune.

A backup holds no secret, on purpose (a backup that carries the keys that seal its own secrets protects
nothing): not `secrets.env`, not the owner key, not the roles' passwords, not the runner's state nor the relay
edge's keys (`x-backups.never` in `compose.yaml`). A restore needs the data directory kept elsewhere.

`prove` is the nightly proof: it restores the backup's platform database into a scratch database beside the
live one and finds there every work item the manifest saw finished. It writes nothing outside the scratch
database, which it drops.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

#: The databases of the bundle's PostgreSQL (`initdb/01-roles.sh`); the first is the platform's.
DATABASES = ("tranibor", "temporal", "temporal_visibility", "litellm")
BUCKET = "tranibor"
#: The compose services a backup reads and a restore keeps running; every other one is stopped to restore.
DATA_SERVICES = ("postgres", "objectstore")
#: The named volumes a backup holds (`x-backups.data` in `compose.yaml`; a test holds the two together).
VOLUMES = ("pgdata", "objectstore")
MANIFEST = "MANIFEST.json"
COMPLETE = "COMPLETE"
FORMAT = 1
KINDS = ("nightly", "pre-upgrade", "pre-restore", "manual")
#: How many complete backups of each kind a prune keeps.
KEEP = {"nightly": 7, "pre-upgrade": 3, "pre-restore": 3, "manual": 7}
STAMP = re.compile(r"\d{8}T\d{6}Z")
#: A name that can go in a SQL identifier and a file name without quoting.
IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]{0,62}")
#: What a finished work item is: the platform's own `closed_at` (`work_items`, `WorkItem.closed_at`).
FINISHED_QUERY = "SELECT id FROM work_items WHERE closed_at IS NOT NULL ORDER BY id"


class BackupError(Exception):
    """Something the person can act on, said in one message."""


@dataclass(frozen=True)
class Stack:
    """How to reach the installation: compose's argument list and environment, and its PostgreSQL's names."""

    compose: Sequence[str]
    env: dict[str, str] | None = None
    version: str | None = None
    superuser: str = "postgres"
    databases: tuple[str, ...] = DATABASES
    bucket: str = BUCKET

    def __post_init__(self) -> None:
        for name in (self.superuser, *self.databases):
            if not IDENTIFIER.fullmatch(name):
                raise BackupError(f"{name!r} is no database or role name this tool will use")

    @property
    def platform(self) -> str:
        return self.databases[0]

    def call(
        self,
        *words: str,
        stdout: Path | None = None,
        stdin: Path | None = None,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        """`docker compose … <words>`; `stdout` and `stdin` stream to and from a file, not memory."""
        argv = [*self.compose, *words]
        with contextlib.ExitStack() as files:
            out = (
                files.enter_context(
                    os.fdopen(os.open(stdout, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")
                )
                if stdout
                else subprocess.PIPE
            )
            src = files.enter_context(stdin.open("rb")) if stdin else None
            try:
                done = subprocess.run(  # noqa: S603 - an argument list, no shell
                    argv, check=False, stdout=out, stderr=subprocess.PIPE, stdin=src, env=self.env
                )
            except FileNotFoundError as error:
                raise BackupError(f"{argv[0]}: not found") from error
        text = (done.stdout or b"").decode(errors="replace") if not stdout else ""
        answer = subprocess.CompletedProcess(
            argv, done.returncode, text, done.stderr.decode(errors="replace")
        )
        if check and answer.returncode != 0:
            detail = (answer.stderr or answer.stdout).strip().splitlines()[-1:] or [""]
            raise BackupError(f"`{' '.join(words[:3])}` failed ({answer.returncode}): {detail[0]}"[:400])
        return answer

    def psql(self, database: str, sql: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self.call(
            "exec", "-T", "postgres", "psql", "-U", self.superuser, "-d", database, "-At", "-v",
            "ON_ERROR_STOP=1", "-c", sql, check=check,
        )  # fmt: skip

    def finished_work_items(self) -> list[str] | None:
        """The ids of the work items that ended, or `None` where the platform's schema does not exist yet."""
        done = self.psql(self.platform, FINISHED_QUERY, check=False)
        if done.returncode != 0:
            return None
        return [line for line in done.stdout.splitlines() if line]

    def stop_writers(self) -> list[str]:
        """Stop every service but PostgreSQL and the object store (a writer would race a restore)."""
        names = self.call("--profile", "*", "config", "--services").stdout.split()
        writers = [n for n in names if n not in DATA_SERVICES]
        if writers:
            self.call("--profile", "*", "stop", *writers)
        return writers

    def running_writers(self) -> list[str]:
        """The writers that run now (what a quiet moment must start again)."""
        done = self.call("--profile", "*", "ps", "--services", "--status", "running")
        return [n for n in done.stdout.split() if n not in DATA_SERVICES]

    @contextlib.contextmanager
    def quiet(self) -> Iterator[list[str]]:
        """The writers that run are stopped for the body and started again after it, also on failure: the
        databases and the bucket are then read at one instant, not one after another under writes."""
        running = self.running_writers()
        if running:
            self.call("--profile", "*", "stop", *running)
        try:
            yield running
        finally:
            if running:
                self.call("--profile", "*", "start", *running)


# ───────────────────────────── the directory ─────────────────────────────


def stamp_now(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _files(directory: Path) -> Iterator[Path]:
    """Every file of a backup but its marker, in a fixed order."""
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.name != COMPLETE:
            yield path


def _write(path: Path, text: str) -> None:
    """Atomic: the whole file or none, at mode 0600 (what a backup holds is the person's)."""
    temp = path.with_name(path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


@dataclass(frozen=True)
class Info:
    """One backup directory, read: complete or not."""

    path: Path
    stamp: str
    complete: bool
    kind: str | None = None
    version: str | None = None
    finished_at: datetime | None = None
    problems: tuple[str, ...] = field(default=())


def inspect(directory: Path) -> Info:
    """What the directory says it is: `complete` is the marker there and parsing, not verified."""
    marker, manifest = directory / COMPLETE, directory / MANIFEST
    kind = version = None
    finished: datetime | None = None
    problems: list[str] = []
    try:
        loaded = json.loads(manifest.read_text(encoding="utf-8"))
        kind, version = loaded.get("kind"), loaded.get("version")
    except (OSError, ValueError):
        problems.append(f"{MANIFEST} is missing or unreadable")
    complete = False
    try:
        done = json.loads(marker.read_text(encoding="utf-8"))
        finished = datetime.fromisoformat(done["finished_at"])
        complete = isinstance(done["files"], dict)
    except (OSError, ValueError, KeyError, TypeError):
        problems.append(f"{COMPLETE} is missing or unreadable: this backup did not finish")
    return Info(
        directory, directory.name, complete and not problems, kind, version, finished, tuple(problems)
    )


def backups(root: Path) -> list[Info]:
    """Every backup directory of `root`, newest first."""
    if not root.is_dir():
        return []
    found = [inspect(p) for p in root.iterdir() if p.is_dir() and STAMP.fullmatch(p.name)]
    return sorted(found, key=lambda i: i.stamp, reverse=True)


def newest_complete(root: Path) -> Info | None:
    return next((i for i in backups(root) if i.complete), None)


def verify(directory: Path) -> list[str]:
    """The problems of a backup: none means every byte is what `COMPLETE` recorded."""
    info = inspect(directory)
    if not info.complete:
        return list(info.problems)
    done = json.loads((directory / COMPLETE).read_text(encoding="utf-8"))
    recorded: dict[str, str] = done["files"]
    problems = []
    for name, digest in sorted(recorded.items()):
        path = directory / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif _sha256(path) != digest:
            problems.append(f"{name} was changed since it was written")
    present = {p.relative_to(directory).as_posix() for p in _files(directory)}
    problems += [f"{name} is not in {COMPLETE}" for name in sorted(present - set(recorded))]
    if MANIFEST not in recorded:
        problems.append(f"{COMPLETE} does not cover {MANIFEST}")
    return problems


# ───────────────────────────── backup ─────────────────────────────


def create(
    stack: Stack, root: Path, *, kind: str = "manual", now: datetime | None = None, keep: int | None = None
) -> Path:
    """One backup of every database and the object store into `root/<stamp>/`; returns its directory.

    The manifest is written before anything else and the marker after everything: a crash, a full disk or a
    failed dump leaves a directory without `COMPLETE`, which nothing restores and the next prune removes.
    """
    if kind not in KINDS:
        raise BackupError(f"{kind!r} is no kind of backup: {', '.join(KINDS)}")
    started = now or datetime.now(UTC)
    directory = root / stamp_now(started)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        raise BackupError(f"{directory} exists: a backup of this second is already there") from None
    with stack.quiet() as paused:
        finished_before = stack.finished_work_items()
        expected = [f"postgres/{name}.dump" for name in stack.databases] + ["objects/"]
        _write(
            directory / MANIFEST,
            json.dumps(
                {
                    "format": FORMAT,
                    "stamp": directory.name,
                    "kind": kind,
                    "started_at": started.isoformat(),
                    "version": stack.version,
                    "databases": list(stack.databases),
                    "bucket": stack.bucket,
                    "volumes": list(VOLUMES),
                    "expected": expected,
                    # What was finished when the backup began: the nightly proof finds each in the restore.
                    "finished_work_items": finished_before,
                    # Every dump and the bucket copy were taken with these services stopped: one instant.
                    "writers_paused": paused,
                },
                indent=2,
            )
            + "\n",
        )
        (directory / "postgres").mkdir(mode=0o700)
        for name in stack.databases:
            stack.call(
                "exec", "-T", "postgres", "pg_dump", "-U", stack.superuser, "-Fc", "--create", name,
                stdout=directory / "postgres" / f"{name}.dump",
            )  # fmt: skip
        (directory / "objects").mkdir(mode=0o700)
        _objects(stack, directory / "objects", restore=False)
    files = {p.relative_to(directory).as_posix(): _sha256(p) for p in _files(directory)}
    _write(
        directory / COMPLETE,
        json.dumps({"finished_at": datetime.now(UTC).isoformat(), "files": files}, indent=2) + "\n",
    )
    prune(root, keep=keep, current=directory)
    return directory


def _objects(stack: Stack, directory: Path, *, restore: bool) -> None:
    """The bucket to `directory`, or back. rclone runs in the bundle's own bucket-maker service, which holds
    the object store's keys: this tool sees none of them. A restore makes the bucket the backup's exactly."""
    local = "/backup"
    words = ["copy", f"S3:{stack.bucket}", local]
    if restore:
        words = ["sync", local, f"S3:{stack.bucket}"]
    mount = f"{directory.resolve()}:{local}" + (":ro" if restore else "")
    # The image runs as root: without `--user` the copy's directories are root's and neither `prune` nor the
    # person can remove them. A restore only reads the mount, and root reads the person's 0600 files.
    user = ["--user", f"{os.getuid()}:{os.getgid()}"] if not restore and hasattr(os, "getuid") else []
    stack.call(
        "run", "--rm", "--no-deps", *user, "-v", mount, "--entrypoint", "rclone", "objectstore-bucket", *words
    )


def prune(root: Path, *, keep: int | None = None, current: Path | None = None) -> list[Path]:
    """Keep the newest complete backups of each kind; remove the rest and every unfinished directory but
    `current` (a backup in progress). Returns what was removed."""
    removed: list[Path] = []
    seen: dict[str, int] = {}
    for info in backups(root):
        if info.path == current:
            continue
        if not info.complete:
            # A directory without its marker is a crash's leftover, unless it is younger than a day (another
            # process may be writing it).
            age = datetime.now(UTC) - datetime.strptime(info.stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            if age > timedelta(days=1) and _remove(info.path):
                removed.append(info.path)
            continue
        kind = info.kind if info.kind in KEEP else "manual"
        seen[kind] = seen.get(kind, 0) + 1
        if seen[kind] > (keep if keep is not None else KEEP[kind]) and _remove(info.path):
            removed.append(info.path)
    return removed


def _remove(path: Path) -> bool:
    """Remove a backup directory; a refusal (files another user owns) is told on stderr, not raised: a good
    backup has just been written and a prune must not turn it into a failure."""
    try:
        shutil.rmtree(path)
    except OSError as error:
        print(f"backup: could not remove {path}: {error}", file=sys.stderr)
        return False
    return True


# ───────────────────────────── restore ─────────────────────────────


def restore(stack: Stack, directory: Path) -> list[str]:
    """Put a complete, verified backup back: stop the writers, restore each database and the bucket.

    Refuses a backup without its marker or whose bytes changed; touches nothing before that is settled.
    Every database is dropped and made again from its dump (`--clean --create`), so the installation is
    what the backup was, not a mix. Returns the services it stopped: `tranibor local up` starts them.
    """
    problems = verify(directory)
    if problems:
        raise BackupError(f"{directory.name} is not a backup to restore: {'; '.join(problems)}")
    manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    held = list(manifest["databases"])
    if held != list(stack.databases):
        raise BackupError(
            f"the backup holds {', '.join(held)}, this installation expects {', '.join(stack.databases)}"
        )
    stopped = stack.stop_writers()
    for name in stack.databases:
        stack.call(
            "exec", "-T", "postgres", "pg_restore", "-U", stack.superuser,
            "--clean", "--if-exists", "--create", "-d", "postgres",
            stdin=directory / "postgres" / f"{name}.dump",
        )  # fmt: skip
    stack.call(
        "run",
        "--rm",
        "--no-deps",
        "--entrypoint",
        "rclone",
        "objectstore-bucket",
        "mkdir",
        f"S3:{stack.bucket}",
    )
    _objects(stack, directory / "objects", restore=True)
    return stopped


# ───────────────────────────── the proof ─────────────────────────────


@dataclass(frozen=True)
class Proof:
    ok: bool
    detail: str
    restored: int = 0


def prove(stack: Stack, directory: Path, *, allow_empty: bool = False) -> Proof:
    """Restore the backup's platform database into a scratch database and find its finished work items there.

    The scratch database is made and dropped beside the live one; nothing live is read or changed. What it
    proves: the dump of THIS backup restores, and every work item the manifest saw finished is in it.
    What it does not: the other databases, the object store's bytes beyond their checksums, a restore into an
    empty machine (`restore` is that, and is not run here)."""
    problems = verify(directory)
    if problems:
        return Proof(False, f"the backup does not verify: {'; '.join(problems)}")
    manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    wanted = manifest.get("finished_work_items")
    if not wanted and not allow_empty:
        reason = (
            "no finished work item was seen when it began"
            if wanted == []
            else "the platform had no schema yet"
        )
        return Proof(False, f"nothing to prove: {reason}")
    scratch = f"{stack.platform}_proof"[:63]
    stack.psql("postgres", f"DROP DATABASE IF EXISTS {scratch}")
    stack.psql("postgres", f"CREATE DATABASE {scratch}")
    try:
        stack.call(
            "exec", "-T", "postgres", "pg_restore", "-U", stack.superuser, "--no-owner", "--no-acl",
            "-d", scratch, stdin=directory / "postgres" / f"{stack.platform}.dump",
        )  # fmt: skip
        done = stack.psql(scratch, FINISHED_QUERY, check=False)
        if done.returncode != 0:
            return Proof(False, "the restored database has no finished work items to read")
        found = {line for line in done.stdout.splitlines() if line}
    finally:
        stack.psql("postgres", f"DROP DATABASE IF EXISTS {scratch}", check=False)
    missing = sorted(set(wanted or []) - found)
    if missing:
        return Proof(
            False,
            f"{len(missing)} finished work item(s) are not finished in the restore: {missing[0]}",
            len(found),
        )
    return Proof(True, f"{len(found)} finished work item(s) restored, every one the manifest saw", len(found))


# ───────────────────────────── by hand ─────────────────────────────


def stack_of(data_dir: Path, docker: str | None = None) -> Stack:
    """The installation in `data_dir`, as `tranibor local` reaches it: the bundle it extracted, the two env
    files, and a compose environment that holds nothing of the shell's `TRANIBOR_*` or `COMPOSE_*`."""
    compose = data_dir / "bundle" / "compose.yaml"
    release = data_dir / "release.env"
    if not compose.is_file() or not release.is_file():
        raise BackupError(f"{data_dir} was never started: run `tranibor local up` first")
    found = docker or shutil.which("docker")
    if found is None:
        raise BackupError("`docker` is not on the PATH")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TRANIBOR_", "COMPOSE_"))}
    env["TRANIBOR_DATA_DIR"] = str(data_dir)
    version = None
    for line in release.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "TRANIBOR_VERSION":
            version = value.strip().strip('"')
    files = ["--env-file", str(data_dir / "secrets.env"), "--env-file", str(release)]
    return Stack(
        compose=[found, "compose", "-f", str(compose), *files],
        env=env,
        version=version,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get("TRANIBOR_DATA_DIR", ".")))
    parser.add_argument("--to", type=Path, help="the backups' directory (default: <data-dir>/backups)")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("backup")
    one.add_argument("--kind", choices=KINDS, default="manual")
    for name in ("restore", "prove", "verify"):
        sub.add_parser(name).add_argument("stamp", nargs="?", help="default: the newest complete backup")
    args = parser.parse_args(argv)
    root = args.to or args.data_dir / "backups"
    try:
        if args.command == "backup":
            print(create(stack_of(args.data_dir), root, kind=args.kind))
            return 0
        info = next((i for i in backups(root) if args.stamp in (None, i.stamp) and i.complete), None)
        if info is None:
            raise BackupError(f"no complete backup{' ' + args.stamp if args.stamp else ''} in {root}")
        if args.command == "verify":
            problems = verify(info.path)
            print("\n".join(problems) or f"{info.stamp}: every file is what was written")
            return 1 if problems else 0
        if args.command == "prove":
            proof = prove(stack_of(args.data_dir), info.path)
            print(proof.detail)
            return 0 if proof.ok else 1
        stopped = restore(stack_of(args.data_dir), info.path)
        print(f"restored {info.stamp}; stopped: {', '.join(stopped) or 'nothing'}; next: tranibor local up")
        return 0
    except BackupError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def _as_dict(info: Info) -> dict[str, Any]:  # pragma: no cover - for a person reading the module
    return {"stamp": info.stamp, "complete": info.complete, "kind": info.kind}


if __name__ == "__main__":
    sys.exit(main())
