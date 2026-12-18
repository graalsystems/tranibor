# SPDX-License-Identifier: Apache-2.0
"""`tranibor admin templates` (#1075): a platform template's manifest read into a file and written back.

The API is mocked with respx; `apps/api/tests` prove the routes themselves (validation, the platform
administrator's right).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import respx
import yaml
from httpx import Response
from typer.testing import CliRunner

API = "http://api.test"
ROUTE = f"{API}/api/v1/templates/service"
MANIFEST: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Template",
    "metadata": {"name": "service", "version": 2, "display": "Service"},
    "spec": {"workflow": "default"},
}


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chg_test")
    monkeypatch.setenv("COLUMNS", "200")


def _run(*words: str) -> Any:
    from tranibor_cli.main import app

    return CliRunner().invoke(app, ["admin", "templates", *words])


def _detail(**changes: Any) -> dict[str, Any]:
    return {
        "name": "service",
        "version": 2,
        "display": "Service",
        "is_published": True,
        "repo_url": "https://git.example.org/templates/service",
        "manifest": MANIFEST,
    } | changes


@respx.mock
def test_get_writes_the_manifest_to_a_file(tmp_path: Path) -> None:
    respx.get(ROUTE).mock(return_value=Response(200, json=_detail()))
    target = tmp_path / "service.yaml"
    result = _run("get", "service", "-o", str(target))
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(target.read_text(encoding="utf-8")) == MANIFEST
    assert "v2 (published)" in result.output


@respx.mock
def test_get_prints_the_manifest_without_a_file() -> None:
    respx.get(ROUTE).mock(return_value=Response(200, json=_detail()))
    result = _run("get", "service")
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(result.output) == MANIFEST


@respx.mock
def test_put_sends_the_manifest_under_its_own_name_and_keeps_the_version_published(tmp_path: Path) -> None:
    respx.get(ROUTE).mock(return_value=Response(200, json=_detail()))
    written = respx.put(ROUTE).mock(
        return_value=Response(200, json={k: v for k, v in _detail().items() if k != "manifest"})
    )
    source = tmp_path / "service.yaml"
    source.write_text(yaml.safe_dump(MANIFEST), encoding="utf-8")
    result = _run("put", "-f", str(source))
    assert result.exit_code == 0, result.output
    body = json.loads(written.calls.last.request.content)
    assert body == {
        "manifest": MANIFEST,
        "repo_url": "https://git.example.org/templates/service",
        "is_published": True,
    }, "an edited manifest of a published version does not go back to a draft"
    assert "service v2 saved (published)" in result.output


@respx.mock
def test_put_of_a_new_template_is_a_draft_unless_published(tmp_path: Path) -> None:
    respx.get(ROUTE).mock(return_value=Response(404, json={"title": "Template not found", "status": 404}))
    written = respx.put(ROUTE).mock(
        return_value=Response(
            200, json={"name": "service", "version": 2, "display": "S", "is_published": True}
        )
    )
    source = tmp_path / "service.yaml"
    source.write_text(yaml.safe_dump(MANIFEST), encoding="utf-8")
    assert _run("put", "-f", str(source)).exit_code == 0
    assert json.loads(written.calls.last.request.content)["is_published"] is False
    assert _run("put", "-f", str(source), "--publish").exit_code == 0
    assert json.loads(written.calls.last.request.content)["is_published"] is True


def test_put_refuses_a_manifest_that_names_no_template(tmp_path: Path) -> None:
    source = tmp_path / "nameless.yaml"
    source.write_text(yaml.safe_dump({"metadata": {"version": 1}}), encoding="utf-8")
    result = _run("put", "-f", str(source))
    assert result.exit_code == 1 and "metadata.name" in result.output
