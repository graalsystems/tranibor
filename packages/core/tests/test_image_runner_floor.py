"""The runner version a job image's tag declares, and the operator's floor (#1431)."""

from __future__ import annotations

import pytest
from tranibor_core.images import image_runner_version, runner_floor_refusal

DIGEST = "@sha256:" + "a" * 64


@pytest.mark.parametrize(
    ("reference", "version"),
    [
        ("reg/x:0.22.0", (0, 22, 0)),
        (f"reg:5000/team/x:v0.22.3-quant{DIGEST}", (0, 22, 3)),
        ("x:0.9", (0, 9, 0)),
        (f"reg/x{DIGEST}", None),
        ("reg/x:latest", None),
        ("reg:5000/x", None),
    ],
)
def test_the_version_is_read_from_the_tag(reference: str, version: tuple[int, int, int] | None) -> None:
    assert image_runner_version(reference) == version


def test_an_older_image_is_refused_a_newer_or_unknown_one_is_not() -> None:
    assert runner_floor_refusal("q", "reg/x:0.22.0", "0.23.0")
    assert runner_floor_refusal("q", "reg/x:0.23.0", "0.23.0") is None
    assert runner_floor_refusal("q", "reg/x:0.30.1", "0.23.0") is None
    assert runner_floor_refusal("q", f"reg/x{DIGEST}", "0.23.0") is None
    assert runner_floor_refusal("q", "reg/x:0.1.0", "") is None
