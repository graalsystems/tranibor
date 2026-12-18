# SPDX-License-Identifier: Apache-2.0
"""`tranibor-render-check INPUT OUTPUT`: files in, `findings.json` out, and nothing read outside the input."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_render_check import cli

from ._checker import deck


def _run(source: Path, out: Path) -> tuple[int, dict[str, Any]]:
    code = cli.main([str(source), str(out), "--libs", str(source / "no-libs")])
    return code, json.loads((out / "findings.json").read_text(encoding="utf-8"))


def _request(source: Path, request: object) -> Path:
    source.mkdir(parents=True, exist_ok=True)
    (source / "request.json").write_text(json.dumps(request), encoding="utf-8")
    return source


@pytest.mark.parametrize(
    "request_",
    [
        {},
        {"page": {"origin": "https://x.invalid", "headers": {}, "documents": {"light": "light.html"}}},
        {"exports": [{"format": "pdf", "file": "export.pdf"}]},
        {"exports": [{"format": "pptx", "file": "../secret.pptx"}]},
        {"exports": [{"format": "pptx", "file": "absent.pptx"}]},
    ],
)
def test_an_input_the_program_does_not_understand_is_not_checked(tmp_path: Path, request_: object) -> None:
    code, written = _run(_request(tmp_path / "in", request_), tmp_path / "out")
    assert code == 2
    assert written["status"] == "not_checked" and written["reason"]


def test_a_linked_file_is_not_read(tmp_path: Path) -> None:
    secret = tmp_path / "secret.pptx"
    secret.write_bytes(deck(overlap=True))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").symlink_to(secret)
    code, written = _run(source, tmp_path / "out")
    assert (code, written["status"]) == (2, "not_checked")


def test_a_deck_is_checked_for_overlaps_and_an_export_nobody_could_draw_is_a_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-programs"))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").write_bytes(deck(overlap=True))
    code, written = _run(source, tmp_path / "out")
    assert code == 0 and written["status"] == "failed"
    overlap, failed = written["findings"]
    assert (overlap["kind"], overlap["slide"], overlap["target"]) == ("overlap", 1, "Title / Body")
    assert failed == {
        "kind": "render_failed",
        "message": "The pptx export was not drawn: LibreOffice is not installed here",
        "format": "pptx",
    }


def test_a_deck_python_pptx_cannot_open_is_a_finding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "no-programs"))
    source = _request(tmp_path / "in", {"exports": [{"format": "pptx", "file": "export.pptx"}]})
    (source / "export.pptx").write_bytes(b"not a deck")
    _, written = _run(source, tmp_path / "out")
    assert written["findings"][0]["kind"] == "render_failed"
    assert written["findings"][0]["message"].startswith("The deck could not be read")


def test_only_scripts_and_fonts_are_served_from_the_libraries(tmp_path: Path) -> None:
    libs = tmp_path / "libs"
    libs.mkdir()
    for name in ("kit.js", "inter.woff2", "notes.txt"):
        (libs / name).write_bytes(b"x")
    assert sorted(cli.libraries(libs)) == ["inter.woff2", "kit.js"]
    assert cli.libraries(tmp_path / "absent") == {}
