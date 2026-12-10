"""`tranibor agent export` (S90-22): the file it writes is the API's answer, and the document validates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

API = "http://api.test"
EXPORT = f"{API}/api/v1/orgs/acme/agents/request-desk/export"


def _example() -> bytes:
    return (contracts.schemas_dir() / "examples" / "agent-export.example.json").read_bytes()


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_url": API, "token": "chg_x", "org": "acme"}))
    import tranibor_cli.client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", path)
    monkeypatch.chdir(tmp_path)


def _run(*args: str) -> tuple[int, str]:
    from tranibor_cli.main import app

    result = CliRunner().invoke(app, ["agent", "export", *args])
    return result.exit_code, result.output


@respx.mock
def test_it_writes_a_file_that_validates(tmp_path: Path) -> None:
    route = respx.get(EXPORT).respond(
        200,
        content=_example(),
        headers={
            "content-type": "application/json",
            "content-disposition": 'inline; filename="request-desk-v3.json"',
        },
    )

    code, out = _run("request-desk", "--project", "it-desk")

    assert code == 0, out
    written = tmp_path / "request-desk-v3.json"
    assert written.read_bytes() == _example()
    schema = contracts.load_schema("agent-export.schema.json")
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    assert list(validator.iter_errors(json.loads(written.read_text("utf-8")))) == []
    assert dict(route.calls.last.request.url.params) == {"format": "json", "project": "it-desk"}
    assert "wrote request-desk-v3.json (json, in `it-desk`)" in out


@respx.mock
def test_the_sheet_goes_where_it_is_told_and_dash_prints_it(tmp_path: Path) -> None:
    sheet = "# Request desk (`request-desk` v2)\n"
    route = respx.get(EXPORT).respond(200, text=sheet, headers={"content-type": "text/markdown"})

    code, out = _run("request-desk", "--format", "markdown", "--version", "2", "-o", "desk.md")
    assert code == 0, out
    assert (tmp_path / "desk.md").read_text("utf-8") == sheet
    assert dict(route.calls.last.request.url.params) == {"format": "markdown", "version": "2"}

    code, out = _run("request-desk", "--format", "markdown", "-o", "-")
    assert code == 0 and out == sheet


@respx.mock
def test_a_refusal_is_reported_and_nothing_is_written(tmp_path: Path) -> None:
    respx.get(EXPORT).respond(404, json={"title": "Not found", "detail": "Agent acme/request-desk"})

    code, out = _run("request-desk")

    assert code != 0 and "request-desk" in out
    assert not list(tmp_path.glob("request-desk*"))


def test_a_format_the_api_does_not_serve_is_refused() -> None:
    code, out = _run("request-desk", "--format", "pdf")
    assert code != 0 and "json, yaml, markdown" in out
