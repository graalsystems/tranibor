# SPDX-License-Identifier: Apache-2.0
"""The checker's document is bounded and is the contract's `RenderCheck` (ADR 0309 §6)."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
from tranibor_contracts import RenderCheck, load_schema
from tranibor_render_check.findings import MAX_FINDINGS, MAX_IMAGES, Finding, Image, Report


def test_the_same_finding_in_several_renders_is_kept_once() -> None:
    report = Report()
    for mode, width in (("light", 1280), ("dark", 1280), ("light", 390)):
        report.add(Finding("low_contrast", "faint", mode=mode, width=width, target="p", measured=1.98))  # type: ignore[arg-type]
    report.add(Finding("overflow", "too wide", mode="light", width=390))
    report.add(Finding("overflow", "too wide", mode="dark", width=390))
    contrast, wide = report.findings
    assert (contrast.mode, contrast.width) == (None, None), "in every mode, at every width"
    assert (wide.mode, wide.width) == (None, 390)


def test_the_document_is_bounded_and_is_the_contracts(tmp_path: Path) -> None:
    report = Report()
    for n in range(MAX_FINDINGS + 20):
        report.add(Finding("script_error", f"error {n} " + "x" * 400, target="t" * 400))
    picture = tmp_path / "light-1280.png"
    picture.write_bytes(b"\x89PNG")
    for _ in range(MAX_IMAGES + 2):
        report.keep(Image.of(picture, 1280, 800, mode="light", viewport=1280))
    written = json.loads(report.write(tmp_path / "out").read_text(encoding="utf-8"))
    assert written["status"] == "failed"
    assert len(written["findings"]) == MAX_FINDINGS and len(written["images"]) == MAX_IMAGES
    assert len(written["findings"][0]["message"]) <= 300 and len(written["findings"][0]["target"]) <= 200
    jsonschema.validate(written, load_schema("render-check.schema.json"))
    assert RenderCheck.model_validate(written).status == "failed"


def test_a_check_with_nothing_found_passed_and_one_that_could_not_run_says_why() -> None:
    assert Report().document() == {"status": "passed", "findings": [], "images": []}
    refused = Report(reason="request.json names neither a page nor an export").document()
    assert refused["status"] == "not_checked" and refused["reason"].startswith("request.json")
    jsonschema.validate(refused, load_schema("render-check.schema.json"))
