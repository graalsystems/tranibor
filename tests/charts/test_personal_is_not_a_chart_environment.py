"""The chart does not offer the personal posture (ADR 0242, decision 1; #2596).

`personal` is one person's installation, deployed with `deploy/personal/`. Rendered by the chart, every
process would read `TRANIBOR_ENV=personal` and apply that posture's defaults on a cluster that serves
several people, so `templates/guard.yaml` refuses the value, whatever its case or surrounding spaces, and
names the setting.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["helm", "template", "tranibor", str(CHART), "--set-string", f"global.environment={environment}"],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("environment", ["personal", "Personal", " PERSONAL "])
def test_the_chart_refuses_the_personal_posture(environment: str) -> None:
    rendered = _render(environment)
    assert rendered.returncode != 0, "the chart rendered global.environment=personal"
    assert "global.environment" in rendered.stderr
    assert "deploy/personal/" in rendered.stderr


def test_a_bench_environment_still_renders() -> None:
    rendered = _render("dev")
    assert rendered.returncode == 0, rendered.stderr[-800:]
