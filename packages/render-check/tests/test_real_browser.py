# SPDX-License-Identifier: Apache-2.0
"""The checker, in a real headless Chromium, on pages whose faults are known (ADR 0309 §6, S97-04).

`browser`: runs where Playwright's Chromium is installed (the job image, a developer's machine after
`playwright install chromium`), skipped elsewhere. The page is served as the content host serves it: the kit's
stylesheet and the theme, the platform's headers, the libraries from `/libs/`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ._checker import FIXTURES, LIBS, page_input


def _chromium() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as playwright:
            return Path(playwright.chromium.executable_path).is_file()
    except Exception:
        return False


pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not _chromium(), reason="Playwright's Chromium is not installed here"),
]


def _check(page: str, tmp_path: Path) -> tuple[dict[str, Any], Path]:
    source = page_input(tmp_path / "in", FIXTURES / page)
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, "-m", "tranibor_render_check.cli", str(source), str(out), "--libs", str(LIBS)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads((out / "findings.json").read_text(encoding="utf-8")), out


def test_a_page_with_a_script_error_an_overflow_and_a_faint_text_fails_with_each(tmp_path: Path) -> None:
    from tranibor_contracts import RenderCheck

    written, out = _check("broken-page.html", tmp_path)
    print(json.dumps(written, indent=1))
    assert written["status"] == "failed"
    kinds = {f["kind"] for f in written["findings"]}
    assert {"script_error", "overflow", "low_contrast", "empty_chart", "policy_refusal"} <= kinds
    (thrown,) = [f for f in written["findings"] if f["kind"] == "script_error"]
    assert "textContent" in thrown["message"]
    widths = {f["width"] for f in written["findings"] if f["kind"] == "overflow"}
    assert widths == {1280, 390}, "wider than the desktop window and than the phone's"
    faint = [
        f for f in written["findings"] if f["kind"] == "low_contrast" and f.get("target") == "p#footnote"
    ]
    assert faint and faint[0]["measured"] < 4.5 and faint[0]["expected"] == 4.5
    (refused,) = [f for f in written["findings"] if f["kind"] == "policy_refusal"]
    assert "collector.invalid" in refused["message"], "the page's own fetch, refused before the network"
    assert len(written["images"]) == 3
    for image in written["images"]:
        assert (out / "images" / image["name"]).is_file()
    RenderCheck.model_validate(written)


def test_a_clean_page_with_a_chart_passes_in_every_mode_and_width(tmp_path: Path) -> None:
    written, _ = _check("clean-page.html", tmp_path)
    assert written["status"] == "passed", written["findings"]
    assert [(i["mode"], i["viewport"]) for i in written["images"]] == [
        ("light", 1280),
        ("dark", 1280),
        ("light", 390),
    ]
