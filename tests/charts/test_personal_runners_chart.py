"""A person's own runner on a hosted deployment, in the platform's chart (S89-86, ADR 0262 §2, §4 and §12,
ADR 0248 §10).

A hosted deployment turns personal runners on with `global.outposts.personalRunners` and a run door hostname,
and only then: the API answers `/me/runners` and the device flow (`TRANIBOR_PERSONAL_RUNNERS`), the workers
may offer a run at that run door and nowhere else (`TRANIBOR_RUN_DOOR_HOSTS`), the run door is routed, and
the outposts' door served alone holds the run-token key it mints each claimed run's token with. Off, which
the staging and prod presets keep, none of that is rendered.

Each test renders the chart with `helm template`; where the chart hands a process its settings, the API's own
`Settings` and `run_door_refusal` read them back. Proving the run door on a real ingress stays S65-02's job.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
RUNS = "runs.example.com"
ON = (
    "global.outposts.enabled=true",
    'global.outposts.door.hostnames=["outposts.example.com"]',
    'global.outposts.door.signingKey.existingSecret="door-key"',
)
RUNNERS = (
    "global.outposts.personalRunners.enabled=true",
    f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]',
    f'global.internalApiUrl="https://{RUNS}"',
)
DEDICATED = "global.outposts.door.dedicated=true"
DOOR = "tranibor-outposts-door"
DOOR_KEY = f"Deployment/{DOOR}"
RUN_TOKEN_KEY = "TRANIBOR_RUN_TOKEN_PRIVATE_KEY"
#: What the chart sets only for personal runners.
OF_RUNNERS = ("TRANIBOR_PERSONAL_RUNNERS",)

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*json_sets: str, values: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for file in values:
        command += ["-f", str(CHART / "values" / file)]
    for value in json_sets:
        command += ["--set-json", value]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _documents(*json_sets: str, values: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    rendered = _render(*json_sets, values=values)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _refusal(*json_sets: str) -> str:
    rendered = _render(*json_sets)
    assert rendered.returncode != 0, "the chart rendered what it must refuse"
    return rendered.stderr


def _workloads(documents: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for doc in documents:
        spec = doc.get("spec") or {}
        template = spec.get("jobTemplate", {}).get("spec", {}).get("template") or spec.get("template")
        if isinstance(template, dict) and "containers" in (template.get("spec") or {}):
            found[f"{doc['kind']}/{doc['metadata']['name']}"] = template["spec"]
    return found


def _env(documents: list[dict[str, Any]], workload: str) -> dict[str, dict[str, Any]]:
    return {item["name"]: item for item in _workloads(documents)[workload]["containers"][0].get("env") or []}


def _workers(documents: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    found = {
        name: _env(documents, name)
        for name in _workloads(documents)
        if name.startswith("Deployment/tranibor-orchestrator")
    }
    assert found, "no worker deployment rendered: the test checks nothing"
    return found


def _stable(output: str) -> str:
    # The codec's master key is drawn at random on every render (ADR 0220): the only line that differs.
    return re.sub(r'keys: "v1:[^"]*"', 'keys: "<drawn>"', output)


# ───────────────────────── off: nothing, in the presets too ─────────────────────────


@pytest.mark.parametrize("preset", ["prod.yaml", "staging.yaml"])
def test_the_prod_and_staging_presets_leave_personal_runners_off(preset: str) -> None:
    """With the outposts on and a hostname written, a preset still renders no personal runner: the API is not
    told to serve `/me/runners`, no worker learns a run door, nothing is routed for one, and the door served
    alone holds no run-token key."""
    documents = _documents(*ON, DEDICATED, values=(preset,))
    for name in _workloads(documents):
        assert not set(OF_RUNNERS) & set(_env(documents, name)), name
    assert RUN_TOKEN_KEY not in _env(documents, f"Deployment/{DOOR}")
    for name, env in _workers(documents).items():
        assert "TRANIBOR_RUN_DOOR_HOSTS" not in env, name
    assert not [d for d in documents if d["metadata"]["name"] == "tranibor-run-door"]


def test_off_the_api_reads_personal_runners_as_off_in_every_posture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The setting's default is off outside a personal installation, and the chart does not set it: the API's
    own `Settings` read what the staging preset renders and say so, and a door that came with a hostname but
    no switch changes nothing."""
    from tranibor_api.config import Settings, reset_settings_cache

    documents = _documents(
        *ON,
        f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]',
        values=("staging.yaml",),
    )
    for name, entry in _env(documents, "Deployment/tranibor-api").items():
        if name.startswith("TRANIBOR_") and "value" in entry and not name.startswith("TRANIBOR_DATABASE"):
            if name in {"TRANIBOR_ENV", "TRANIBOR_PORT"}:
                continue
            monkeypatch.setenv(name, entry["value"])
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    reset_settings_cache()
    try:
        settings = Settings()
        assert settings.personal_runners is None
        assert settings.personal_runners_on is False
        assert RUNS not in settings.run_door_hosts
    finally:
        monkeypatch.undo()
        reset_settings_cache()


def test_off_a_switch_alone_or_a_hostname_alone_changes_not_a_byte() -> None:
    plain = _stable(_render(*ON, DEDICATED).stdout)
    assert plain
    named = f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]'
    assert _stable(_render(*ON, DEDICATED, named).stdout) == plain
    assert (
        _stable(_render(*ON, DEDICATED, "global.outposts.personalRunners.enabled=false", named).stdout)
        == plain
    )


# ───────────────────────── on: only with a run door ─────────────────────────


def test_runs_are_enabled_only_with_a_run_door_hostname() -> None:
    switch = "global.outposts.personalRunners.enabled=true"
    refusal = _refusal(*ON, switch, f'global.internalApiUrl="https://{RUNS}"')
    assert "global.outposts.personalRunners.runDoorHostnames" in refusal
    # The dedicated message (the callback check also names the value, so the phrase tells them apart).
    assert "no_run_door" in refusal
    refusal = _refusal(*ON, switch, "global.outposts.personalRunners.runDoorHostnames=[]")
    assert "no_run_door" in refusal
    # The outposts' door is the runner's only way in, so the switch needs it too.
    refusal = _refusal(switch, f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]')
    assert "global.outposts.enabled" in refusal


@pytest.mark.parametrize(
    "hostname",
    ["https://runs.example.com", "runs.example.com:8443", "Runs.Example.com", "*.example.com", "runs"],
)
def test_a_run_door_hostname_that_is_no_bare_name_fails_the_render(hostname: str) -> None:
    refusal = _refusal(
        *ON,
        "global.outposts.personalRunners.enabled=true",
        f"global.outposts.personalRunners.runDoorHostnames={json.dumps([hostname])}",
        f'global.internalApiUrl="https://{RUNS}"',
    )
    # The regex's own message: the callback check, which also names the value, cannot stand for it.
    assert "is not a bare lower-case DNS name" in refusal


@pytest.mark.parametrize("hostname", ["runs", "Runs.Example.com"])
def test_a_bad_hostname_is_refused_even_when_it_is_the_callback(hostname: str) -> None:
    """Only the hostname check can reject it: the callback is that very name, over TLS."""
    refusal = _refusal(
        *ON,
        "global.outposts.personalRunners.enabled=true",
        f"global.outposts.personalRunners.runDoorHostnames={json.dumps([hostname])}",
        f'global.internalApiUrl="https://{hostname}"',
    )
    assert "is not a bare lower-case DNS name" in refusal


@pytest.mark.parametrize(
    "callback", ["", "http://tranibor-api:8000", f"http://{RUNS}", "https://other.example.com"]
)
def test_the_address_the_workers_offer_must_be_the_run_door_over_tls(callback: str) -> None:
    """The cluster's own address, a run door over plain HTTP or another name is never written in an offer."""
    refusal = _refusal(
        *ON,
        "global.outposts.personalRunners.enabled=true",
        f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]',
        f"global.internalApiUrl={json.dumps(callback)}",
    )
    assert "global.internalApiUrl" in refusal


@pytest.mark.parametrize(
    "entrance",
    [
        'tranibor-api.ingress.hostnames=["runs.example.com"]',
        'global.outposts.door.hostnames=["runs.example.com"]',
        'tranibor-web.ingress.hostnames=["runs.example.com"]',
        'global.publicUrl="https://runs.example.com"',
        'global.apiUrl="https://runs.example.com"',
    ],
)
def test_a_run_door_that_is_another_entrance_fails_the_render(entrance: str) -> None:
    """A run door is a name of its own: not the API's, the console's or the outposts' door."""
    refusal = _refusal(*ON, *RUNNERS, entrance)
    assert RUNS in refusal


def test_a_run_door_that_is_the_console_s_fails_the_render_with_its_ingress_on() -> None:
    refusal = _refusal(
        *ON,
        *RUNNERS,
        'tranibor-web.ingress.hostnames=["runs.example.com"]',
        "tranibor-web.ingress.enabled=true",
    )
    assert RUNS in refusal


def _checksums(output: str) -> dict[str, str]:
    return {
        f"{doc['kind']}/{doc['metadata']['name']}": template["metadata"]["annotations"]["checksum/config"]
        for doc in yaml.safe_load_all(output)
        if doc
        for template in [(doc.get("spec") or {}).get("template") or {}]
        if "checksum/config" in (template.get("metadata", {}).get("annotations") or {})
    }


def test_off_the_checksums_of_the_api_and_the_door_leave_personal_runners_out() -> None:
    plain = _checksums(_render(*ON, DEDICATED).stdout)
    assert {"Deployment/tranibor-api", DOOR_KEY} <= set(plain), plain
    named = f'global.outposts.personalRunners.runDoorHostnames=["{RUNS}"]'
    assert _checksums(_render(*ON, DEDICATED, named).stdout) == plain
    assert (
        _checksums(_render(*ON, DEDICATED, "global.outposts.personalRunners.enabled=false", named).stdout)
        == plain
    )
    # Enabled (a switch alone is refused), the block is part of what the checksums cover.
    on = _checksums(_render(*ON, DEDICATED, *RUNNERS).stdout)
    assert on["Deployment/tranibor-api"] != plain["Deployment/tranibor-api"]
    assert on[DOOR_KEY] != plain[DOOR_KEY]


def test_the_run_door_is_routed_to_the_run_api_and_to_nothing_else() -> None:
    documents = _documents(*ON, *RUNNERS)
    (route,) = [d for d in documents if d["metadata"]["name"] == "tranibor-run-door"]
    assert route["spec"]["hostnames"] == [RUNS]
    assert [m["path"]["value"] for rule in route["spec"]["rules"] for m in rule["matches"]] == [
        "/api/v1/internal"
    ]
    ingress = _documents(*ON, *RUNNERS, 'tranibor-api.ingress.kind="ingress"')
    (door,) = [d for d in ingress if d["metadata"]["name"] == "tranibor-run-door"]
    assert [(rule["host"], [p["path"] for p in rule["http"]["paths"]]) for rule in door["spec"]["rules"]] == [
        (RUNS, ["/api/v1/internal"])
    ]


def test_the_personal_run_door_adds_to_the_api_s_own_run_doors() -> None:
    documents = _documents(
        *ON, *RUNNERS, 'tranibor-api.runDoor.hostnames=["aca.example.com", "runs.example.com"]'
    )
    api = _env(documents, "Deployment/tranibor-api")
    assert json.loads(api["TRANIBOR_RUN_DOOR_HOSTS"]["value"]) == ["aca.example.com", RUNS]
    for name, env in _workers(documents).items():
        assert json.loads(env["TRANIBOR_RUN_DOOR_HOSTS"]["value"]) == [RUNS], name


# ───────────────────────── on: who is told what ─────────────────────────


def test_on_the_api_and_the_workers_read_what_the_chart_wrote(monkeypatch: pytest.MonkeyPatch) -> None:
    """The API serves `/me/runners`; the workers' `offer_run` accepts the address the chart gives every run
    (the run door over TLS) and still refuses the cluster's own address."""
    from tranibor_api.config import Settings, reset_settings_cache
    from tranibor_api.services.outpost_runs import run_door_refusal

    documents = _documents(*ON, *RUNNERS)
    api = _env(documents, "Deployment/tranibor-api")
    assert api["TRANIBOR_PERSONAL_RUNNERS"]["value"] == "true"
    worker_env = next(iter(_workers(documents).values()))
    callback = worker_env["TRANIBOR_INTERNAL_API_URL"]["value"]
    assert callback == f"https://{RUNS}"
    assert worker_env["TRANIBOR_PERSONAL_RUNNERS"]["value"] == "true"

    for name, entry in worker_env.items():
        if name in {"TRANIBOR_RUN_DOOR_HOSTS", "TRANIBOR_PERSONAL_RUNNERS"}:
            monkeypatch.setenv(name, entry["value"])
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    reset_settings_cache()
    try:
        settings = Settings()
        assert settings.personal_runners_on is True
        assert settings.run_door_hosts == [RUNS]
        offered = f"{callback}/api/v1/internal"
        assert run_door_refusal(offered, doors=settings.run_door_hosts, environment="prod") is None
        refused = run_door_refusal(
            "http://tranibor-api:8000/api/v1/internal", doors=settings.run_door_hosts, environment="prod"
        )
        assert refused is not None and "no run door" in refused
    finally:
        monkeypatch.undo()
        reset_settings_cache()


def test_only_the_door_served_alone_gets_the_run_token_key_and_only_then() -> None:
    """The door mints a claimed run's token with the key the API verifies it with (ADR 0262 §4): its own
    Deployment holds it, by reference, only where personal runners are on, and holds no other secret more."""
    plain = _env(_documents(*ON, DEDICATED), f"Deployment/{DOOR}")
    assert RUN_TOKEN_KEY not in plain and "TRANIBOR_PERSONAL_RUNNERS" not in plain
    on = _env(_documents(*ON, *RUNNERS, DEDICATED), f"Deployment/{DOOR}")
    assert on["TRANIBOR_PERSONAL_RUNNERS"]["value"] == "true"
    api = _env(_documents(*ON, *RUNNERS, DEDICATED), "Deployment/tranibor-api")
    assert on[RUN_TOKEN_KEY] == api[RUN_TOKEN_KEY], "the key the API verifies with"
    assert "value" not in on[RUN_TOKEN_KEY]
    assert on[RUN_TOKEN_KEY]["valueFrom"]["secretKeyRef"]["key"] == "run-token-private-key"
    secrets = {name for name, entry in on.items() if "secretKeyRef" in entry.get("valueFrom", {})}
    assert secrets == {
        "TRANIBOR_DATABASE_URL",
        "TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY",
        "TRANIBOR_SECRETS_KEKS",
        RUN_TOKEN_KEY,
    }


@pytest.mark.parametrize("name", ["TRANIBOR_PERSONAL_RUNNERS", "TRANIBOR_RUN_DOOR_HOSTS"])
def test_extra_env_cannot_shadow_what_the_chart_sets_for_personal_runners(name: str) -> None:
    former = f'global.extraEnv=[{{"name":"{name}","value":"x"}}]'
    assert name in _refusal(*ON, *RUNNERS, former)
    if name == "TRANIBOR_PERSONAL_RUNNERS":
        # Off, the former way still renders (the API has always owned the run doors' name).
        assert _render(*ON, former).returncode == 0


def test_the_door_served_alone_takes_no_extra_variable_named_for_personal_runners() -> None:
    shadow = 'global.outposts.door.extraEnv=[{"name":"TRANIBOR_PERSONAL_RUNNERS","value":"off"}]'
    assert "TRANIBOR_PERSONAL_RUNNERS" in _refusal(*ON, *RUNNERS, DEDICATED, shadow)
