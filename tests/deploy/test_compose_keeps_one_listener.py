"""The compose installs keep the API's single listener (ADR 0319, #1061).

The chart gives the run's API a port of its own (`TRANIBOR_INTERNAL_PORT`): the public port then refuses
`/api/v1/internal`. A compose install sends its runs to the public port (`http://api:8000`, or the personal
bundle's edge, which routes `/api/v1/internal` to it), so setting the variable there would end every run
at its first call. Its runners share one Docker network with the API: no policy tells their addresses apart,
and the personal bundle trusts one hop, the edge.
"""

from __future__ import annotations

import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE_FILES = (
    "compose.yaml",
    "deploy/personal/compose.yaml",
    "packages/cli/src/tranibor_cli/local/bundle/compose.yaml",
)


@pytest.mark.parametrize("path", COMPOSE_FILES)
def test_a_compose_install_does_not_split_the_api_listener(path: str) -> None:
    text = (ROOT / path).read_text(encoding="utf-8")
    assert "TRANIBOR_INTERNAL_PORT" not in text, (
        f"{path} sends runs to the API's public port: a second listener would refuse them (ADR 0319)"
    )
    assert "TRANIBOR_INTERNAL_API_URL" in text
