"""`tranibor local up` (S89-28, ADR 0243 §2, ADR 0242 §7): the release it writes, its arguments to compose,
and the subscription credentials it refuses.

The bundle declares `x-release-env`: each image of this repository is `<image>:${TRANIBOR_VERSION}@${TRANIBOR_
<COMPONENT>_DIGEST}`, so `up` writes `<data>/release.env` from a verified source and hands it to compose as a
second `--env-file`. A real `docker compose config` on exactly `up`'s arguments checks the two meet.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from local_harness import Fakes, digest_of, install
from tranibor_cli.local import bundle, envfile, migrated, release
from tranibor_cli.local.paths import Layout
from tranibor_cli.main import app
from tranibor_core.publishing import PUBLISHING, SIGNING_ISSUER
from typer.testing import CliRunner

REAL_DOCKER = shutil.which("docker")
VERSION = "1.2.3"
SHA = "sha256:" + "ab" * 32
TOKEN = "sk-ant-oat01-" + "Q" * 40
COMPONENTS = ("api", "orchestrator", "web", "outpost", "relay")


def cli(*args: str, data: Path) -> Any:
    return CliRunner().invoke(app, ["local", *args, "--data-dir", str(data)])


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    found = install(tmp_path, monkeypatch)
    monkeypatch.setattr("tranibor_cli.local.__version__", VERSION)
    monkeypatch.setattr("tranibor_cli.local.POLL_S", 0.0)
    # The runner beside the stack is `test_local_runner.py`'s: here `up` is about compose and the release.
    monkeypatch.setattr("tranibor_cli.local.runner.bring_up", lambda *a, **k: None)
    return found


@pytest.fixture
def initialised(data: Path, fakes: Fakes) -> Path:
    assert cli("init", "--email", "owner@example.org", data=data).exit_code == 0
    return data


def manifest(version: str = VERSION) -> dict[str, Any]:
    return {"version": version, "images": {c: "sha256:" + f"{i:x}" * 64 for i, c in enumerate(COMPONENTS, 1)}}


@pytest.fixture
def shipped(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    document = manifest()
    monkeypatch.setattr(release, "shipped_manifest", lambda: document)
    return document


# ───────────────────────────── release.env ─────────────────────────────


def test_up_writes_release_env_from_the_manifest_the_cli_ships(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any]
) -> None:
    done = cli("up", data=initialised)
    assert done.exit_code == 0, done.output
    written = envfile.names_in((initialised / "release.env").read_text())
    assert list(written) == bundle.release_names(), "the bundle's x-release-env, in its order"
    assert written["TRANIBOR_VERSION"] == VERSION
    for component in COMPONENTS:
        assert written[f"TRANIBOR_{component.upper()}_DIGEST"] == shipped["images"][component]
    assert fakes.calls("cosign") == [], "a shipped manifest needs no registry"
    assert stat_mode(initialised / "release.env") == 0o600


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_up_gives_compose_the_release_as_a_second_env_file(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any]
) -> None:
    assert cli("up", data=initialised).exit_code == 0
    (call,) = fakes.compose_verbs("up")
    assert call["argv"] == [
        "compose", "-f", str(initialised / "bundle" / "compose.yaml"),
        "--env-file", str(initialised / "secrets.env"),
        "--env-file", str(initialised / "release.env"),
        "up", "-d",
    ]  # fmt: skip
    assert (initialised / "bundle" / "Caddyfile.relay").is_file(), "edge-relay mounts it"


@pytest.mark.skipif(REAL_DOCKER is None, reason="no Docker CLI here")
def test_compose_config_on_the_shipped_bundle_and_exactly_ups_arguments(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any]
) -> None:
    """`docker compose config`, with the arguments and the environment `up` gave compose, resolves every image
    of the release to its version and digest, and refuses nothing: the CLI writes what the bundle reads."""
    assert REAL_DOCKER
    assert cli("up", data=initialised).exit_code == 0
    (call,) = fakes.compose_verbs("up")
    before_verb = call["argv"][: call["argv"].index("up")]
    probe = subprocess.run(
        [REAL_DOCKER, *before_verb, "config", "--format", "json"],
        check=False, capture_output=True, text=True, env=call["env"],
    )  # fmt: skip
    assert probe.returncode == 0, probe.stderr
    services = json.loads(probe.stdout)["services"]
    expected = {
        "api": "api", "migrate": "api", "egress": "api", "worker": "orchestrator", "web": "web",
    }  # fmt: skip
    for service, component in expected.items():
        image = f"{PUBLISHING.image_name(component)}:{VERSION}@{shipped['images'][component]}"
        assert services[service]["image"] == image, service
    # Without the release the same arguments refuse and name the file: the second --env-file carries it.
    without = [a for i, a in enumerate(before_verb) if i < before_verb.index("--env-file", 5)]
    refused = subprocess.run(
        [REAL_DOCKER, *without, "config", "--quiet"],
        check=False,
        capture_output=True,
        text=True,
        env=call["env"],
    )
    assert refused.returncode != 0 and "release.env" in refused.stderr


def test_a_manifest_of_another_version_is_refused(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "shipped_manifest", lambda: manifest("9.9.9"))
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "9.9.9" in done.output
    assert fakes.compose_verbs("up") == [] and not (initialised / "release.env").exists()


def test_a_manifest_digest_that_is_no_digest_is_refused(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = manifest()
    broken["images"]["web"] = "latest"
    monkeypatch.setattr(release, "shipped_manifest", lambda: broken)
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "web" in done.output and fakes.compose_verbs("up") == []


def test_without_a_manifest_the_digests_are_those_cosign_verified(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "shipped_manifest", lambda: None)
    assert cli("up", data=initialised).exit_code == 0
    written = envfile.names_in((initialised / "release.env").read_text())
    verifies = [c["argv"] for c in fakes.calls("cosign")]
    assert len(verifies) == len(COMPONENTS)
    for component in COMPONENTS:
        image = f"{PUBLISHING.image_name(component)}:{VERSION}"
        (argv,) = [a for a in verifies if a[1] == image]
        assert argv[argv.index("--certificate-identity") + 1] == PUBLISHING.signing_identity(
            f"refs/tags/v{VERSION}"
        )
        assert argv[argv.index("--certificate-oidc-issuer") + 1] == SIGNING_ISSUER
        assert written[f"TRANIBOR_{component.upper()}_DIGEST"] == digest_of(image)


def test_a_failed_verification_starts_nothing(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "shipped_manifest", lambda: None)
    monkeypatch.setenv("FAKE_COSIGN_FAILS", "1")
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "could not verify" in done.output
    assert fakes.compose_verbs("up") == [] and not (initialised / "release.env").exists()


def test_a_signature_naming_two_digests_starts_nothing(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "shipped_manifest", lambda: None)
    monkeypatch.setenv("FAKE_COSIGN_TWO", "1")
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "names no single digest" in done.output
    assert fakes.compose_verbs("up") == [] and not (initialised / "release.env").exists()


def test_up_does_not_say_stopped_when_ps_fails(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_PS_FAILS", "1")
    done = cli("up", "--timeout", "0", data=initialised)
    assert done.exit_code == 1 and "`docker compose ps` failed" in done.output
    assert "stopped" not in done.output


def test_with_no_verified_source_there_is_no_tag_fallback(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = install(tmp_path, monkeypatch, cosign=False)
    monkeypatch.setattr("tranibor_cli.local.__version__", VERSION)
    monkeypatch.setattr(release, "shipped_manifest", lambda: None)
    assert cli("init", "--email", "owner@example.org", data=data).exit_code == 0
    done = cli("up", data=data)
    assert done.exit_code == 1 and "cosign" in done.output and "cannot be verified" in done.output
    assert fakes.compose_verbs("up") == [] and not (data / "release.env").exists()


def test_a_tree_that_is_not_a_release_is_refused(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch, shipped: dict[str, Any]
) -> None:
    monkeypatch.setattr("tranibor_cli.local.__version__", "0.0.0+unknown")
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "no release" in done.output and fakes.compose_verbs("up") == []


def test_every_name_of_x_release_env_is_one_this_cli_resolves() -> None:
    needed = release.components()
    assert set(needed) == set(COMPONENTS), "a new image of the release needs its digest resolved here"
    assert sorted([*needed.values(), release.VERSION_VARIABLE]) == sorted(bundle.release_names())


# ───────────────────────────── subscription credentials ─────────────────────────────


def secrets_with(path: Path, line: str) -> None:
    with (path / "secrets.env").open("a") as handle:
        handle.write(line + "\n")


@pytest.mark.parametrize(
    "line",
    [
        f"ANTHROPIC_API_KEY={TOKEN}",
        f"OPENAI_API_KEY='{TOKEN}'",
        f"# a comment that keeps a copy: {TOKEN}",
        f'TRANIBOR_NOTE="{TOKEN}"',
        "CLAUDE_CODE_OAUTH_TOKEN=whatever-it-looks-like",
        "GOOGLE=ya29." + "a" * 30,
    ],
)
def test_up_refuses_a_subscription_credential_in_secrets_env_and_starts_nothing(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], line: str
) -> None:
    secrets_with(initialised, line)
    done = cli("up", data=initialised)
    assert done.exit_code == 1
    assert "subscription credential" in done.output and "secrets.env" in done.output
    assert TOKEN not in done.output and "whatever-it-looks-like" not in done.output, (
        "the refusal names a shape, never a value"
    )
    assert fakes.calls() == [], "not one call to docker or cosign: compose never ran"
    assert not (initialised / "release.env").exists() and not (initialised / "bundle").exists()


def test_up_refuses_one_in_what_it_sets_itself(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any]
) -> None:
    (initialised / "local.json").write_text(
        json.dumps({"owner_email": f"{TOKEN}@example.org", "loopback_port": 8700})
    )
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "the variables `tranibor local up` sets" in done.output
    assert TOKEN not in done.output
    assert fakes.calls() == [], "not one call to docker or cosign"
    assert not (initialised / "release.env").exists() and not (initialised / "bundle").exists()


def test_up_refuses_one_in_release_env(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        release, "resolve", lambda version: {"TRANIBOR_VERSION": version, "TRANIBOR_API_DIGEST": TOKEN}
    )
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "release.env" in done.output and TOKEN not in done.output
    # The digests are resolved first (docker may be asked for its version, cosign for a signature), so
    # this one is proved for compose and for the file only: no `compose up`, no release.env.
    assert fakes.compose_verbs("up") == [] and not (initialised / "release.env").exists()


@pytest.mark.parametrize("missing", ["TRANIBOR_POSTGRES_PASSWORD", None])
def test_up_refuses_a_secrets_file_that_lacks_a_required_secret(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], missing: str | None
) -> None:
    required, _ = bundle.secret_names()
    name = missing if missing in required else required[0]
    path = initialised / "secrets.env"
    path.write_text(
        "".join(line + "\n" for line in path.read_text().splitlines() if not line.startswith(f"{name}="))
    )
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and f"lacks {name}" in done.output
    assert fakes.calls() == [] and not (initialised / "release.env").exists()


def test_the_shell_s_variables_never_reach_compose(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A subscription token exported in the shell (as the vendor's own tool asks) and another installation's
    settings do not reach compose: it reads the shell before `secrets.env`, so `up` strips every variable the
    bundle names, `x-secrets-env.optional` included, and sets only its own three."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", TOKEN)
    monkeypatch.setenv("TRANIBOR_PUBLIC_URL", "https://elsewhere.example")
    monkeypatch.setenv("TRANIBOR_API_DIGEST", "sha256:" + "0" * 64)
    monkeypatch.setenv("TRANIBOR_VERSION", "6.6.6")
    monkeypatch.setenv("TRANIBOR_OTHER", "1")  # named by no file of the bundle: the prefix alone strips it
    monkeypatch.setenv("COMPOSE_PROFILES", "runner,gateway")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "elsewhere")
    monkeypatch.setenv("COMPOSE_IGNORE_ORPHANS", "1")
    monkeypatch.setenv("COMPOSE_PATH_SEPARATOR", ";")
    assert cli("up", data=initialised).exit_code == 0
    (call,) = fakes.compose_verbs("up")
    env = call["env"]
    assert "ANTHROPIC_API_KEY" not in env and "TRANIBOR_PUBLIC_URL" not in env
    assert "TRANIBOR_API_DIGEST" not in env and "TRANIBOR_VERSION" not in env
    assert "TRANIBOR_OTHER" not in env
    assert not [k for k in env if k.startswith("COMPOSE_")], "the bundle's own profiles and name decide"
    assert env["TRANIBOR_DATA_DIR"] == str(initialised) and env["TRANIBOR_OWNER_EMAIL"] == "owner@example.org"
    assert env["TRANIBOR_LOOPBACK_PORT"] == "8700"


# ───────────────────────────── waiting ─────────────────────────────


def test_up_fails_with_the_services_that_are_not_healthy(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any]
) -> None:
    fakes.services(api={"Health": "unhealthy"})
    done = cli("up", "--timeout", "0", data=initialised)
    assert done.exit_code == 1 and "api (running, unhealthy)" in done.output and "degraded" in done.output


def test_up_fails_when_compose_fails(
    initialised: Path, fakes: Fakes, shipped: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_UP_CODE", "3")
    done = cli("up", data=initialised)
    assert done.exit_code == 1 and "failed (3)" in done.output


def test_up_needs_init_first(data: Path, fakes: Fakes) -> None:
    done = cli("up", data=data)
    assert done.exit_code == 1 and "tranibor local init" in done.output and fakes.calls() == []


# ───────────────────────────── a backup before an upgrade (S89-30) ─────────────────────────────


def _start(data: Path, monkeypatch: pytest.MonkeyPatch, version: str) -> Any:
    monkeypatch.setattr("tranibor_cli.local.__version__", version)
    monkeypatch.setattr(release, "shipped_manifest", lambda: manifest(version))
    return cli("up", data=data)


def _saved(data: Path) -> list[Path]:
    return sorted(p for p in (data / "backups").glob("*") if (p / "COMPLETE").exists())


def test_a_version_change_backs_up_first(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0243 §9: the first start saves nothing; the same release saves nothing; another release is saved
    BEFORE compose is told to start it, as a `pre-upgrade` backup of the release that ran."""
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    assert _saved(initialised) == [], "nothing exists before the first start"
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    assert _saved(initialised) == [], "the same release is not an upgrade"
    before = len(fakes.calls("docker"))
    done = _start(initialised, monkeypatch, "1.2.3")
    assert done.exit_code == 0, done.output
    (saved,) = _saved(initialised)
    manifest_ = json.loads((saved / "MANIFEST.json").read_text())
    assert manifest_["kind"] == "pre-upgrade" and manifest_["version"] == "1.2.2", "the release that ran"
    verbs = [
        next(w for w in c["argv"][1:] if w in {"exec", "up", "run"})
        for c in fakes.calls("docker")[before:]
        if c["argv"][:1] == ["compose"] and {"exec", "up", "run"} & set(c["argv"])
    ]
    first_start = len(verbs) - 1 - verbs[::-1].index("up")
    assert "exec" in verbs[:first_start], "the databases are dumped before the new release is started"
    assert envfile.names_in((initialised / "release.env").read_text())["TRANIBOR_VERSION"] == "1.2.3"


def test_an_upgrade_whose_backup_fails_starts_nothing(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    started = len(fakes.compose_verbs("up"))
    monkeypatch.setenv("FAKE_EXEC_FAILS", "1")
    done = _start(initialised, monkeypatch, "1.2.3")
    assert done.exit_code == 1 and "backup failed" in done.output, done.output
    assert len(fakes.compose_verbs("up")) == started + 1, (
        "only the backup's `up -d --wait` of the data services"
    )
    assert envfile.names_in((initialised / "release.env").read_text())["TRANIBOR_VERSION"] == "1.2.2"
    assert _saved(initialised) == [], "an unfinished backup is not a backup"


def test_an_upgrade_of_a_stack_without_data_saves_nothing(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    monkeypatch.setenv("FAKE_NO_VOLUME", "1")
    assert _start(initialised, monkeypatch, "1.2.3").exit_code == 0
    assert not (initialised / "backups").exists()


def test_up_refuses_a_data_directory_migrated_by_a_newer_version(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0243 §9: the data directory records the release that last migrated it (once the stack was
    healthy); an older CLI refuses `up` before it saves, writes or starts anything, and names a restore."""
    assert _start(initialised, monkeypatch, "1.2.3").exit_code == 0
    assert (initialised / "migrated-by").read_text().strip() == "1.2.3"
    release_env = (initialised / "release.env").read_text()
    calls = len(fakes.calls("docker"))
    done = _start(initialised, monkeypatch, "1.2.2")
    assert done.exit_code == 1, done.output
    assert "local_downgrade_refused" in done.output and "1.2.3" in done.output, done.output
    assert "tranibor local restore" in done.output, "the way back is named"
    assert len(fakes.calls("docker")) == calls, "no engine call: nothing saved, stopped or started"
    assert (initialised / "release.env").read_text() == release_env, "release.env still names 1.2.3"
    assert (initialised / "migrated-by").read_text().strip() == "1.2.3"
    # A pre-release is older than its release; a newer or equal release goes through and is recorded.
    assert _start(initialised, monkeypatch, "1.2.3-rc.1").exit_code == 1
    assert _start(initialised, monkeypatch, "1.2.3").exit_code == 0
    assert _start(initialised, monkeypatch, "1.10.0").exit_code == 0
    assert (initialised / "migrated-by").read_text().strip() == "1.10.0", "numeric order, not text order"


def test_up_refuses_a_release_that_names_another_version_than_the_cli(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`migrated-by` records the CLI's `__version__`; if the release resolved names another version, the two
    sources disagree and the record would lie: `up` exits 1 before any engine call, write or record."""
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    recorded = (initialised / "migrated-by").read_text()
    release_env = (initialised / "release.env").read_text()
    calls = len(fakes.calls("docker"))
    monkeypatch.setattr("tranibor_cli.local.__version__", "1.2.3")
    other = release.resolve("1.2.2")
    assert other[release.VERSION_VARIABLE] == "1.2.2"
    monkeypatch.setattr(release, "resolve", lambda _version: other)
    done = cli("up", data=initialised)
    assert done.exit_code == 1, done.output
    assert "names 1.2.2" in done.output, done.output
    later = fakes.calls("docker")[calls:]  # the engine probe runs before the release is resolved
    assert all(c["argv"][:2] == ["compose", "version"] or c["argv"][0] == "version" for c in later), later
    assert (initialised / "release.env").read_text() == release_env
    assert (initialised / "migrated-by").read_text() == recorded, "the record is unchanged"
    assert not _saved(initialised), "no backup either"


def test_a_start_that_never_became_healthy_records_no_migration(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record says a release migrated the data: a start that failed before the stack was healthy has not
    proved it, so it must not lock the person out of the release they were on."""
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    monkeypatch.setenv("FAKE_EXEC_FAILS", "1")  # the pre-upgrade backup fails: nothing of 1.2.3 starts
    assert _start(initialised, monkeypatch, "1.2.3").exit_code == 1
    assert (initialised / "migrated-by").read_text().strip() == "1.2.2"


def test_a_start_whose_stack_never_became_healthy_leaves_the_record_where_it_was(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other way a start fails: compose ran (the migrations may have begun) but the health wait ends
    unhealthy. The record is written only after the wait: moving it before would fail this test."""
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    fakes.services(api={"Health": "unhealthy"})
    started = len(fakes.compose_verbs("up"))
    monkeypatch.setattr("tranibor_cli.local.__version__", "1.2.3")
    monkeypatch.setattr(release, "shipped_manifest", lambda: manifest("1.2.3"))
    done = cli("up", "--timeout", "0", data=initialised)
    assert done.exit_code == 1 and "api (running, unhealthy)" in done.output, done.output
    assert len(fakes.compose_verbs("up")) > started + 1, "compose was told to start the new release"
    assert (initialised / "migrated-by").read_text().strip() == "1.2.2"


def test_restoring_a_backup_from_before_the_upgrade_lets_the_older_release_start_again(
    initialised: Path, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The way back the refusal names (`tranibor local restore`) must lead somewhere: the restored data is
    the older release's, so the record follows the backup's version."""
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 0
    assert _start(initialised, monkeypatch, "1.2.3").exit_code == 0
    (saved,) = _saved(initialised)
    assert _start(initialised, monkeypatch, "1.2.2").exit_code == 1, "refused before the restore"
    time.sleep(1.1)  # the restore's own safety backup needs a name of its own
    done = cli("restore", saved.name, "--yes", data=initialised)
    assert done.exit_code == 0, done.output
    assert (initialised / "migrated-by").read_text().strip() == "1.2.2"
    time.sleep(1.1)  # `up` saves the stack it replaces (release.env still names 1.2.3): another name again
    done = _start(initialised, monkeypatch, "1.2.2")
    assert done.exit_code == 0, done.output


def test_the_record_follows_a_restore_to_a_known_version_and_is_forgotten_for_an_unknown_one(
    tmp_path: Path,
) -> None:
    layout = Layout(tmp_path)
    migrated.record(layout, "1.2.3")
    migrated.restored(layout, "1.2.2")
    assert migrated.recorded(layout) == "1.2.2"
    migrated.restored(layout, None)
    assert migrated.recorded(layout) is None and not layout.migrated_by.exists()
    migrated.record(layout, "1.2.3")
    migrated.restored(layout, "not a version")
    assert not layout.migrated_by.exists(), "a version that cannot be compared protects nothing"
    migrated.restored(layout, None)  # nothing to forget is not an error
    # Build metadata is accepted and does not take part in the order (as in the app's updater).
    assert migrated.is_older("1.2.3", "1.2.4+build.5") and not migrated.is_older("1.2.3+a", "1.2.3+b")
    migrated.record(layout, "1.2.3+build.5")
    assert migrated.recorded(layout) == "1.2.3+build.5"
