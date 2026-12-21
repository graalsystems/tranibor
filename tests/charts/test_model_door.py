"""The model door in the platform's chart (S104-05, ADR 0344 point 5).

A developer's machine reaches the embedded gateway under hostnames of its own, on the four paths a coding
CLI infers by and on nothing else: the gateway's administration is never routed there, under either form of
the API's entrance. Off, nothing is rendered and no process is told.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
HOST = "models.example.com"
ON = "global.codeSessions.enabled=true"
GATEWAY = "global.gateway.embedded=true"
HOSTS = f'global.codeSessions.modelDoor.hostnames=["{HOST}"]'
INGRESS = 'tranibor-api.ingress.kind="ingress"'
ROUTED = ["/v1/messages", "/v1/messages/count_tokens", "/v1/chat/completions", "/v1/models"]
ADMIN = [
    "/key/generate",
    "/spend/logs",
    "/ui",
    "/team/new",
    "/model/new",
    "/",
    "/v1/messages/batches",
    "/v1/models/x",
]
ENV = ("TRANIBOR_CODE_SESSIONS", "TRANIBOR_MODEL_DOOR_URL")


def _api_ingress_default(key: str) -> Any:
    """A default of the API's ingress, as `values.yaml` writes it."""
    return yaml.safe_load((CHART / "values.yaml").read_text())["api"]["ingress"][key]


pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*json_sets: str) -> subprocess.CompletedProcess[str]:
    command = [
        "helm",
        "template",
        "tranibor",
        str(CHART),
        "--api-versions",
        "extensions.agents.x-k8s.io/v1beta1/SandboxTemplate",
    ]
    for value in json_sets:
        command += ["--set-json", value]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _documents(*json_sets: str) -> list[dict[str, Any]]:
    rendered = _render(*json_sets)
    assert rendered.returncode == 0, rendered.stderr[-800:]
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _refusal(*json_sets: str) -> str:
    rendered = _render(*json_sets)
    assert rendered.returncode != 0, "the chart rendered what it must refuse"
    return rendered.stderr


def _named(documents: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any] | None:
    return next((d for d in documents if d["kind"] == kind and d["metadata"]["name"] == name), None)


def _env_of_workloads(documents: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for doc in documents:
        if doc["kind"] != "Deployment":
            continue
        containers = doc["spec"]["template"]["spec"]["containers"]
        found[doc["metadata"]["name"]] = {
            item["name"]: item.get("value", "") for c in containers for item in c.get("env") or []
        }
    return found


def _routed_paths(documents: list[dict[str, Any]], kind: str) -> tuple[list[str], list[str]]:
    """The (exact, prefix) paths the door's route sends to the gateway."""
    if kind == "ingress":
        door = _named(documents, "Ingress", "tranibor-model-door")
        assert door is not None
        exact: list[str] = []
        prefix: list[str] = []
        for rule in door["spec"]["rules"]:
            assert rule["host"] == HOST
            for path in rule["http"]["paths"]:
                assert path["backend"]["service"] == {"name": "tranibor-litellm", "port": {"number": 4000}}
                (exact if path["pathType"] == "Exact" else prefix).append(path["path"])
        return exact, prefix
    route = _named(documents, "HTTPRoute", "tranibor-model-door")
    assert route is not None
    assert route["spec"]["hostnames"] == [HOST]
    assert route["spec"]["parentRefs"] == [{"name": _api_ingress_default("gateway"), "namespace": "gateway"}]
    exact = []
    prefix = []
    for rule in route["spec"]["rules"]:
        assert [(b["name"], b["port"]) for b in rule["backendRefs"]] == [("tranibor-litellm", 4000)]
        for match in rule["matches"]:
            (exact if match["path"]["type"] == "Exact" else prefix).append(match["path"]["value"])
    return exact, prefix


FORMS = pytest.mark.parametrize("kind", ["httproute", "ingress"])


def _form(kind: str) -> tuple[str, ...]:
    return (INGRESS,) if kind == "ingress" else ()


@FORMS
def test_only_the_inference_paths_are_routed_to_the_gateway(kind: str) -> None:
    documents = _documents(*_form(kind), ON, GATEWAY, HOSTS)
    exact, prefix = _routed_paths(documents, kind)
    assert sorted(exact) == sorted(ROUTED)
    assert prefix == [], "a prefix would route more than the four paths"


@FORMS
def test_the_gateways_administration_is_not_routed(kind: str) -> None:
    exact, prefix = _routed_paths(_documents(*_form(kind), ON, GATEWAY, HOSTS), kind)
    for path in ADMIN:
        assert path not in exact
        assert not any(path.startswith(p.rstrip("/") + "/") for p in prefix)


@FORMS
def test_the_door_leaves_the_apis_entrances_alone(kind: str) -> None:
    """The model door's hostname is in no other route of the render."""
    documents = _documents(*_form(kind), ON, GATEWAY, HOSTS)
    for doc in documents:
        if doc["kind"] in ("Ingress", "HTTPRoute") and doc["metadata"]["name"] != "tranibor-model-door":
            assert HOST not in yaml.safe_dump(doc), doc["metadata"]["name"]


def test_a_second_hostname_is_routed_the_same_way() -> None:
    documents = _documents(
        INGRESS, ON, GATEWAY, f'global.codeSessions.modelDoor.hostnames=["{HOST}","models2.example.com"]'
    )
    door = _named(documents, "Ingress", "tranibor-model-door")
    assert door is not None
    assert [r["host"] for r in door["spec"]["rules"]] == [HOST, "models2.example.com"]


def test_the_door_annotations_and_timeout_are_the_doors_own() -> None:
    annotations = 'global.codeSessions.modelDoor.annotations={"nginx.ingress.kubernetes.io/limit-rpm":"600"}'
    ingress = _named(_documents(INGRESS, ON, GATEWAY, HOSTS, annotations), "Ingress", "tranibor-model-door")
    assert ingress is not None
    assert ingress["metadata"]["annotations"] == {"nginx.ingress.kubernetes.io/limit-rpm": "600"}
    route = _named(
        _documents(ON, GATEWAY, HOSTS, 'global.codeSessions.modelDoor.requestTimeout="10m"'),
        "HTTPRoute",
        "tranibor-model-door",
    )
    assert route is not None
    assert route["spec"]["rules"][0]["timeouts"] == {"request": "10m"}


def test_the_gateways_pods_admit_the_entrance_only_while_the_door_is_on() -> None:
    on = _named(_documents(ON, GATEWAY, HOSTS), "NetworkPolicy", "tranibor-model-door-ingress")
    assert on is not None
    assert on["spec"]["podSelector"] == {
        "matchLabels": {"app.kubernetes.io/component": "gateway", "app.kubernetes.io/instance": "tranibor"}
    }
    assert on["spec"]["policyTypes"] == ["Ingress"]
    (rule,) = on["spec"]["ingress"]
    assert rule["from"] == [
        {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "gateway"}}}
    ]
    assert rule["ports"] == [{"protocol": "TCP", "port": 4000}]
    assert _named(_documents(GATEWAY), "NetworkPolicy", "tranibor-model-door-ingress") is None


def test_the_api_and_the_workers_are_told_the_switch_and_the_door() -> None:
    environments = _env_of_workloads(_documents(ON, GATEWAY, HOSTS))
    for name in ("tranibor-api", "tranibor-orchestrator"):
        workers = [e for n, e in environments.items() if n.startswith(name)]
        assert workers, name
        for env in workers:
            assert env["TRANIBOR_CODE_SESSIONS"] == "true", name
            assert env["TRANIBOR_MODEL_DOOR_URL"] == f"https://{HOST}", name


def test_the_url_is_written_or_derived() -> None:
    written = _env_of_workloads(
        _documents(ON, GATEWAY, HOSTS, 'global.codeSessions.modelDoor.url="https://edge.example.com"')
    )
    assert written["tranibor-api"]["TRANIBOR_MODEL_DOOR_URL"] == "https://edge.example.com"


def test_with_no_hostname_the_switch_is_set_and_the_door_is_not() -> None:
    documents = _documents(ON)
    assert _named(documents, "HTTPRoute", "tranibor-model-door") is None
    assert _named(documents, "NetworkPolicy", "tranibor-model-door-ingress") is None
    api = _env_of_workloads(documents)["tranibor-api"]
    assert api["TRANIBOR_CODE_SESSIONS"] == "true"
    assert "TRANIBOR_MODEL_DOOR_URL" not in api


@FORMS
def test_off_renders_nothing_and_sets_no_env(kind: str) -> None:
    """Off wins over a hostname that is set."""
    for sets in ((), (HOSTS, GATEWAY, 'global.codeSessions.modelDoor.url="https://x.example.com"')):
        documents = _documents(*_form(kind), *sets)
        assert not [d["metadata"]["name"] for d in documents if "model-door" in d["metadata"]["name"]]
        for name, env in _env_of_workloads(documents).items():
            assert not [v for v in ENV if v in env], name


@pytest.mark.parametrize(
    ("owner", "sets"),
    [
        ("global.apiUrl", (f'global.apiUrl="https://{HOST}"',)),
        ("global.publicUrl", (f'global.publicUrl="https://{HOST}"',)),
        ("tranibor-api.ingress.hostnames", (f'tranibor-api.ingress.hostnames=["{HOST}"]',)),
        ("tranibor-web.ingress.hostnames", (f'tranibor-web.ingress.hostnames=["{HOST}"]',)),
        ("tranibor-api.runDoor.hostnames", (f'tranibor-api.runDoor.hostnames=["{HOST}"]',)),
        (
            "global.outposts.door.hostnames",
            ("global.outposts.enabled=true", f'global.outposts.door.hostnames=["{HOST}"]'),
        ),
        ("global.customHosts.hosts", (f'global.customHosts.hosts=["{HOST}"]',)),
    ],
)
def test_a_hostname_another_entrance_has_fails_the_render(owner: str, sets: tuple[str, ...]) -> None:
    message = _refusal(ON, GATEWAY, HOSTS, *sets)
    assert HOST in message
    assert owner in message


def test_a_hostname_that_is_not_a_bare_name_fails_the_render() -> None:
    assert "bare lower-case DNS name" in _refusal(
        ON, GATEWAY, 'global.codeSessions.modelDoor.hostnames=["https://m.example.com"]'
    )
    assert "not an origin" in _refusal(
        ON, GATEWAY, HOSTS, 'global.codeSessions.modelDoor.url="https://m.example.com/v1"'
    )


def test_the_door_needs_the_embedded_gateway() -> None:
    assert "global.gateway.embedded" in _refusal(ON, HOSTS)


def test_the_door_is_not_a_value_the_extra_env_may_overwrite() -> None:
    extra = 'global.extraEnv=[{"name":"TRANIBOR_CODE_SESSIONS","value":"false"}]'
    assert "TRANIBOR_CODE_SESSIONS" in _refusal(ON, GATEWAY, HOSTS, extra)
