# SPDX-License-Identifier: Apache-2.0
"""A make keeps what its script printed, whether it succeeded or failed, and the figures it wrote in
`out/figures.json`, which is never a file it delivers (ADR 0341 §1, S102-16). Each test names its guard."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_core import recipe_trace as shared
from tranibor_make import cli

FIGURES = {
    "total": {"value": 1150, "unit": "EUR", "from": [1, "inputs/margins.csv, column revenue"]},
    "month": {"value": "2026-11"},
}


def _workspace(tmp_path: Path, script: str) -> Path:
    run = tmp_path / ".tranibor"
    (run / "inputs").mkdir(parents=True)
    (run / "fields.json").write_text(json.dumps({"question": "The margin", "script": script}))
    return tmp_path


def _made(workspace: Path, script: str) -> dict[str, Any]:
    cli.make(_workspace(workspace, script), python=sys.executable, timeout_s=10)
    made = json.loads((workspace / ".tranibor" / "job.json").read_text())["outputs"]["made"]
    assert isinstance(made, dict)
    return made


def _writes(figures: str) -> str:
    return (
        "print('read 3 lines')\nprint('total 1150')\n"
        "open('out/page.html', 'w').write('<p>1150</p>')\n"
        f"open('out/figures.json', 'w').write({figures!r})\n"
    )


def test_a_script_that_succeeded_keeps_what_it_printed_and_its_figures(tmp_path: Path) -> None:
    made = _made(tmp_path, _writes(json.dumps(FIGURES)))

    assert made["status"] == "made" and made["error"] is None
    assert made["printed"] == "read 3 lines\ntotal 1150", "printed lines are kept on success too"
    assert made["figures"] == FIGURES and made["figures_refused"] is None
    assert [f["name"] for f in made["files"]] == ["page.html"], "figures.json is not a file the make delivers"
    assert made["refused"] == [], "figures.json is not refused as a file either"
    assert not (tmp_path / ".tranibor" / "outputs" / "figures.json").exists()


def test_what_a_script_printed_is_kept_as_its_tail(tmp_path: Path) -> None:
    made = _made(
        tmp_path, "for n in range(2000): print(f'line {n}')\nopen('out/a.csv', 'w').write('a\\n1')\n"
    )
    printed = str(made["printed"])
    assert len(printed) == cli.PRINTED_CHARS and printed.endswith("line 1999")


@pytest.mark.parametrize(
    ("figures", "said"),
    [
        ("[1, 2]", "a JSON object"),
        ("{not json", "not JSON"),
        (json.dumps({"total": 3}), "the figure `total` is an object"),
        (json.dumps({"total": {"value": True}}), "neither a number nor a text"),
        (json.dumps({"total": {"value": 1, "note": "x"}}), "has `note`"),
        (json.dumps({"total": {"value": 1, "from": [0]}}), "a position under 1"),
        (json.dumps({f"f{n}": {"value": n} for n in range(101)}), "at most 100"),
    ],
)
def test_figures_that_are_not_that_shape_are_refused_with_a_sentence_and_the_run_is_still_made(
    tmp_path: Path, figures: str, said: str
) -> None:
    made = _made(tmp_path, _writes(figures))

    assert made["status"] == "made" and made["exit_code"] == 0, "refused figures do not fail the run"
    assert made["figures"] is None
    assert said in str(made["figures_refused"]) and "figures.json` is refused" in str(made["figures_refused"])
    assert [f["name"] for f in made["files"]] == ["page.html"]


def test_a_script_that_failed_keeps_what_it_printed_too(tmp_path: Path) -> None:
    made = _made(tmp_path, "print('read 2 lines')\nraise SystemExit(3)\n")
    assert made["status"] == "failed" and made["printed"] == "read 2 lines"
    assert made["figures"] is None and made["figures_refused"] is None


@pytest.mark.parametrize(
    "value",
    [
        FIGURES,
        [1],
        {"a": {"value": float("inf")}},
        {"a": {"value": "x" * 201}},
        {"a": {"value": 1, "unit": "x" * 33}},
        {"a": {"value": 1, "from": "x"}},
        {"a": {"value": 1, "from": [True]}},
        {"": {"value": 1}},
        {"a\nb": {"value": 1}},
    ],
)
def test_the_job_and_the_platform_judge_figures_alike(value: Any) -> None:
    assert cli.figures_problem(value) == shared.figures_problem(value)


def test_the_job_and_the_platform_agree_on_the_trace_s_bounds() -> None:
    assert cli.FIGURES == shared.FIGURES_FILE and cli.PRINTED_CHARS == shared.PRINTED_CHARS
    assert (
        cli.MAX_FIGURES_BYTES,
        cli.MAX_FIGURES,
        cli.MAX_FIGURE_NAME,
        cli.MAX_FIGURE_TEXT,
        cli.MAX_UNIT,
        cli.MAX_FROM,
        cli.MAX_FROM_TEXT,
    ) == (
        shared.MAX_FIGURES_BYTES,
        shared.MAX_FIGURES,
        shared.MAX_FIGURE_NAME,
        shared.MAX_FIGURE_TEXT,
        shared.MAX_UNIT,
        shared.MAX_FROM,
        shared.MAX_FROM_TEXT,
    )
