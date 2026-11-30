# SPDX-License-Identifier: Apache-2.0
"""`tranibor items attach` and `items files` (S85-19, ADR 0201): files handed to a work item.

The API is faked with respx; the artefacts it answers are validated against `artifact.schema.json`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from typer.testing import CliRunner

SCHEMAS = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "schemas"
API = "http://api.test"
V1 = f"{API}/api/v1"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
ITEM = "wi-12"


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import client as client_module
    from tranibor_cli import theme

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(theme, "MONOCHROME", False)
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chg_test")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)


def _artifact(
    name: str, version: int = 1, *, handed_by: str | None = "person", size: int = 4
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "name": name,
        "type": "csv",
        "kind": "file",
        "media_type": "text/csv",
        "version": version,
        "digest": "sha256:" + "a" * 64,
        "size": size,
        "produced_by": {"run_id": "person:u-1" if handed_by == "person" else "run-9"},
        "handed_by": handed_by,
        "created_at": "2026-11-30T09:00:00Z",
    }
    import jsonschema

    schema = json.loads((SCHEMAS / "artifact.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(row)
    return row


@pytest.fixture
def router() -> Any:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def _run(*words: str) -> Any:
    from tranibor_cli.main import app

    return CliRunner().invoke(app, ["items", *words])


def _said(result: Any) -> str:
    return " ".join(ANSI.sub("", result.output).split())


def _files(tmp_path: Path, **named: bytes) -> list[str]:
    paths = []
    for name, data in named.items():
        path = tmp_path / name.replace("_", ".")
        path.write_bytes(data)
        paths.append(str(path))
    return paths


def test_attach_sends_every_file_as_the_multipart_field_files(router: Any, tmp_path: Path) -> None:
    route = router.post(f"{V1}/work-items/{ITEM}/files").mock(
        return_value=Response(201, json=[_artifact("a.csv"), _artifact("b.csv")])
    )
    a, b = _files(tmp_path, a_csv=b"1,2\n", b_csv=b"3,4\n")
    result = _run("attach", ITEM, a, b)
    assert result.exit_code == 0, result.output
    request = route.calls.last.request
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert request.content.count(b'name="files"') == 2
    assert b'filename="a.csv"' in request.content and b"3,4\n" in request.content
    said = _said(result)
    assert "handed a.csv v1 · csv · 4 bytes" in said and "handed b.csv v1" in said
    assert "2 file(s) on wi-12" in said


def test_attach_json_is_the_apis_list(router: Any, tmp_path: Path) -> None:
    router.post(f"{V1}/work-items/{ITEM}/files").mock(return_value=Response(201, json=[_artifact("a.csv")]))
    (a,) = _files(tmp_path, a_csv=b"1,2\n")
    result = _run("attach", ITEM, a, "--json")
    assert result.exit_code == 0 and json.loads(result.output)[0]["handed_by"] == "person"


@pytest.mark.parametrize(
    ("status", "detail", "expected"),
    [
        (422, "workflow `x` takes no file from a person (no `metadata.attachments`)", "takes no file"),
        (422, "`a.pdf` is a `pdf` file; this workflow accepts: csv, xlsx", "accepts: csv, xlsx"),
        (413, "file `a.csv` is 10485760 bytes at most for this project", "10485760 bytes at most"),
        (409, "work item `FIN-12` is done: it takes no more files", "takes no more files"),
        (403, "handing files to a work item needs at least the contributor role", "contributor role on"),
        (404, "Work item not found", "no work item of that id"),
    ],
)
def test_the_apis_refusals_are_said_with_their_status_and_exit_1(
    router: Any, tmp_path: Path, status: int, detail: str, expected: str
) -> None:
    router.post(f"{V1}/work-items/{ITEM}/files").mock(
        return_value=Response(status, json={"title": "No", "detail": detail})
    )
    (a,) = _files(tmp_path, a_csv=b"1,2\n")
    result = _run("attach", ITEM, a)
    assert result.exit_code == 1
    said = _said(result)
    assert f"{status} —" in said and expected in said


def test_a_local_problem_sends_nothing(router: Any, tmp_path: Path) -> None:
    route = router.post(f"{V1}/work-items/{ITEM}/files").mock(return_value=Response(201, json=[]))
    (a,) = _files(tmp_path, a_csv=b"1,2\n")
    missing = _run("attach", ITEM, a, str(tmp_path / "absent.csv"))
    assert missing.exit_code == 1 and "absent.csv: no such file" in _said(missing)
    folder = _run("attach", ITEM, str(tmp_path))
    assert folder.exit_code == 1 and "is a directory" in _said(folder)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "a.csv").write_bytes(b"z")
    twice = _run("attach", ITEM, a, str(tmp_path / "x" / "a.csv"))
    assert twice.exit_code == 1 and "given twice, none was sent: a.csv" in _said(twice)
    assert not route.called


def test_files_lists_only_what_a_person_or_an_application_handed(router: Any) -> None:
    rows = [
        _artifact("a.csv"),
        _artifact("report.md", handed_by=None),
        _artifact("b.csv", 2, handed_by="a2a"),
    ]
    router.get(f"{V1}/work-items/{ITEM}/artifacts").mock(
        return_value=Response(200, json={"items": rows, "meta": {"has_more": False, "next_cursor": None}})
    )
    result = _run("files", ITEM)
    assert result.exit_code == 0, result.output
    said = _said(result)
    assert "a.csv" in said and "b.csv" in said and "report.md" not in said
    assert "person" in said and "a2a" in said
    as_json = _run("files", ITEM, "--json")
    assert [r["name"] for r in json.loads(as_json.output)] == ["a.csv", "b.csv"]


def test_files_says_so_when_none_was_handed(router: Any) -> None:
    router.get(f"{V1}/work-items/{ITEM}/artifacts").mock(
        return_value=Response(
            200, json={"items": [_artifact("r.md", handed_by=None)], "meta": {"has_more": False}}
        )
    )
    assert "no file handed" in _said(_run("files", ITEM))


def test_a_start_that_waits_for_files_points_to_attach(router: Any) -> None:
    router.post(f"{V1}/work-items/{ITEM}/actions").mock(
        return_value=Response(
            409,
            json={
                "title": "Conflict",
                "detail": "workflow `x` requires at least 2 handed file(s) and this work item has 0",
            },
        )
    )
    result = _run("action", ITEM, "mark_agent_ready")
    assert result.exit_code == 1
    assert f"tranibor items attach {ITEM} <file>..." in _said(result)
    other = _run("action", ITEM, "pause")  # a refusal that is not about files gets no hint
    assert "items attach" not in _said(other)
