"""The embedded gateway serves a provider through a wildcard route (S106-03, ADR 0350).

One route renders `model_name: "<prefix>/*"` with the key read from an environment variable: the key
itself never appears in a manifest. The render refuses a route that cannot work, naming it, and a
deployment that declares no route renders the gateway's config as before.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
L = "tranibor-litellm"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")

ROUTE = {"prefix": "openrouter", "model": "openrouter/*", "apiKeyEnv": "OPENROUTER_API_KEY"}


def _run(routes: list[dict[str, Any]] | None, tmp_path: pathlib.Path) -> subprocess.CompletedProcess[str]:
    cmd = ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true"]
    if routes is not None:
        values = tmp_path / "routes.yaml"
        values.write_text(yaml.safe_dump({L: {"providerRoutes": routes}}))
        cmd += ["-f", str(values)]
    return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)


def _docs(routes: list[dict[str, Any]] | None, tmp_path: pathlib.Path) -> dict[str, dict[str, Any]]:
    out = _run(routes, tmp_path)
    assert out.returncode == 0, out.stderr
    return {
        d["kind"]: d
        for d in yaml.safe_load_all(out.stdout)
        if d and d.get("metadata", {}).get("name") == "c-litellm"
    }


def _model_list(docs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return yaml.safe_load(docs["ConfigMap"]["data"]["config.yaml"])["model_list"]


def _checksum(docs: dict[str, dict[str, Any]]) -> str:
    return docs["Deployment"]["spec"]["template"]["metadata"]["annotations"]["checksum/config"]


def _refused(routes: list[dict[str, Any]], tmp_path: pathlib.Path) -> str:
    out = _run(routes, tmp_path)
    assert out.returncode != 0, "the render should have been refused"
    return out.stderr


def test_no_route_by_default_and_the_config_is_the_one_of_the_values(tmp_path: pathlib.Path) -> None:
    default = _docs(None, tmp_path)
    explicit = _docs([], tmp_path)
    assert [m["model_name"] for m in _model_list(default)] == [
        "platform/standard",
        "platform/strong",
        "platform/cheap",
        "platform/aux",
        "platform/embed",
    ]
    assert not any("*" in m["model_name"] for m in _model_list(default))
    assert default["ConfigMap"]["data"] == explicit["ConfigMap"]["data"]
    assert _checksum(default) == _checksum(explicit)


def test_a_route_renders_a_wildcard_entry_that_reads_its_key_from_a_variable(
    tmp_path: pathlib.Path,
) -> None:
    docs = _docs([ROUTE], tmp_path)
    entries = [m for m in _model_list(docs) if m["model_name"] == "openrouter/*"]
    assert entries == [
        {
            "model_name": "openrouter/*",
            "litellm_params": {"model": "openrouter/*", "api_key": "os.environ/OPENROUTER_API_KEY"},
        }
    ]
    # The existing entries come first, untouched.
    assert [m["model_name"] for m in _model_list(docs)][-1] == "openrouter/*"
    assert _model_list(docs)[:-1] == _model_list(_docs(None, tmp_path))


def test_a_route_inherits_neither_the_upstream_endpoint_nor_its_key(tmp_path: pathlib.Path) -> None:
    values = tmp_path / "v.yaml"
    values.write_text(
        yaml.safe_dump(
            {L: {"upstream": {"apiBase": "http://up:4000", "apiKeySecret": "up"}, "providerRoutes": [ROUTE]}}
        )
    )
    out = subprocess.run(
        ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true", "-f", str(values)],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    cfg = next(
        yaml.safe_load(d["data"]["config.yaml"])
        for d in yaml.safe_load_all(out.stdout)
        if d and d.get("kind") == "ConfigMap" and d["metadata"]["name"] == "c-litellm"
    )
    route = next(m for m in cfg["model_list"] if m["model_name"] == "openrouter/*")
    assert route["litellm_params"] == {
        "model": "openrouter/*",
        "api_key": "os.environ/OPENROUTER_API_KEY",
    }


def test_two_routes_and_an_endpoint(tmp_path: pathlib.Path) -> None:
    second = {
        "prefix": "openrouter-zdr",
        "model": "openrouter/*",
        "apiKeyEnv": "OPENROUTER_ZDR_KEY",
        "apiBase": "https://zdr.example.test/api/v1",
    }
    docs = _docs([ROUTE, second], tmp_path)
    by_name = {m["model_name"]: m["litellm_params"] for m in _model_list(docs)}
    assert by_name["openrouter/*"] == {
        "model": "openrouter/*",
        "api_key": "os.environ/OPENROUTER_API_KEY",
    }
    assert by_name["openrouter-zdr/*"] == {
        "model": "openrouter/*",
        "api_key": "os.environ/OPENROUTER_ZDR_KEY",
        "api_base": "https://zdr.example.test/api/v1",
    }


def test_no_key_material_in_the_manifest(tmp_path: pathlib.Path) -> None:
    out = _run([ROUTE], tmp_path)
    assert out.returncode == 0, out.stderr
    assert "os.environ/OPENROUTER_API_KEY" in out.stdout
    # Only the variable's name is rendered: no env entry is invented, the deployment supplies it.
    assert "sk-or-" not in out.stdout


def test_the_variable_comes_from_the_charts_secret_environment(tmp_path: pathlib.Path) -> None:
    values = tmp_path / "v.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                L: {
                    "providerRoutes": [ROUTE],
                    "extraSecretEnv": [
                        {"name": "OPENROUTER_API_KEY", "secretName": "gw", "key": "openrouter-key"}
                    ],
                }
            }
        )
    )
    out = subprocess.run(
        ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true", "-f", str(values)],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    dep = next(
        d
        for d in yaml.safe_load_all(out.stdout)
        if d and d.get("kind") == "Deployment" and d["metadata"]["name"] == "c-litellm"
    )
    env = {e["name"]: e for e in dep["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["OPENROUTER_API_KEY"]["valueFrom"]["secretKeyRef"] == {
        "name": "gw",
        "key": "openrouter-key",
    }


@pytest.mark.parametrize(
    ("route", "sentence"),
    [
        ({"model": "openrouter/*", "apiKeyEnv": "K"}, "has no prefix"),
        ({"prefix": "openrouter", "apiKeyEnv": "K"}, 'route "openrouter" has no model'),
        ({"prefix": "openrouter", "model": "openrouter/*"}, 'route "openrouter" has no apiKeyEnv'),
        (
            {"prefix": "OpenRouter", "model": "openrouter/*", "apiKeyEnv": "K"},
            'route "OpenRouter" has a prefix that is not lower-case letters, digits and dashes',
        ),
        (
            {"prefix": "open_router", "model": "openrouter/*", "apiKeyEnv": "K"},
            "has a prefix that is not lower-case letters, digits and dashes",
        ),
        (
            {"prefix": "platform", "model": "openrouter/*", "apiKeyEnv": "K"},
            'route "platform" would shadow the aliases the chart renders under platform/',
        ),
    ],
)
def test_a_route_that_cannot_work_stops_the_render_and_is_named(
    route: dict[str, Any], sentence: str, tmp_path: pathlib.Path
) -> None:
    assert sentence in _refused([route], tmp_path)


def test_two_routes_with_the_same_prefix_are_refused(tmp_path: pathlib.Path) -> None:
    assert 'route "openrouter" is declared twice' in _refused([ROUTE, dict(ROUTE)], tmp_path)


def test_a_route_changes_the_checksum_so_the_gateway_rolls(tmp_path: pathlib.Path) -> None:
    none = _checksum(_docs(None, tmp_path))
    one = _checksum(_docs([ROUTE], tmp_path))
    other = _checksum(_docs([{**ROUTE, "apiKeyEnv": "ANOTHER_KEY"}], tmp_path))
    assert len({none, one, other}) == 3


ZDR = {"prefix": "openrouter-zdr", "model": "openrouter/*", "apiKeyEnv": "OPENROUTER_API_KEY"}


def test_the_zero_retention_route_is_refused_without_the_guard(tmp_path: pathlib.Path) -> None:
    """The prefix alone guarantees nothing: the guard writes the demand into each request (S106-21)."""
    values = tmp_path / "v.yaml"
    values.write_text(yaml.safe_dump({L: {"providerRoutes": [ROUTE, ZDR], "guardrail": {"enabled": False}}}))
    off = subprocess.run(
        ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true", "-f", str(values)],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert off.returncode != 0 and "openrouter-zdr" in off.stderr and "needs the guard" in off.stderr
    assert _run([ROUTE, ZDR], tmp_path).returncode == 0  # the guard is on by default
    values.write_text(yaml.safe_dump({L: {"providerRoutes": [ROUTE], "guardrail": {"enabled": False}}}))
    plain = subprocess.run(
        ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true", "-f", str(values)],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert plain.returncode == 0, plain.stderr  # the plain route alone still renders without the guard
