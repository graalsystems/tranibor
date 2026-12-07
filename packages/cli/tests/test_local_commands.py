"""`tranibor local init|status|doctor|open|down|logs` (S89-28, ADR 0243 §2): a fake `docker` on the
PATH, every `--json` output validated against `local-status.schema.json`, the bundle byte for byte."""

from __future__ import annotations

import json
import os
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from local_harness import ROOT, Fakes, install, valid
from tranibor_cli.local import bundle, envfile, keys, release
from tranibor_cli.main import app
from tranibor_core.owner_ticket import verify_owner_ticket
from typer.testing import CliRunner

OWNER = "owner@example.org"


def cli(*args: str, data: Path, input_: str | None = None) -> Any:
    return CliRunner().invoke(app, ["local", *args, "--data-dir", str(data)], input=input_)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    return install(tmp_path, monkeypatch)


@pytest.fixture
def initialised(data: Path, fakes: Fakes) -> Path:
    done = cli("init", "--email", OWNER, data=data)
    assert done.exit_code == 0, done.output
    return data


# ───────────────────────────── init ─────────────────────────────


def test_init_writes_the_data_directory_the_secrets_and_the_owner_key(data: Path) -> None:
    done = cli("init", "--email", OWNER, "--port", "8711", data=data)
    assert done.exit_code == 0, done.output
    for name in ("secrets.env", "owner.key"):
        assert stat.S_IMODE((data / name).stat().st_mode) == 0o600, name
    assert stat.S_IMODE((data / "owner.pub").stat().st_mode) == 0o644
    assert stat.S_IMODE(data.stat().st_mode) & 0o066 == 0, "no one else lists or writes the data directory"
    assert json.loads((data / "local.json").read_text()) == {"owner_email": OWNER, "loopback_port": 8711}
    required, _ = bundle.secret_names()
    written = envfile.names_in((data / "secrets.env").read_text())
    assert set(written) == set(required)
    assert all(written[name] for name in required)
    # The owner's key pair is a pair: a ticket signed with the private half verifies against the public one.
    from tranibor_core.owner_ticket import sign_owner_ticket

    ticket = sign_owner_ticket((data / "owner.key").read_bytes())
    assert verify_owner_ticket(ticket, (data / "owner.pub").read_bytes()).jti


def test_init_keeps_secrets_the_platform_can_read_back(data: Path) -> None:
    """Each secret is in the shape the platform parses it in: the keyrings, the PEM keys, the master key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519
    from tranibor_core.temporal_connection import parse_codec_keys

    cli("init", "--email", OWNER, data=data)
    values = envfile.names_in((data / "secrets.env").read_text())
    assert len(parse_codec_keys(values["TRANIBOR_TEMPORAL_CODEC_KEYS"])) == 1
    assert values["TRANIBOR_SECRETS_KEKS"].startswith("k1:")
    assert values["TRANIBOR_GATEWAY_MASTER_KEY"].startswith("sk-")
    for name, kind in (
        ("TRANIBOR_RUN_TOKEN_PRIVATE_KEY", ec.EllipticCurvePrivateKey),
        ("TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY", ec.EllipticCurvePrivateKey),
        ("TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY", ed25519.Ed25519PrivateKey),
    ):
        assert isinstance(serialization.load_pem_private_key(values[name].encode(), password=None), kind), (
            name
        )
    passwords = [values[n] for n in values if n.startswith("TRANIBOR_DB_")]
    assert len(set(passwords)) == len(passwords), "each role has its own password"


def test_init_never_overwrites_a_secret(data: Path) -> None:
    cli("init", "--email", OWNER, data=data)
    before = (data / "secrets.env").read_bytes(), (data / "owner.key").read_bytes()
    again = cli("init", "--email", "someone@else.org", data=data)
    assert again.exit_code == 0 and "already initialised" in again.output
    assert ((data / "secrets.env").read_bytes(), (data / "owner.key").read_bytes()) == before
    (data / "owner.pub").unlink()
    partial = cli("init", "--email", OWNER, data=data)
    assert partial.exit_code == 1 and "partly initialised" in partial.output
    assert (data / "owner.key").read_bytes() == before[1]


def test_init_needs_the_owner_s_address(data: Path) -> None:
    done = cli("init", data=data)
    assert done.exit_code == 1 and "--email" in done.output
    assert not (data / "secrets.env").exists()


def test_every_secret_of_the_bundle_has_a_generator() -> None:
    required, _ = bundle.secret_names()
    assert set(keys.generate(required)) == set(required)
    with pytest.raises(ValueError, match="TRANIBOR_A_NEW_SECRET"):
        keys.generate([*required, "TRANIBOR_A_NEW_SECRET"])


def test_the_secrets_file_survives_compose_s_own_reader(data: Path) -> None:
    """`docker compose config` reads `secrets.env` as `init` wrote it, PEM keys included: the key comes out
    with its real newlines."""
    import shutil
    import subprocess

    docker = shutil.which("docker")
    if (
        docker is None
        or subprocess.run([docker, "compose", "version"], check=False, capture_output=True).returncode
    ):
        pytest.skip("no Docker CLI with Compose here")
    cli("init", "--email", OWNER, data=data)
    values = envfile.names_in((data / "secrets.env").read_text())
    release_env = envfile.render(
        {n: ("0.0.0" if n.endswith("VERSION") else "sha256:" + "a" * 64) for n in bundle.release_names()}
    )
    (data / "release.env").write_text(release_env)
    bundle.extract(data / "bundle")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(data),
        "TRANIBOR_DATA_DIR": str(data),
        "TRANIBOR_OWNER_EMAIL": OWNER,
    }
    command = [docker, "compose", "-f", str(data / "bundle/compose.yaml")]
    for name in ("secrets.env", "release.env"):
        command += ["--env-file", str(data / name)]
    done = subprocess.run(
        [*command, "config", "--format", "json"], check=False, capture_output=True, text=True, env=env
    )
    assert done.returncode == 0, done.stderr
    api = json.loads(done.stdout)["services"]["api"]["environment"]
    assert api["TRANIBOR_SESSION_SECRET"] == values["TRANIBOR_SESSION_SECRET"]
    assert api["TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY"] == values["TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY"]
    assert api["TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY"].startswith("-----BEGIN PRIVATE KEY-----\n")


# ───────────────────────────── status, doctor ─────────────────────────────


def test_status_of_an_installation_that_was_never_initialised(data: Path, fakes: Fakes) -> None:
    done = cli("status", "--json", data=data)
    assert done.exit_code == 0, done.output
    document = json.loads(done.output)
    valid(document)
    assert document["stack"]["state"] == "not_initialised"
    assert fakes.calls() == [], "nothing is asked of the engine before there is an installation"


def test_status_says_running_when_every_service_is_up(initialised: Path, fakes: Fakes) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"] == {
        "state": "running",
        "version": "1.2.3",
        "engine": "docker",
        "url": "http://127.0.0.1:8700",
    }
    names = {s["name"] for s in document["services"]}
    assert {"postgres", "api", "worker", "edge"} <= names and "runner" not in names
    assert not names & {"edge-relay", "relay-agent"}, "the relay's services run only once a relay is enabled"
    assert document["runner"]["state"] == "not_installed" and document["checks"] == []


@pytest.mark.parametrize(
    ("override", "state"),
    [
        ({"api": {"Health": "starting"}}, "starting"),
        ({"worker": {"State": "created"}}, "starting"),
        ({"api": {"Health": "unhealthy"}}, "degraded"),
        ({"worker": {"State": "exited", "ExitCode": 1}}, "degraded"),
        ({"migrate": {"State": "exited", "ExitCode": 1}}, "degraded"),
        ({"migrate": {"State": "running"}}, "starting"),
    ],
)
def test_status_tells_starting_from_degraded(
    initialised: Path, fakes: Fakes, override: dict[str, Any], state: str
) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    fakes.services(**override)
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"]["state"] == state


def test_status_says_degraded_when_an_always_started_service_is_missing(
    initialised: Path, fakes: Fakes
) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    fakes.services()
    lines = fakes.ps.read_text().splitlines()
    kept = [line for line in lines if json.loads(line)["Service"] != "worker"]
    assert len(kept) == len(lines) - 1
    fakes.ps.write_text("\n".join(kept))
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"]["state"] == "degraded"
    assert {"name": "worker", "state": "missing", "health": None} in document["services"]


def test_status_says_unavailable_when_ps_fails_on_a_started_installation(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    monkeypatch.setenv("FAKE_PS_FAILS", "1")
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"]["state"] == "unavailable" and document["stack"]["url"] is None


def test_write_private_never_replaces_without_being_told_to(tmp_path: Path) -> None:
    target = tmp_path / "secret.env"
    envfile.write_private(target, "A=1\n")
    with pytest.raises(FileExistsError):
        envfile.write_private(target, "A=2\n")
    assert target.read_text() == "A=1\n"
    envfile.write_private(target, "A=3\n", replace=True)
    assert target.read_text() == "A=3\n"


def test_the_podman_socket_is_handed_to_compose_when_only_it_answers(
    initialised: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "podman").mkdir(parents=True)
    (run_dir / "podman" / "podman.sock").write_text("")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    from tranibor_cli.local import engine

    real = engine.run
    seen: list[dict[str, str] | None] = []

    def run(argv: Any, **kw: Any) -> Any:
        if list(argv)[1:2] == ["version"]:
            seen.append(kw.get("env"))
            if kw.get("env") is None:  # the default socket does not answer
                import subprocess

                return subprocess.CompletedProcess(list(argv), 1, "", "no daemon")
        return real(argv, **kw)

    monkeypatch.setattr(engine, "run", run)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    found = engine.find()
    assert found.host == f"unix://{run_dir}/podman/podman.sock"
    assert seen[-1] is not None and seen[-1]["DOCKER_HOST"] == found.host


def test_status_says_stopped_when_no_container_exists(initialised: Path, fakes: Fakes) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    fakes.ps.write_text("")
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"]["state"] == "stopped" and {s["state"] for s in document["services"]} == {
        "missing"
    }


def test_status_without_an_engine_is_unavailable(
    initialised: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    document = json.loads(cli("status", "--json", data=initialised).output)
    valid(document)
    assert document["stack"]["state"] == "unavailable" and document["services"] == []


def test_doctor_names_the_engine_it_found(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "shipped_manifest", lambda: {"version": "1.2.3", "images": {}})
    done = cli("doctor", "--json", data=initialised)
    assert done.exit_code == 0, done.output
    document = json.loads(done.output)
    valid(document)
    checks = {c["name"]: c for c in document["checks"]}
    assert checks["engine"] == {"name": "engine", "ok": True, "detail": "docker, Compose 2.40.3"}
    assert all(c["ok"] for c in checks.values()), checks
    monkeypatch.setenv("FAKE_ENGINE", "podman")
    podman = {c["name"]: c for c in json.loads(cli("doctor", "--json", data=initialised).output)["checks"]}
    assert podman["engine"]["detail"].startswith("podman")


def test_doctor_refuses_compose_v1_and_a_missing_engine(
    initialised: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_COMPOSE_VERSION", "1.29.2")
    done = cli("doctor", "--json", data=initialised)
    engine = {c["name"]: c for c in json.loads(done.output)["checks"]}["engine"]
    assert done.exit_code == 1 and not engine["ok"] and "Compose v2 is required" in engine["detail"]
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    engine = {c["name"]: c for c in json.loads(cli("doctor", "--json", data=initialised).output)["checks"]}[
        "engine"
    ]
    assert not engine["ok"] and "no container engine" in engine["detail"]


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX modes")
def test_doctor_fails_on_a_secrets_file_others_can_read(initialised: Path, fakes: Fakes) -> None:
    (initialised / "secrets.env").chmod(0o644)
    done = cli("doctor", "--json", data=initialised)
    checks = {c["name"]: c for c in json.loads(done.output)["checks"]}
    assert done.exit_code == 1 and not checks["secrets_env.mode"]["ok"]


def test_doctor_fails_on_a_subscription_credential_in_secrets_and_leaks_nothing(
    initialised: Path, fakes: Fakes
) -> None:
    token = "sk-ant-oat01-" + "Z" * 40
    with (initialised / "secrets.env").open("a") as handle:
        handle.write(f"ANTHROPIC_API_KEY={token}\n")
    done = cli("doctor", "--json", data=initialised)
    assert done.exit_code == 1 and token not in done.output
    assert not {c["name"]: c for c in json.loads(done.output)["checks"]}["secrets_env.no_subscription"]["ok"]


def test_doctor_names_a_missing_secret(initialised: Path, fakes: Fakes) -> None:
    text = (
        (initialised / "secrets.env")
        .read_text()
        .replace("TRANIBOR_EGRESS_REPORT_KEY=", "# TRANIBOR_EGRESS_REPORT_KEY=")
    )
    (initialised / "secrets.env").write_text(text)
    checks = {c["name"]: c for c in json.loads(cli("doctor", "--json", data=initialised).output)["checks"]}
    assert (
        not checks["secrets_env.complete"]["ok"]
        and "TRANIBOR_EGRESS_REPORT_KEY" in checks["secrets_env.complete"]["detail"]
    )


# ───────────────────────────── open ─────────────────────────────


def test_open_signs_a_ticket_the_api_would_accept(initialised: Path) -> None:
    done = cli("open", "--print-url", data=initialised)
    assert done.exit_code == 0, done.output
    url = done.output.strip()
    assert url.startswith("http://127.0.0.1:8700/auth/owner#")
    ticket = url.split("#", 1)[1]
    verified = verify_owner_ticket(ticket, (initialised / "owner.pub").read_bytes(), datetime.now(UTC))
    assert (verified.expires_at - verified.issued_at).total_seconds() <= 60
    other = cli("open", "--print-url", data=initialised).output.strip().split("#", 1)[1]
    assert verify_owner_ticket(other, (initialised / "owner.pub").read_bytes()).jti != verified.jti


def test_open_json_carries_the_url_and_validates(initialised: Path, fakes: Fakes) -> None:
    document = json.loads(cli("open", "--print-url", "--json", data=initialised).output)
    valid(document)
    assert document["open_url"].startswith("http://127.0.0.1:8700/auth/owner#")
    assert cli("open", "--json", data=initialised).exit_code == 1


def test_open_needs_an_initialised_installation(data: Path) -> None:
    done = cli("open", "--print-url", data=data)
    assert done.exit_code == 1 and "tranibor local init" in done.output


# ───────────────────────────── down, logs ─────────────────────────────


def test_down_stops_the_stack_and_never_removes_a_volume(initialised: Path, fakes: Fakes) -> None:
    assert "never started" in cli("down", data=initialised).output
    assert fakes.compose_verbs("down") == []
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    bundle.extract(initialised / "bundle")
    done = cli("down", data=initialised)
    assert done.exit_code == 0, done.output
    (call,) = fakes.compose_verbs("down")
    assert call["argv"][-1] == "down" and not {"-v", "--volumes"} & set(call["argv"])


def test_logs_pass_the_service_and_refuse_an_unknown_one(initialised: Path, fakes: Fakes) -> None:
    (initialised / "release.env").write_text("TRANIBOR_VERSION=1.2.3\n")
    assert cli("logs", "nonsense", data=initialised).exit_code == 1
    assert cli("logs", "api", "--tail", "5", data=initialised).exit_code == 0
    (call,) = fakes.compose_verbs("logs")
    assert call["argv"][-3:] == ["--tail", "5", "api"]


# ───────────────────────────── the bundle ─────────────────────────────


def test_the_bundle_is_byte_identical_to_deploy_personal() -> None:
    """ADR 0243 §2: the CLI's copy is `deploy/personal/`: four files, `Caddyfile.relay` included."""
    deploy = ROOT / "deploy" / "personal"
    on_disk = sorted(
        p.relative_to(deploy).as_posix()
        for p in deploy.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts  # what importing backup.py leaves behind
    )
    assert on_disk == sorted(bundle.FILES), "the bundle the CLI ships lists exactly deploy/personal's files"
    assert "Caddyfile.relay" in bundle.FILES
    for name in bundle.FILES:
        assert bundle._source(name) == (deploy / name).read_bytes(), (
            f"{name} differs: copy deploy/personal/ again"
        )
        wanted_executable = bool((deploy / name).stat().st_mode & stat.S_IXUSR)
        assert wanted_executable == name.endswith(bundle.EXECUTABLE_SUFFIX), name


def test_extract_writes_the_files_readable_by_the_containers(tmp_path: Path) -> None:
    compose = bundle.extract(tmp_path / "bundle")
    assert compose == tmp_path / "bundle" / "compose.yaml"
    assert stat.S_IMODE((tmp_path / "bundle/initdb").stat().st_mode) == 0o755
    assert stat.S_IMODE((tmp_path / "bundle/initdb/01-roles.sh").stat().st_mode) == 0o755
    assert stat.S_IMODE(compose.stat().st_mode) == 0o644


def test_the_binary_s_build_carries_the_bundle() -> None:
    """The native binary is compiled: the build lists the bundle as package data, or the binary has none."""
    import ast

    tree = ast.parse((ROOT / "tools/cli_binary/build.py").read_text(encoding="utf-8"))
    (call,) = [
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and getattr(node.targets[0], "id", "") == "CLI"
        and isinstance(node.value, ast.Call)
    ]
    package_data = next(ast.literal_eval(k.value) for k in call.keywords if k.arg == "package_data")
    assert "tranibor_cli" in package_data


# ───────────────────────────── backup and restore (S89-30) ─────────────────────────────


def _started(data: Path, fakes: Fakes) -> Path:
    """An installation that was started once: a release.env, as `up` writes it."""
    envfile.write_private(data / "release.env", "TRANIBOR_VERSION=1.2.3\n")
    bundle.extract(data / "bundle")
    return data


def _backups(data: Path) -> list[Path]:
    return sorted(p for p in (data / "backups").glob("2*") if (p / "COMPLETE").exists())


def test_backup_saves_and_a_nightly_run_leaves_a_recent_one_alone(initialised: Path, fakes: Fakes) -> None:
    _started(initialised, fakes)
    done = cli("backup", data=initialised)
    assert done.exit_code == 0, done.output
    (saved,) = _backups(initialised)
    assert stat.S_IMODE(saved.stat().st_mode) == 0o700
    secrets = envfile.names_in((initialised / "secrets.env").read_text()).values()
    held = b"".join(p.read_bytes() for p in saved.rglob("*") if p.is_file())
    assert not any(v.encode() in held for v in secrets if v), "a backup holds no value of secrets.env"
    assert b"BEGIN" not in held, "nor the owner key"
    calls = len(fakes.calls("docker"))
    again = cli("backup", "--nightly", data=initialised)
    assert again.exit_code == 0 and "skipped" in again.output
    assert len(fakes.calls("docker")) == calls, "a recent backup asks the engine for nothing"
    assert len(_backups(initialised)) == 1


def test_backup_of_an_installation_never_started_says_so(initialised: Path, fakes: Fakes) -> None:
    done = cli("backup", data=initialised)
    assert done.exit_code == 1 and "nothing to back up" in done.output


def test_restore_asks_before_it_replaces_and_saves_the_present_state(initialised: Path, fakes: Fakes) -> None:
    _started(initialised, fakes)
    assert cli("backup", data=initialised).exit_code == 0
    (first,) = _backups(initialised)
    listed = cli("restore", "--list", data=initialised)
    assert first.name in listed.output
    refused = cli("restore", data=initialised)
    assert refused.exit_code == 1 and "--yes" in refused.output
    quiet = len(fakes.compose_verbs("stop"))  # the backup's own quiet moment
    assert len(fakes.compose_verbs("stop")) == quiet, "nothing more is stopped without --yes"
    # Another second, so the safety backup has a name of its own.
    import time

    time.sleep(1.1)
    done = cli("restore", first.name, "--yes", data=initialised)
    assert done.exit_code == 0, done.output
    assert len(_backups(initialised)) == 2, "the present state was saved first"
    assert json.loads((_backups(initialised)[-1] / "MANIFEST.json").read_text())["kind"] == "pre-restore"
    assert len(fakes.compose_verbs("stop")) > quiet, "the writers were stopped"
    assert "tranibor local up" in done.output


def test_restore_refuses_a_backup_that_does_not_verify(initialised: Path, fakes: Fakes) -> None:
    _started(initialised, fakes)
    assert cli("backup", data=initialised).exit_code == 0
    (saved,) = _backups(initialised)
    (saved / "MANIFEST.json").write_text("{}")
    quiet = len(fakes.compose_verbs("stop"))  # the backup's own quiet moment
    done = cli("restore", "--yes", data=initialised)
    assert done.exit_code == 1 and "does not verify" in done.output
    assert len(fakes.compose_verbs("stop")) == quiet


def test_doctor_warns_of_an_old_backup_and_of_one_on_the_data_disk_without_failing(
    initialised: Path, fakes: Fakes
) -> None:
    _started(initialised, fakes)
    empty = json.loads(cli("doctor", "--json", data=initialised).output)
    names = {c["name"]: c for c in empty["checks"]}
    assert not names["backup.recent"]["ok"] and "no complete backup" in names["backup.recent"]["detail"]
    assert not names["backup.location"]["ok"], "<data>/backups is the data directory's own disk"
    valid(empty)
    assert empty["backups"] == {"last": None, "location": str(initialised / "backups")}
    assert cli("backup", data=initialised).exit_code == 0
    fresh = json.loads(cli("doctor", "--json", data=initialised).output)
    assert {c["name"]: c["ok"] for c in fresh["checks"]}["backup.recent"] is True
    assert fresh["backups"]["last"] is not None
    valid(fresh)
    (saved,) = _backups(initialised)
    old = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=40)
    marker = json.loads((saved / "COMPLETE").read_text())
    marker["finished_at"] = old.isoformat()
    (saved / "COMPLETE").write_text(json.dumps(marker))
    stale = json.loads(cli("doctor", "--json", data=initialised).output)
    recent = {c["name"]: c for c in stale["checks"]}["backup.recent"]
    assert not recent["ok"] and "40 h old" in recent["detail"]
    # Warnings: the exit code follows the other checks, which pass or fail as before.
    other = [c for c in stale["checks"] if not c["name"].startswith("backup.") and not c["ok"]]
    assert cli("doctor", data=initialised).exit_code == (1 if other else 0)


def test_a_backup_directory_off_the_data_disk_is_not_warned_of(initialised: Path, fakes: Fakes) -> None:
    from tranibor_cli.local import backup as local_backup

    assert local_backup.same_disk(initialised / "backups" / "new", initialised) is True
    assert local_backup.same_disk(Path("/dev/shm"), initialised) is (
        Path("/dev/shm").stat().st_dev == initialised.stat().st_dev
    )


def test_backup_schedule_prints_a_timer_and_makes_nothing(initialised: Path, fakes: Fakes) -> None:
    done = cli("backup", "--schedule", data=initialised)
    assert done.exit_code == 0
    assert "backup --nightly" in done.output and str(initialised) in done.output
    assert not fakes.calls("docker") and not (initialised / "backups").exists()
