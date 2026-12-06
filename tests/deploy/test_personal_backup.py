# SPDX-License-Identifier: Apache-2.0
"""S89-30: backups and restore of a personal installation, with a proof (ADR 0242 §7, ADR 0243 §2).

`deploy/personal/backup.py` is the implementation (the CLI loads the bundle's copy). Two kinds of test:

- a scripted `docker` on the PATH-less `Stack.compose` records every call and plays the engine (the dumps are
  bytes, the object store a directory): what is written, in which order, what is refused, what is never held;
- the same code against a REAL PostgreSQL (the `s89-pg` container, or `TRANIBOR_TEST_PG_CONTAINER`; skipped
  where no Docker answers): a finished work item is dumped, the database is damaged, the backup is restored
  and the item is back; the proof finds it in a scratch database and drops it.

Not proved here: the bundle's real stack (the images, the real object store, rclone against it): the CI job
`personal-install` (S89-32).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "deploy" / "personal" / "backup.py"
REAL_DOCKER = shutil.which("docker")
PG_CONTAINER = os.environ.get("TRANIBOR_TEST_PG_CONTAINER", "s89-pg")


def _pg_user() -> str:
    """The container's own superuser (`POSTGRES_USER`), unless the environment names one."""
    if os.environ.get("TRANIBOR_TEST_PG_USER") or REAL_DOCKER is None:
        return os.environ.get("TRANIBOR_TEST_PG_USER", "postgres")
    done = subprocess.run(
        [REAL_DOCKER, "exec", PG_CONTAINER, "printenv", "POSTGRES_USER"],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip() or "postgres"


PG_USER = _pg_user()


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("personal_backup_under_test", SOURCE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    kept, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ among the bundle's files
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = kept
    return module


backup = _load()

#: The scripted engine. State lives in `$FAKE_STATE`: `finished` (ids, one per line), `objects/` (the bucket),
#: `restored/` (what pg_restore was fed). Every call is a JSON line in `$FAKE_LOG`, with whether the backup
#: being written had its manifest and its marker at that moment.
FAKE = """#!{python}
import json, os, shutil, sys
from pathlib import Path
argv = sys.argv[1:]
state = Path(os.environ["FAKE_STATE"])
root = Path(os.environ["FAKE_BACKUPS"])
dirs = sorted(p for p in root.glob("2*") if p.is_dir()) if root.exists() else []
newest = dirs[-1] if dirs else None
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({{
        "argv": argv,
        "manifest": bool(newest and (newest / "MANIFEST.json").exists()),
        "complete": bool(newest and (newest / "COMPLETE").exists()),
    }}) + "\\n")
words = argv[argv.index("compose") + 1:]
while words and words[0] in ("-f", "--env-file", "--profile"):
    words = words[2:]
verb = words[0]
if verb == "config":
    print("postgres\\nobjectstore\\napi\\nworker\\nweb\\nedge")
elif verb == "ps":
    print(os.environ.get("FAKE_RUNNING", "postgres\\nobjectstore\\napi\\nworker"))
elif verb == "exec":
    cmd = words[3:]  # exec -T postgres <cmd...>
    if cmd[0] == "pg_dump":
        name = cmd[-1]
        if os.environ.get("FAKE_FAIL_DUMP") == name:
            print("pg_dump: error: boom", file=sys.stderr)
            sys.exit(1)
        sys.stdout.buffer.write(("DUMP of " + name + "\\n").encode())
    elif cmd[0] == "pg_restore":
        (state / "restored").mkdir(exist_ok=True)
        data = sys.stdin.buffer.read()
        (state / "restored" / (data.decode().split()[-1])).write_bytes(data)
    elif cmd[0] == "psql":
        print((state / "finished").read_text() if (state / "finished").exists() else "", end="")
elif verb == "run" and "-v" in words:
    mount = words[words.index("-v") + 1]
    host, _, rest = mount.partition(":/backup")
    objects = state / "objects"
    if "sync" in words:
        shutil.rmtree(objects, ignore_errors=True)
        shutil.copytree(host, objects)
    elif "copy" in words:
        shutil.copytree(objects, host, dirs_exist_ok=True)
"""


class Engine:
    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.state = tmp / "engine"
        (self.state / "objects").mkdir(parents=True)
        self.backups = tmp / "backups"
        self.log = tmp / "calls.jsonl"
        self.program = tmp / "docker"
        self.program.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
        self.program.chmod(self.program.stat().st_mode | stat.S_IEXEC)
        for key, value in (
            ("FAKE_STATE", self.state),
            ("FAKE_BACKUPS", self.backups),
            ("FAKE_LOG", self.log),
        ):
            monkeypatch.setenv(key, str(value))
        self.stack = backup.Stack(compose=[str(self.program), "compose"], version="1.2.3")

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def with_(self, *words: str) -> list[dict[str, Any]]:
        return [c for c in self.calls() if set(words) <= set(c["argv"])]

    def finish(self, *ids: str) -> None:
        (self.state / "finished").write_text("".join(f"{i}\n" for i in ids))


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    return Engine(tmp_path, monkeypatch)


# ───────────────────────────── what a backup is ─────────────────────────────


def test_a_backup_holds_every_database_and_the_bucket_manifest_first_marker_last(engine: Engine) -> None:
    (engine.state / "objects" / "files").mkdir()
    (engine.state / "objects" / "files" / "brief.txt").write_text("the brief")
    engine.finish("wi-1")
    directory = backup.create(engine.stack, engine.backups, kind="nightly")
    assert sorted(p.name for p in directory.iterdir()) == ["COMPLETE", "MANIFEST.json", "objects", "postgres"]
    assert sorted(p.name for p in (directory / "postgres").iterdir()) == sorted(
        f"{n}.dump" for n in ("tranibor", "temporal", "temporal_visibility", "litellm")
    ), "every database of the bundle's PostgreSQL, the platform's, Temporal's two and the gateway's"
    assert (directory / "objects" / "files" / "brief.txt").read_text() == "the brief"
    manifest = json.loads((directory / "MANIFEST.json").read_text())
    assert manifest["kind"] == "nightly" and manifest["version"] == "1.2.3"
    assert manifest["finished_work_items"] == ["wi-1"]
    # The order: while the databases are dumped and the bucket copied, the manifest is there, the marker not.
    work = [c for c in engine.calls() if {"pg_dump", "rclone"} & set(c["argv"])]
    assert len(work) == 5
    assert all(c["manifest"] and not c["complete"] for c in work), "manifest first, marker last"
    assert backup.inspect(directory).complete and backup.verify(directory) == []


def test_the_bucket_copy_runs_as_the_person_not_as_the_images_root(engine: Engine) -> None:
    backup.create(engine.stack, engine.backups)
    (copy,) = engine.with_("copy")
    argv = copy["argv"]
    assert argv[argv.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}", "else prune cannot remove it"
    assert argv.index("--user") < argv.index("-v")


def test_the_writers_that_run_are_stopped_for_every_dump_and_started_again(engine: Engine) -> None:
    directory = backup.create(engine.stack, engine.backups, kind="nightly")
    verbs = {"stop", "start", "pg_dump", "rclone"}
    names = [next(w for w in c["argv"] if w in verbs) for c in engine.calls() if verbs & set(c["argv"])]
    assert names == ["stop"] + ["pg_dump"] * 4 + ["rclone", "start"], "one quiet instant"
    (stop,) = engine.with_("stop")
    assert stop["argv"][-2:] == ["api", "worker"], "only what ran, not the data services"
    (start,) = engine.with_("start")
    assert start["argv"][-2:] == ["api", "worker"]
    assert json.loads((directory / "MANIFEST.json").read_text())["writers_paused"] == ["api", "worker"]


def test_the_writers_are_started_again_when_a_dump_fails(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_FAIL_DUMP", "litellm")
    with pytest.raises(backup.BackupError):
        backup.create(engine.stack, engine.backups)
    assert engine.with_("start"), "a failed backup must not leave the installation stopped"


def test_a_stack_with_nothing_running_is_neither_stopped_nor_started(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_RUNNING", "postgres\nobjectstore")
    backup.create(engine.stack, engine.backups)
    assert not engine.with_("stop") and not engine.with_("start")


def test_a_failed_dump_leaves_a_backup_that_is_not_complete_and_is_never_restored(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_FAIL_DUMP", "temporal")
    with pytest.raises(backup.BackupError, match="pg_dump"):
        backup.create(engine.stack, engine.backups)
    (directory,) = engine.backups.iterdir()
    assert (directory / "MANIFEST.json").is_file() and not (directory / "COMPLETE").exists()
    assert not backup.inspect(directory).complete
    assert backup.newest_complete(engine.backups) is None, "an unfinished directory is no backup"
    before = len(engine.calls())
    with pytest.raises(backup.BackupError, match="not a backup to restore"):
        backup.restore(engine.stack, directory)
    assert len(engine.calls()) == before, "nothing was stopped, dropped or written"


def test_a_backup_changed_after_it_was_written_is_refused(engine: Engine) -> None:
    engine.finish("wi-1")
    directory = backup.create(engine.stack, engine.backups)
    dump = directory / "postgres" / "litellm.dump"
    dump.write_bytes(dump.read_bytes() + b"x")
    assert backup.verify(directory) == ["postgres/litellm.dump was changed since it was written"]
    before = len(engine.calls())
    with pytest.raises(backup.BackupError, match="was changed"):
        backup.restore(engine.stack, directory)
    assert len(engine.calls()) == before
    (directory / "stray.txt").write_text("not recorded")
    assert any("stray.txt is not in COMPLETE" in p for p in backup.verify(directory))


def test_a_backup_holds_no_secret(engine: Engine, tmp_path: Path) -> None:
    """The backup is the installation's data, never the data directory: every file the backup holds is one of
    the manifest's; the engine is never asked for a volume of the runner or of the edges."""
    engine.finish("wi-1")
    directory = backup.create(engine.stack, engine.backups)
    names = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    assert names <= {"MANIFEST.json", "COMPLETE", *(f"postgres/{n}.dump" for n in backup.DATABASES)}
    for call in engine.calls():
        argv = call["argv"]
        assert not {"runner-state", "edge-data", "edge-config"} & set(argv)
        assert not any(w.startswith(("tranibor-personal-runner", "tranibor-personal-edge")) for w in argv)
        for mount in (argv[i + 1] for i, w in enumerate(argv) if w == "-v" and "run" in argv):
            assert mount.startswith(str(directory / "objects")), (
                f"the only mount is the backup's own: {mount}"
            )
    held = [
        directory,
        *(p for p in directory.rglob("*") if p.is_file() and "objects" not in p.parts),
    ]
    for path in held:
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, f"{path.name}: a backup is the person's alone"


def test_the_volumes_a_backup_holds_are_the_bundles_declaration() -> None:
    declared = yaml.safe_load((ROOT / "deploy/personal/compose.yaml").read_text())["x-backups"]
    assert set(backup.VOLUMES) == set(declared["data"])
    assert set(backup.DATA_SERVICES) == {"postgres", "objectstore"}


def test_the_proof_reads_the_platforms_own_schema() -> None:
    """`FINISHED_QUERY` names `work_items.closed_at`: the model's own table and column."""
    from tranibor_api.db.models.work_items import WorkItem

    assert WorkItem.__tablename__ == "work_items" and "closed_at" in WorkItem.__table__.columns
    assert "work_items" in backup.FINISHED_QUERY and "closed_at" in backup.FINISHED_QUERY
    assert backup.DATABASES[0] == "tranibor", "the platform's database is the first"


# ───────────────────────────── retention ─────────────────────────────


def _fake_backup(root: Path, when: datetime, kind: str, *, complete: bool = True) -> Path:
    directory = root / backup.stamp_now(when)
    directory.mkdir(parents=True)
    (directory / "MANIFEST.json").write_text(json.dumps({"kind": kind, "version": "1"}))
    if complete:
        digest = backup._sha256(directory / "MANIFEST.json")
        (directory / "COMPLETE").write_text(
            json.dumps({"finished_at": when.isoformat(), "files": {"MANIFEST.json": digest}})
        )
    return directory


def test_a_prune_keeps_the_newest_of_each_kind_and_drops_old_unfinished_directories(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    nightly = [_fake_backup(tmp_path, now - timedelta(days=d), "nightly") for d in range(1, 10)]
    upgrades = [_fake_backup(tmp_path, now - timedelta(days=d, hours=1), "pre-upgrade") for d in range(1, 6)]
    stale = _fake_backup(tmp_path, now - timedelta(days=3, hours=2), "nightly", complete=False)
    young = _fake_backup(tmp_path, now - timedelta(minutes=5), "nightly", complete=False)
    removed = backup.prune(tmp_path)
    assert set(removed) == {*nightly[7:], *upgrades[3:], stale}
    assert young.exists(), "a directory younger than a day may be being written"
    assert all(p.exists() for p in nightly[:7] + upgrades[:3])


def test_a_prune_keeps_three_pre_restore_and_seven_manual_backups(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    before = [_fake_backup(tmp_path, now - timedelta(days=d), "pre-restore") for d in range(1, 6)]
    manual = [_fake_backup(tmp_path, now - timedelta(days=d, hours=1), "manual") for d in range(1, 10)]
    removed = backup.prune(tmp_path)
    assert set(removed) == {*before[3:], *manual[7:]}
    assert all(p.exists() for p in before[:3] + manual[:7])


def test_a_prune_that_cannot_remove_a_directory_says_so_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    old = [_fake_backup(tmp_path, now - timedelta(days=d), "manual") for d in range(1, 10)]
    real_rmtree = shutil.rmtree

    def refuse(path: Any, *a: Any, **k: Any) -> None:
        if Path(path) == old[7]:
            raise PermissionError(13, "Permission denied", str(path))
        real_rmtree(path, *a, **k)

    monkeypatch.setattr(backup.shutil, "rmtree", refuse)
    removed = backup.prune(tmp_path)
    assert removed == [old[8]], "the other one is still removed"
    assert "could not remove" in capsys.readouterr().err and old[7].exists()


# ───────────────────────────── restore ─────────────────────────────


def test_a_restore_stops_the_writers_and_puts_every_database_and_the_bucket_back(engine: Engine) -> None:
    (engine.state / "objects" / "a.txt").write_text("kept")
    engine.finish("wi-1")
    directory = backup.create(engine.stack, engine.backups)
    (engine.state / "objects" / "a.txt").write_text("damaged")
    (engine.state / "objects" / "extra.txt").write_text("written after the backup")
    engine.log.unlink()
    stopped = backup.restore(engine.stack, directory)
    assert sorted(stopped) == ["api", "edge", "web", "worker"], "everything but the data services"
    assert engine.with_("stop") and not any(
        {"postgres", "objectstore"} & set(c["argv"][c["argv"].index("stop") + 1 :])
        for c in engine.with_("stop")
    )
    assert sorted(p.name for p in (engine.state / "restored").iterdir()) == sorted(backup.DATABASES)
    restore_calls = engine.with_("pg_restore")
    assert all({"--clean", "--create", "--if-exists"} <= set(c["argv"]) for c in restore_calls)
    assert (engine.state / "objects" / "a.txt").read_text() == "kept"
    assert not (engine.state / "objects" / "extra.txt").exists(), "the bucket is the backup's exactly"
    order = [next(w for w in c["argv"] if w in {"stop", "pg_restore", "rclone"}) for c in engine.calls() if
             {"stop", "pg_restore", "rclone"} & set(c["argv"])]  # fmt: skip
    assert order.index("stop") < order.index("pg_restore") < len(order) - 1 and order[-1] == "rclone"


def test_a_restore_into_an_installation_with_other_databases_is_refused(engine: Engine) -> None:
    directory = backup.create(engine.stack, engine.backups)
    other = backup.Stack(compose=engine.stack.compose, databases=("tranibor", "extra"))
    with pytest.raises(backup.BackupError, match="expects"):
        backup.restore(other, directory)


def test_a_name_that_is_not_an_identifier_is_refused() -> None:
    with pytest.raises(backup.BackupError):
        backup.Stack(compose=["docker"], databases=("tranibor; DROP DATABASE x",))


# ───────────────────────────── against a real PostgreSQL ─────────────────────────────


def _pg_answers() -> bool:
    if REAL_DOCKER is None:
        return False
    done = subprocess.run(
        [REAL_DOCKER, "exec", PG_CONTAINER, "pg_isready", "-U", PG_USER], capture_output=True, check=False
    )
    return done.returncode == 0


real_pg = pytest.mark.skipif(not _pg_answers(), reason=f"no PostgreSQL container {PG_CONTAINER!r} answers")

#: Forwards `compose … exec -T postgres <cmd>` to the real container; the rest (`config`, `stop`, `run`) is
#: the scripted engine's, so the bucket stays a directory.
FORWARD = """#!{python}
import os, subprocess, sys
argv = sys.argv[1:]
if "exec" in argv:
    cmd = argv[argv.index("exec") + 3:]
    sys.exit(subprocess.run(["{docker}", "exec", "-i", "{container}", *cmd], check=False).returncode)
os.execv("{fake}", ["{fake}", *argv])
"""


class Real:
    def __init__(self, engine: Engine, tmp: Path) -> None:
        suffix = uuid.uuid4().hex[:8]
        self.platform, self.other = f"t_s89_30_{suffix}", f"t_s89_30_o_{suffix}"
        forward = tmp / "forward"
        forward.write_text(
            FORWARD.format(
                python=sys.executable, docker=REAL_DOCKER, container=PG_CONTAINER, fake=engine.program
            )
        )
        forward.chmod(forward.stat().st_mode | stat.S_IEXEC)
        self.stack = backup.Stack(
            compose=[str(forward), "compose"],
            superuser=PG_USER,
            databases=(self.platform, self.other),
            version="9.9.9",
        )
        for name in self.stack.databases:
            self.sql("postgres", f"CREATE DATABASE {name}")
        self.sql(
            self.platform,
            "CREATE TABLE work_items (id text PRIMARY KEY, title text, closed_at timestamptz);"
            " INSERT INTO work_items VALUES ('wi-done', 'the finished one', now()),"
            " ('wi-open', 'still open', NULL)",
        )
        self.sql(self.other, "CREATE TABLE note (body text); INSERT INTO note VALUES ('temporal history')")

    def sql(self, database: str, text: str) -> str:
        done = subprocess.run(
            [str(REAL_DOCKER), "exec", PG_CONTAINER, "psql", "-U", PG_USER, "-d", database, "-At",
             "-v", "ON_ERROR_STOP=1", "-c", text],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def databases(self) -> list[str]:
        return self.sql("postgres", "SELECT datname FROM pg_database").splitlines()

    def drop(self) -> None:
        for name in (*self.stack.databases, f"{self.platform}_proof"):
            self.sql("postgres", f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def real(engine: Engine, tmp_path: Path) -> Any:
    made = Real(engine, tmp_path)
    yield made
    made.drop()


@real_pg
def test_a_finished_work_item_is_back_after_a_restore(engine: Engine, real: Real) -> None:
    """A real `pg_dump -Fc --create` and `pg_restore --clean --create` of two databases: the platform's work
    item that ended is damaged, then restored from the backup, and it ended again."""
    directory = backup.create(real.stack, engine.backups, kind="manual")
    assert json.loads((directory / "MANIFEST.json").read_text())["finished_work_items"] == ["wi-done"]
    real.sql(real.platform, "DELETE FROM work_items; ")
    real.sql(real.other, "DROP TABLE note")
    assert real.sql(real.platform, "SELECT count(*) FROM work_items") == "0"
    backup.restore(real.stack, directory)
    assert real.sql(real.platform, "SELECT id FROM work_items WHERE closed_at IS NOT NULL") == "wi-done"
    assert real.sql(real.platform, "SELECT count(*) FROM work_items") == "2"
    assert real.sql(real.other, "SELECT body FROM note") == "temporal history"


@real_pg
def test_the_nightly_proof_restores_a_finished_work_item_and_leaves_nothing_behind(
    engine: Engine, real: Real
) -> None:
    directory = backup.create(real.stack, engine.backups, kind="nightly")
    # The live database loses everything after the backup: only the RESTORED copy can still show the item.
    real.sql(real.platform, "DELETE FROM work_items")
    live = real.sql(real.platform, "SELECT count(*) FROM work_items")
    proof = backup.prove(real.stack, directory)
    assert proof.ok and proof.restored == 1, proof.detail
    assert f"{real.platform}_proof" not in real.databases(), "the scratch database is dropped"
    assert real.sql(real.platform, "SELECT count(*) FROM work_items") == live, (
        "the live database is untouched"
    )


@real_pg
def test_the_proof_fails_when_a_finished_work_item_is_not_in_the_dump(
    engine: Engine, real: Real, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mutation: the manifest says an item had ended that the dump does not hold."""
    monkeypatch.setattr(type(real.stack), "finished_work_items", lambda self: ["wi-done", "wi-ghost"])
    directory = backup.create(real.stack, engine.backups)
    proof = backup.prove(real.stack, directory)
    assert not proof.ok and "wi-ghost" in proof.detail
    assert f"{real.platform}_proof" not in real.databases(), "dropped on a failed proof too"


@real_pg
def test_the_proof_does_not_take_a_live_item_for_a_restored_one(engine: Engine, real: Real) -> None:
    """An item finished in the live database after the backup, which the manifest wrongly lists: the dump
    lacks it, so the proof must fail (reading the live database would find it)."""
    directory = backup.create(real.stack, engine.backups)
    real.sql(real.platform, "INSERT INTO work_items VALUES ('wi-late', 'after', now())")
    manifest = directory / "MANIFEST.json"
    data = json.loads(manifest.read_text())
    data["finished_work_items"].append("wi-late")
    manifest.write_text(json.dumps(data))
    complete = json.loads((directory / "COMPLETE").read_text())
    complete["files"]["MANIFEST.json"] = backup._sha256(manifest)
    (directory / "COMPLETE").write_text(json.dumps(complete))
    assert backup.verify(directory) == []
    proof = backup.prove(real.stack, directory)
    assert not proof.ok and "wi-late" in proof.detail


@real_pg
def test_the_proof_refuses_a_backup_with_nothing_finished_to_find(engine: Engine, real: Real) -> None:
    real.sql(real.platform, "UPDATE work_items SET closed_at = NULL")
    directory = backup.create(real.stack, engine.backups)
    proof = backup.prove(real.stack, directory)
    assert not proof.ok and "nothing to prove" in proof.detail
    assert backup.prove(real.stack, directory, allow_empty=True).ok


@real_pg
def test_the_proof_refuses_a_backup_that_does_not_verify(engine: Engine, real: Real) -> None:
    directory = backup.create(real.stack, engine.backups)
    (directory / "postgres" / f"{real.platform}.dump").write_bytes(b"not a dump")
    proof = backup.prove(real.stack, directory)
    assert not proof.ok and "does not verify" in proof.detail
    assert f"{real.platform}_proof" not in real.databases()


# ───────────────────────────── by hand ─────────────────────────────


def test_the_script_runs_by_hand_without_the_cli(tmp_path: Path) -> None:
    """A person without the CLI: `python backup.py --data-dir <dir> verify` over a backup directory."""
    fake = _fake_backup(tmp_path / "data" / "backups", datetime.now(UTC), "manual")
    done = subprocess.run(
        [sys.executable, "-I", str(SOURCE), "--data-dir", str(tmp_path / "data"), "verify", fake.name],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0 and "every file is what was written" in done.stdout, done.stderr
    (fake / "MANIFEST.json").write_text("{}")
    again = subprocess.run(
        [sys.executable, "-I", str(SOURCE), "--data-dir", str(tmp_path / "data"), "verify", fake.name],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert again.returncode == 1 and "was changed" in again.stdout


def test_the_script_imports_nothing_but_the_standard_library() -> None:
    import ast

    tree = ast.parse(SOURCE.read_text())
    imported = {
        (n.module or "").split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
        for n in ast.walk(tree)
        for a in (n.names if isinstance(n, (ast.Import, ast.ImportFrom)) else [])
    }
    assert imported <= set(sys.stdlib_module_names), sorted(imported - set(sys.stdlib_module_names))
