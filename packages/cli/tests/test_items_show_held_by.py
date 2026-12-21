# SPDX-License-Identifier: Apache-2.0
"""`tranibor items show` says which person's code session holds the work item (S104-13, ADR 0344 point 7).

The API is faked with respx; every payload is validated against `openapi.yaml` (`contract`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from typer.testing import CliRunner

API = "http://api.test"
V1 = f"{API}/api/v1"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chg_test")
    monkeypatch.setenv("TRANIBOR_ORG", "acme")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("NO_COLOR", raising=False)


@pytest.fixture
def platform(contract: Any) -> Iterator[respx.Router]:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{V1}/orgs").mock(
            return_value=Response(200, json={"items": [], "meta": {"next_cursor": None, "has_more": False}})
        )
        router.get(f"{V1}/work-items/w1/timeline").mock(
            return_value=Response(200, json={"items": [], "meta": {"has_more": False, "next_cursor": None}})
        )
        yield router


def _show(router: respx.Router, contract: Any, **extra: Any) -> str:
    from tranibor_cli.main import app

    item = {
        "id": "w1",
        "project_slug": "billing",
        "tracker_key": "BIL-1",
        "title": "Fix",
        "state": "open",
        "totals": {},
        **extra,
    }
    router.get(f"{V1}/work-items/w1").mock(return_value=Response(200, json=contract("WorkItem", item)))
    result = CliRunner().invoke(app, ["items", "show", "w1"])
    assert result.exit_code == 0, result.output
    return " ".join(ANSI.sub("", result.output).split())


def test_the_holder_is_printed_when_a_code_session_holds_the_item(
    platform: respx.Router, contract: Any
) -> None:
    held = {"code_session_id": "cs-1", "user_display": "Lea Martin", "since": "2026-12-21T09:30:00Z"}
    said = _show(platform, contract, held_by=held)
    assert "held by: Lea Martin in a code session since 2026-12-21T09:30:00" in said


def test_nothing_is_said_when_no_session_holds_it(platform: respx.Router, contract: Any) -> None:
    assert "held by" not in _show(platform, contract)
    assert "held by" not in _show(platform, contract, held_by=None)
