# SPDX-License-Identifier: Apache-2.0
"""The content host in the chart (S95-14, ADR 0301 point 3): `global.contentOrigin`.

One value gives the host a page written by a model is served from: its route to the API, its TLS, and what
the API and the console are told. The render refuses a host anything else of the platform is reached by,
and a chart that declares none is the chart of before.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHART = ROOT / "charts" / "tranibor"
HOST = "content.example.com"
ORIGIN = f"https://{HOST}"
SET = f"global.contentOrigin={ORIGIN}"
NAME = "tranibor-content"
INGRESS = ("tranibor-api.ingress.kind=ingress", "tranibor-web.ingress.kind=ingress")

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _run(*overrides: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for override in overrides:
        command += ["--set", override]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _documents(*overrides: str) -> list[dict[str, Any]]:
    rendered = _run(*overrides)
    assert rendered.returncode == 0, rendered.stderr
    return [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]


def _named(documents: list[dict[str, Any]], kind: str, name: str) -> list[dict[str, Any]]:
    return [d for d in documents if d["kind"] == kind and d["metadata"]["name"] == name]


def _one(documents: list[dict[str, Any]], kind: str, name: str = NAME) -> dict[str, Any]:
    found = _named(documents, kind, name)
    assert len(found) == 1, (kind, name, [(d["kind"], d["metadata"]["name"]) for d in documents])
    return found[0]


def _env(documents: list[dict[str, Any]], deployment: str) -> dict[str, Any]:
    pod = _one(documents, "Deployment", deployment)["spec"]["template"]["spec"]
    return {entry["name"]: entry.get("value") for entry in pod["containers"][0]["env"]}


def _checksum(documents: list[dict[str, Any]]) -> str:
    template = _one(documents, "Deployment", "tranibor-api")["spec"]["template"]
    return str(template["metadata"]["annotations"]["checksum/config"])


# ───────────────────────── nothing declared ─────────────────────────


@pytest.mark.parametrize("kind", [(), INGRESS], ids=["httproute", "ingress"])
def test_nothing_is_rendered_by_default(kind: tuple[str, ...]) -> None:
    rendered = _run(*kind)
    assert rendered.returncode == 0, rendered.stderr
    assert "tranibor-content" not in rendered.stdout
    assert "TRANIBOR_CONTENT_ORIGIN" not in rendered.stdout


def test_the_new_keys_restart_no_api_that_does_not_use_them() -> None:
    """The API's checksum covers every value: left at their defaults, the two keys are no part of it."""
    without_them = _documents("global.contentOrigin=null", "api.contentRoute=null")
    assert _checksum(_documents()) == _checksum(without_them)
    assert _checksum(_documents("tranibor-api.contentRoute.tlsSecretName=other")) == _checksum(without_them)
    declared = _documents(SET)
    assert _checksum(declared) != _checksum(without_them)
    assert _checksum(declared) != _checksum(_documents(SET, "tranibor-api.contentRoute.tlsSecretName=other"))


# ───────────────────────── the route ─────────────────────────


def test_an_ingress_sends_three_paths_of_the_host_to_the_api() -> None:
    documents = _documents(SET, *INGRESS, "tranibor-api.ingress.className=nginx")
    ingress = _one(documents, "Ingress")
    assert ingress["spec"]["ingressClassName"] == "nginx"
    assert ingress["spec"]["tls"] == [{"hosts": [HOST], "secretName": "tranibor-content-tls"}]
    [rule] = ingress["spec"]["rules"]
    assert rule["host"] == HOST
    assert [(p["path"], p["pathType"], p["backend"]["service"]) for p in rule["http"]["paths"]] == [
        (path, "Prefix", {"name": "tranibor-api", "port": {"number": 8000}}) for path in ("/s", "/p", "/libs")
    ]
    assert not _named(documents, "HTTPRoute", NAME)
    # The host is in no other rule: the console's and the API's own routes are what they were.
    others = [d for d in documents if d["kind"] == "Ingress" and d["metadata"]["name"] != NAME]
    assert others and HOST not in [r["host"] for d in others for r in d["spec"]["rules"]]


def test_the_ingress_takes_its_own_annotations_and_secret_not_the_apis() -> None:
    documents = _documents(
        SET,
        *INGRESS,
        r"tranibor-api.ingress.annotations.nginx\.org/mergeable-ingress-type=minion",
        r"tranibor-api.contentRoute.annotations.cert-manager\.io/cluster-issuer=letsencrypt",
        "tranibor-api.contentRoute.tlsSecretName=my-content-tls",
    )
    ingress = _one(documents, "Ingress")
    assert ingress["metadata"]["annotations"] == {"cert-manager.io/cluster-issuer": "letsencrypt"}
    assert ingress["spec"]["tls"] == [{"hosts": [HOST], "secretName": "my-content-tls"}]


def test_without_a_secret_the_tls_is_the_controllers() -> None:
    ingress = _one(_documents(SET, *INGRESS, "tranibor-api.contentRoute.tlsSecretName="), "Ingress")
    assert "tls" not in ingress["spec"]


def test_an_http_route_sends_the_same_three_paths() -> None:
    documents = _documents(
        SET, "tranibor-api.ingress.gateway=edge", "tranibor-api.ingress.gatewayNamespace=gw"
    )
    route = _one(documents, "HTTPRoute")
    assert route["spec"]["parentRefs"] == [{"name": "edge", "namespace": "gw"}]
    assert route["spec"]["hostnames"] == [HOST]
    assert route["spec"]["rules"] == [
        {
            "matches": [{"path": {"type": "PathPrefix", "value": path}} for path in ("/s", "/p", "/libs")],
            "backendRefs": [{"name": "tranibor-api", "port": 8000}],
        }
    ]
    assert not _named(documents, "Ingress", NAME)


def test_the_routed_paths_are_those_the_content_host_answers() -> None:
    """Two lists of one thing: a family added on one side only is a page that never loads."""
    from tranibor_api.content.host import _FRAME, _LIBRARY

    ingress = _one(_documents(SET, *INGRESS), "Ingress")
    paths = [p["path"] for p in ingress["spec"]["rules"][0]["http"]["paths"]]
    assert [p for p in paths if _FRAME.fullmatch(f"{p}/x") or _LIBRARY.fullmatch(f"{p}/x")] == paths
    assert _FRAME.pattern.startswith("/(s|p)/") and _LIBRARY.pattern.startswith("/libs/")


def test_an_api_routed_outside_the_chart_is_still_told() -> None:
    documents = _documents(SET, "tranibor-api.ingress.enabled=false")
    assert not _named(documents, "HTTPRoute", NAME)
    assert _env(documents, "tranibor-api")["TRANIBOR_CONTENT_ORIGIN"] == ORIGIN


# ───────────────────────── what the API and the console are told ─────────────────────────


def test_the_api_and_the_console_are_told_the_same_origin() -> None:
    documents = _documents(f"{SET}:8443")
    for deployment in ("tranibor-api", "tranibor-web"):
        assert _env(documents, deployment)["TRANIBOR_CONTENT_ORIGIN"] == f"{ORIGIN}:8443", deployment
    assert _one(documents, "HTTPRoute")["spec"]["hostnames"] == [HOST], "a hostname has no port"
    told = [
        d["metadata"]["name"]
        for d in documents
        if d["kind"] in {"Deployment", "Job", "CronJob"} and "TRANIBOR_CONTENT_ORIGIN" in yaml.safe_dump(d)
    ]
    assert sorted(told) == ["tranibor-api", "tranibor-web"]


def test_what_the_chart_hands_over_is_what_the_api_accepts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The API's own check, on the environment the chart gives it: the render and the start-up agree."""
    from tranibor_api.config import Settings

    env = _env(_documents(SET), "tranibor-api")
    for name, value in env.items():
        if name in {
            "TRANIBOR_PUBLIC_URL",
            "TRANIBOR_API_URL",
            "TRANIBOR_CORS_ORIGINS",
            "TRANIBOR_PUBLIC_HOSTS",
            "TRANIBOR_RUN_DOOR_HOSTS",
            "TRANIBOR_INTERNAL_API_URL",
            "TRANIBOR_CONTENT_ORIGIN",
        }:
            monkeypatch.setenv(name, str(value))
    declared = Settings().content_origin_declared
    assert declared is not None and declared.host == HOST
    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", str(env["TRANIBOR_API_URL"]))
    with pytest.raises(ValueError, match="shares its host with TRANIBOR_API_URL"):
        Settings()


def test_the_variable_is_not_set_behind_the_charts_back() -> None:
    rendered = _run("global.extraEnv[0].name=TRANIBOR_CONTENT_ORIGIN", f"global.extraEnv[0].value={ORIGIN}")
    assert rendered.returncode != 0
    assert "use global.contentOrigin" in rendered.stderr, rendered.stderr


# ───────────────────────── refused at render time ─────────────────────────


@pytest.mark.parametrize(
    ("overrides", "named"),
    [
        (["global.contentOrigin=https://app.tranibor.local"], "tranibor-web.ingress.hostnames"),
        (["global.contentOrigin=https://api.tranibor.local"], "tranibor-api.ingress.hostnames"),
        (["global.contentOrigin=https://api.tranibor.local:8443"], "tranibor-api.ingress.hostnames"),
        ([SET, f"global.publicUrl=https://{HOST}"], "global.publicUrl"),
        ([SET, "global.publicUrl=https://Content.Example.com/"], "global.publicUrl"),
        ([SET, f"global.apiUrl=https://{HOST}"], "global.apiUrl"),
        ([SET, "global.domain=x.example.com", "tranibor-web.ingress.hostnames={*.example.com}"], "*.example"),
        ([SET, f"tranibor-web.ingress.hostnames={{app.example.com,{HOST}}}"], "tranibor-web.ingress"),
        ([SET, f"tranibor-api.publicHostnames={{{HOST}}}"], "tranibor-api.publicHostnames"),
        ([SET, f"tranibor-api.corsOrigins={{{ORIGIN}}}"], "tranibor-api.corsOrigins"),
        ([SET, f"tranibor-api.runDoor.hostnames={{{HOST}}}"], "tranibor-api.runDoor.hostnames"),
        ([SET, f"global.internalApiUrl=https://{HOST}"], "global.internalApiUrl"),
        (
            [
                SET,
                f"global.customHosts.hosts={{{HOST}}}",
                "global.customHosts.certificate.issuerRef.name=an-issuer",
            ],
            "global.customHosts.hosts",
        ),
        ([SET, f"global.outposts.door.hostnames={{{HOST}}}"], "global.outposts.door.hostnames"),
        ([SET, f"global.outposts.door.url={ORIGIN}"], "global.outposts.door.url"),
        ([SET, f"global.publicUrl=https://{HOST}."], "global.publicUrl"),
        ([SET, f"tranibor-web.ingress.hostnames={{{HOST}.}}"], "tranibor-web.ingress.hostnames"),
        ([SET, f"global.apiUrl={HOST}:8443"], "global.apiUrl"),
        ([SET, f"global.oidc.issuer=https://{HOST}/realms/acme"], "global.oidc.issuer"),
        (
            [
                SET,
                f"tranibor-api.oidcEndpoints.authorization=https://{HOST}/authorize",
                "tranibor-api.oidcEndpoints.token=https://idp.example.com/token",
                "tranibor-api.oidcEndpoints.userinfo=https://idp.example.com/userinfo",
            ],
            "tranibor-api.oidcEndpoints.authorization",
        ),
        ([SET, f"global.mcp.oauth.issuer=https://{HOST}/realms/acme"], "global.mcp.oauth.issuer"),
    ],
)
def test_a_host_the_platform_is_reached_by_is_refused_by_name(overrides: list[str], named: str) -> None:
    rendered = _run(*overrides)
    assert rendered.returncode != 0
    assert "global.contentOrigin: the host" in rendered.stderr, rendered.stderr
    assert named in rendered.stderr, rendered.stderr


@pytest.mark.parametrize(
    ("override", "named"),
    [
        ("global.publicUrl=https://\u00e9quipe.example.com", "global.publicUrl"),
        ("tranibor-web.ingress.hostnames={\u00e9quipe.example.com}", "tranibor-web.ingress.hostnames"),
        ("global.oidc.issuer=https://identit\u00e9.example.com/realms/x", "global.oidc.issuer"),
        ("global.apiUrl=https://api%2Eexample.com", "global.apiUrl"),
    ],
)
def test_a_name_in_other_letters_is_refused_not_let_through(override: str, named: str) -> None:
    """Helm has no IDNA: it cannot tell such a name from its `xn--` form, so it asks for that form."""
    rendered = _run("global.contentOrigin=https://xn--quipe-9ra.example.com", override)
    assert rendered.returncode != 0
    assert named in rendered.stderr and "in its xn-- form" in rendered.stderr, rendered.stderr
    assert _run(override).returncode == 0, "and only when a content origin is declared"


def test_other_letters_in_a_path_are_not_a_name() -> None:
    assert _run(SET, "global.oidc.issuer=https://idp.example.com/realms/soci%C3%A9t%C3%A9").returncode == 0


@pytest.mark.parametrize("console", ["http://[::1]:3000", "https://my_app.example.com"])
def test_a_console_no_policy_can_name_is_refused(console: str) -> None:
    """The API would refuse to start on it: said before anything is applied."""
    rendered = _run(SET, f"global.publicUrl={console}")
    assert rendered.returncode != 0
    assert "cannot be named in the policy" in rendered.stderr, rendered.stderr
    assert _run(f"global.publicUrl={console}").returncode == 0


def test_the_embedded_identity_providers_host_is_refused() -> None:
    """It holds a session too: the sign-in's."""
    rendered = _run(
        "global.contentOrigin=https://auth.example.com",
        "global.oidc.embedded=true",
        "tranibor-keycloak.ingress.hostname=auth.example.com",
        "global.domain=example.com",
        "global.publicUrl=https://app.example.com",
        "global.bootstrap.org=acme",
        "global.bootstrap.admins=a@example.com",
        "tranibor-keycloak.database.host=postgres.example.com",
    )
    assert rendered.returncode != 0
    assert "the embedded identity provider's host" in rendered.stderr, rendered.stderr


@pytest.mark.parametrize(
    "value",
    [
        HOST,
        f"http://{HOST}",
        f"{ORIGIN}/",
        f"{ORIGIN}/pages",
        "https://*.example.com",
        "https://Content.example.com",
        "https://content",
        "https://10.0.0.1",
        f"{ORIGIN}; script-src *",
    ],
)
def test_what_is_not_an_origin_is_refused(value: str) -> None:
    rendered = _run(f"global.contentOrigin={value}")
    assert rendered.returncode != 0
    assert "is not an origin a page can be served from" in rendered.stderr, rendered.stderr


def test_a_sibling_of_the_console_is_accepted() -> None:
    """Another registrable domain is better; a sibling sub-domain holds because no cookie has a `Domain`."""
    assert _one(_documents("global.contentOrigin=https://content.tranibor.local"), "HTTPRoute")
