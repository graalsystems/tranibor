"""`tranibor local relay enable | disable | status` (S89-43, ADR 0244 §6): a fake `docker` on the PATH that
prints what the relay agent prints, every `--json` output validated against `local-status.schema.json`.

The agent's own pairing, key and certificate are proved elsewhere (`packages/sni-relay/tests/test_agent.py`,
`tests/relay/test_relay_end_to_end.py`); what is proved here is what the CLI asks of Compose, and keeps.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from local_harness import Fakes, install, valid
from tranibor_cli.local import release
from tranibor_cli.main import app
from typer.testing import CliRunner

REAL_DOCKER = shutil.which("docker")
VERSION = "1.2.3"
RELAY = "https://relay.example.org"
ID = "a2b3c4d5e6f7"
HOSTNAME = f"{ID}.relay.example.org"
COMPONENTS = ("api", "orchestrator", "web", "outpost", "relay")


def cli(*args: str, data: Path) -> Any:
    return CliRunner().invoke(app, ["local", *args, "--data-dir", str(data)])


def enable(data: Path, *more: str) -> Any:
    return cli("relay", "enable", "--relay", RELAY, *more, data=data)


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    found = install(tmp_path, monkeypatch)
    monkeypatch.setattr("tranibor_cli.local.__version__", VERSION)
    monkeypatch.setattr("tranibor_cli.local.POLL_S", 0.0)
    manifest = {
        "version": VERSION,
        "images": {c: "sha256:" + f"{i:x}" * 64 for i, c in enumerate(COMPONENTS, 1)},
    }
    monkeypatch.setattr(release, "shipped_manifest", lambda: manifest)
    return found


@pytest.fixture
def started(data: Path, fakes: Fakes) -> Path:
    """An installation initialised and `up`ed once: its release.env and its bundle exist."""
    assert cli("init", "--email", "owner@example.org", data=data).exit_code == 0
    assert cli("up", data=data).exit_code == 0
    return data


def agent_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *events: dict[str, Any], code: int = 0
) -> None:
    """What `docker compose run … relay-agent …` prints, one JSON object per line, and its exit code."""
    path = tmp_path / "agent-output.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_RUN", str(path))
    monkeypatch.setenv("FAKE_RUN_CODE", str(code))


def pairing_events(hostname: str = HOSTNAME) -> tuple[dict[str, Any], dict[str, Any]]:
    expires = (datetime.now(UTC) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        {
            "event": "code",
            "user_code": "BCDF-GHJK",
            "verification_uri": f"{RELAY}/pair",
            "expires_at": expires,
        },
        {"event": "paired", "id": hostname.split(".", 1)[0], "hostname": hostname, "relay": RELAY},
    )


def runs(fakes: Fakes) -> list[dict[str, Any]]:
    return fakes.compose_verbs("run")


# ───────────────────────────── what `enable` refuses, before it asks Compose ─────────────────────────────


@pytest.mark.parametrize(
    ("relay", "why"),
    [
        (None, "name the relay"),
        ("http://relay.example.org", "not a relay"),
        ("https://relay.example.org/pair", "not a relay"),
        ("https://user:pw@relay.example.org", "no user name or password"),
        ("relay.example.org", "not a relay"),
    ],
)
def test_enable_names_no_relay_and_assumes_none(
    started: Path, fakes: Fakes, relay: str | None, why: str
) -> None:
    done = cli("relay", "enable", *(["--relay", relay] if relay else []), data=started)
    assert done.exit_code == 1 and why in done.output, done.output
    assert runs(fakes) == [], "nothing was asked of the agent"
    assert json.loads((started / "local.json").read_text()).get("relay") is None


def test_enable_before_up_says_to_start_the_installation(data: Path, fakes: Fakes) -> None:
    assert cli("init", "--email", "owner@example.org", data=data).exit_code == 0
    done = enable(data)
    assert done.exit_code == 1 and "tranibor local up" in done.output
    assert runs(fakes) == []


def test_enable_after_a_start_by_a_version_without_the_agent_says_to_up_again(
    started: Path, fakes: Fakes
) -> None:
    text = (started / "release.env").read_text()
    (started / "release.env").write_text(
        "".join(line + "\n" for line in text.splitlines() if "RELAY_DIGEST" not in line)
    )
    done = enable(started)
    assert done.exit_code == 1 and "without the relay agent" in done.output
    assert runs(fakes) == []


def test_enable_refuses_a_subscription_credential_in_what_it_sets(started: Path, fakes: Fakes) -> None:
    done = cli(
        "relay", "enable", "--relay", "https://sk-ant-oat01-" + "Q" * 40 + ".example.org", data=started
    )
    assert done.exit_code == 1 and "subscription" in done.output.lower()
    assert runs(fakes) == []


# ───────────────────────────── enable ─────────────────────────────


def test_enable_pairs_in_the_agent_s_container_then_recreates_the_stack_on_the_relay_name(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_says(tmp_path, monkeypatch, *pairing_events())
    done = enable(started)
    assert done.exit_code == 0, done.output
    assert "BCDF-GHJK" in done.output and f"{RELAY}/pair" in done.output, "the owner is shown the code"
    assert f"https://{HOSTNAME}" in done.output and "Passkeys are bound" in done.output

    (pairing,) = runs(fakes)
    argv = pairing["argv"]
    assert argv[argv.index("run") - 2 : argv.index("run") + 1] == ["--profile", "relay", "run"]
    assert argv[argv.index("run") :] == ["run", "--rm", "--no-deps", "-T", "relay-agent", "agent", "pair"]
    assert pairing["env"]["TRANIBOR_RELAY_URL"] == RELAY, "the agent is told the relay, and nothing else is"

    settings = json.loads((started / "local.json").read_text())
    assert settings["relay"] == {"url": RELAY, "hostname": HOSTNAME}
    assert not (started / "relay-pairing.json").exists(), "the code is not shown once it was entered"

    *_, last_up = fakes.compose_verbs("up")
    assert last_up["argv"][last_up["argv"].index("--profile") + 1] == "relay", (
        "the stack is recreated with the relay"
    )
    env = last_up["env"]
    assert env["TRANIBOR_PUBLIC_URL"] == f"https://{HOSTNAME}"
    assert env["TRANIBOR_RELAY_HOST"] == HOSTNAME and env["TRANIBOR_RELAY_URL"] == RELAY

    document = json.loads(cli("status", "--json", data=started).output)
    valid(document)
    assert document["relay"] == {"enabled": True, "hostname": HOSTNAME, "pairing": None}


def test_enable_twice_changes_nothing(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_says(tmp_path, monkeypatch, *pairing_events())
    assert enable(started).exit_code == 0
    before = len(runs(fakes))
    done = enable(started)
    assert done.exit_code == 0 and "already enabled" in done.output
    assert len(runs(fakes)) == before, "no second pairing: the relay would draw a second id"


@pytest.mark.parametrize(
    "events",
    [
        [{"event": "refused", "reason": "the pairing is denied"}],
        [],
    ],
)
def test_a_pairing_that_did_not_end_in_an_id_changes_nothing(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]
) -> None:
    agent_says(tmp_path, monkeypatch, pairing_events()[0], *events, code=1)
    before = len(fakes.compose_verbs("up"))
    done = enable(started)
    assert done.exit_code == 1 and "not paired" in done.output
    assert json.loads((started / "local.json").read_text()).get("relay") is None
    assert len(fakes.compose_verbs("up")) == before, "the stack was not touched"
    assert not (started / "relay-pairing.json").exists()
    if events:
        assert "the pairing is denied" in done.output


@pytest.mark.parametrize("hostname", ["evil.example.org", "a2b3c4d5e6f7", "A2B3C4D5E6F7.relay.example.org"])
def test_a_hostname_that_is_no_installation_s_name_is_refused_not_trusted(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hostname: str
) -> None:
    """The relay's answer is data: it becomes the console's URL and a Caddy site name."""
    code, _ = pairing_events()
    agent_says(
        tmp_path, monkeypatch, code, {"event": "paired", "id": "x", "hostname": hostname, "relay": RELAY}
    )
    done = enable(started)
    assert done.exit_code == 1 and "refusing it" in done.output
    assert json.loads((started / "local.json").read_text()).get("relay") is None


# ───────────────────────────── what `status` and `up` say once paired ─────────────────────────────


def test_status_shows_the_code_while_the_owner_has_not_entered_it_and_not_after_it_expired(
    started: Path,
) -> None:
    code, _ = pairing_events()
    (started / "relay-pairing.json").write_text(
        json.dumps({k: code[k] for k in ("user_code", "verification_uri", "expires_at")})
    )
    document = json.loads(cli("status", "--json", data=started).output)
    valid(document)
    assert document["relay"]["enabled"] is False
    assert document["relay"]["pairing"]["user_code"] == "BCDF-GHJK"
    assert "BCDF-GHJK" in cli("relay", "status", data=started).output

    (started / "relay-pairing.json").write_text(
        json.dumps(
            {**{k: code[k] for k in ("user_code", "verification_uri")}, "expires_at": "2020-01-01T00:00:00Z"}
        )
    )
    assert json.loads(cli("status", "--json", data=started).output)["relay"]["pairing"] is None


def test_up_after_enable_keeps_the_relay_profile_and_the_public_url(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_says(tmp_path, monkeypatch, *pairing_events())
    assert enable(started).exit_code == 0
    assert cli("up", data=started).exit_code == 0
    *_, call = fakes.compose_verbs("up")
    assert "relay" in call["argv"] and call["env"]["TRANIBOR_PUBLIC_URL"] == f"https://{HOSTNAME}"
    assert cli("logs", "--tail", "1", data=started).exit_code == 0
    *_, logs = fakes.compose_verbs("logs")
    assert "relay" in logs["argv"], "`logs relay-agent` can read the agent's container"


def test_without_a_relay_the_loopback_url_is_the_public_one(started: Path, fakes: Fakes) -> None:
    (call,) = fakes.compose_verbs("up")
    assert "relay" not in call["argv"] and "TRANIBOR_PUBLIC_URL" not in call["env"]
    assert "TRANIBOR_RELAY_HOST" not in call["env"]


# ───────────────────────────── disable ─────────────────────────────


def test_disable_stops_the_agent_forgets_its_key_and_goes_back_to_the_loopback(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_says(tmp_path, monkeypatch, *pairing_events())
    assert enable(started).exit_code == 0
    agent_says(tmp_path, monkeypatch, {"event": "forgotten"})
    done = cli("relay", "disable", data=started)
    assert done.exit_code == 0, done.output
    assert "Remove this installation from your relay account" in done.output

    (removed,) = fakes.compose_verbs("rm")
    assert removed["argv"][-2:] == ["relay-agent", "edge-relay"] and "--force" in removed["argv"]
    forget = runs(fakes)[-1]["argv"]
    assert forget[-2:] == ["agent", "forget"]
    assert json.loads((started / "local.json").read_text()).get("relay") is None
    *_, last_up = fakes.compose_verbs("up")
    assert "relay" not in last_up["argv"] and "TRANIBOR_PUBLIC_URL" not in last_up["env"]
    valid(json.loads(cli("status", "--json", data=started).output))
    assert cli("relay", "disable", data=started).output.startswith("the relay is not enabled")


def test_a_key_that_could_not_be_forgotten_keeps_the_relay_enabled(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_says(tmp_path, monkeypatch, *pairing_events())
    assert enable(started).exit_code == 0
    agent_says(tmp_path, monkeypatch, code=1)
    done = cli("relay", "disable", data=started)
    assert done.exit_code == 1 and "could not be forgotten" in done.output
    assert json.loads((started / "local.json").read_text())["relay"]["hostname"] == HOSTNAME


# ───────────────────────────── the bundle reads what the CLI writes ─────────────────────────────


@pytest.mark.skipif(REAL_DOCKER is None, reason="no Docker CLI here")
def test_compose_config_on_the_arguments_of_a_paired_installation(
    started: Path, fakes: Fakes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real `docker compose config` on exactly the arguments and the environment `enable` gave `up`: the
    relay agent runs the release's image by digest, dials the relay named, and the console names itself
    by the relay door's hostname."""
    assert REAL_DOCKER
    agent_says(tmp_path, monkeypatch, *pairing_events())
    assert enable(started).exit_code == 0
    *_, call = fakes.compose_verbs("up")
    before_verb = call["argv"][: call["argv"].index("up")]
    probe = subprocess.run(
        [REAL_DOCKER, *before_verb, "config", "--format", "json"],
        check=False, capture_output=True, text=True, env=call["env"],
    )  # fmt: skip
    assert probe.returncode == 0, probe.stderr
    services = json.loads(probe.stdout)["services"]
    agent = services["relay-agent"]
    assert agent["image"].endswith(f":{VERSION}@sha256:{'5' * 64}"), "the relay image at the release's digest"
    assert agent["environment"]["TRANIBOR_RELAY_AGENT_URL"] == RELAY
    assert services["edge-relay"]["environment"]["TRANIBOR_RELAY_HOST"] == HOSTNAME
    assert services["api"]["environment"]["TRANIBOR_PUBLIC_URL"] == f"https://{HOSTNAME}"
    assert not agent.get("ports"), "the agent publishes nothing"
