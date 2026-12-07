# SPDX-License-Identifier: Apache-2.0
"""`tranibor items mine`, `claim`, `accept` and `release` (S89-80, ADR 0247 §11).

The API is faked with respx; what is proven is what the CLI sends and what it does with each answer. The
rules themselves (a token's claim is only offered, accepting needs a fresh session) are the API's:
`apps/api/tests/test_work_item_responsibility.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from typer.testing import CliRunner

API = "http://api.test"
V1 = f"{API}/api/v1"


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import client as client_module
    from tranibor_cli import theme

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(theme, "MONOCHROME", False)
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chs_session")
    monkeypatch.setenv("TRANIBOR_ORG", "acme")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("NO_COLOR", raising=False)


def _run(*words: str) -> Any:
    from tranibor_cli.main import app

    return CliRunner().invoke(app, ["items", *words])


def _item(key: str, title: str, state: str) -> dict[str, Any]:
    return {
        "id": f"id-{key}",
        "tracker_key": key,
        "title": title,
        "responsible": {"user_id": "u1", "state": state, "since": "2026-12-01T09:00:00Z"},
    }


@respx.mock
def test_mine_lists_what_i_hold_and_what_is_offered_to_me() -> None:
    page_one = {
        "items": [_item("FIN-1", "Renew the lease", "accepted")],
        "meta": {"next_cursor": "c2", "has_more": True},
    }
    page_two = {"items": [_item("FIN-2", "Paint the hall\x1b[31m", "offered")], "meta": {"has_more": False}}
    route = respx.get(f"{V1}/me/work-items").mock(
        side_effect=[Response(200, json=page_one), Response(200, json=page_two)]
    )
    shown = _run("mine")
    assert shown.exit_code == 0, shown.output
    assert route.call_count == 2 and route.calls[1].request.url.params["cursor"] == "c2"
    assert "FIN-1" in shown.output and "Renew the lease" in shown.output and "yours" in shown.output
    assert "FIN-2" in shown.output and "tranibor items accept" in shown.output
    assert "\x1b[31m" not in shown.output, "a title is data: a control character does not reach the screen"


@respx.mock
def test_mine_says_when_there_is_nothing() -> None:
    respx.get(f"{V1}/me/work-items").mock(
        return_value=Response(200, json={"items": [], "meta": {"has_more": False}})
    )
    shown = _run("mine")
    assert shown.exit_code == 0 and "nothing is held by you" in shown.output


@respx.mock
@pytest.mark.parametrize(
    ("verb", "answer_state"), [("claim", "accepted"), ("accept", "accepted"), ("release", None)]
)
def test_each_gesture_posts_to_its_route(verb: str, answer_state: str | None) -> None:
    done = {
        "id": "w1",
        "tracker_key": "FIN-1",
        "responsible": {"state": answer_state} if answer_state else None,
    }
    route = respx.post(f"{V1}/work-items/FIN-1/responsible/{verb}").mock(
        return_value=Response(200, json=done)
    )
    shown = _run(verb, "FIN-1")
    assert shown.exit_code == 0, shown.output
    assert route.call_count == 1 and "FIN-1" in shown.output


@respx.mock
def test_release_sends_its_reason() -> None:
    route = respx.post(f"{V1}/work-items/FIN-1/responsible/release").mock(
        return_value=Response(200, json={"tracker_key": "FIN-1", "responsible": None})
    )
    assert _run("release", "FIN-1", "--reason", "on leave").exit_code == 0
    assert json.loads(route.calls[0].request.content) == {"reason": "on leave"}


@respx.mock
def test_a_claim_from_a_token_says_it_is_only_offered() -> None:
    respx.post(f"{V1}/work-items/FIN-1/responsible/claim").mock(
        return_value=Response(
            200,
            json={
                "tracker_key": "FIN-1",
                "responsible": {"state": "offered", "since": "2026-12-01T09:00:00Z"},
            },
        )
    )
    shown = _run("claim", "FIN-1")
    assert (
        shown.exit_code == 0 and "offered to you" in shown.output and "tranibor items accept" in shown.output
    )


@respx.mock
def test_accept_asks_for_a_fresh_login_when_the_authentication_is_too_old() -> None:
    respx.post(f"{V1}/work-items/FIN-1/responsible/accept").mock(
        return_value=Response(
            401, json={"title": "Unauthorized", "detail": "sign in again", "code": "step_up_required"}
        )
    )
    shown = _run("accept", "FIN-1")
    assert shown.exit_code == 1
    assert "tranibor login --fresh" in shown.output.replace("\n", " ")


@respx.mock
def test_accept_from_a_token_says_to_sign_in_as_yourself() -> None:
    respx.post(f"{V1}/work-items/FIN-1/responsible/accept").mock(
        return_value=Response(
            403,
            json={"title": "Forbidden", "detail": "accepting is yours", "code": "decision_requires_session"},
        )
    )
    shown = _run("accept", "FIN-1")
    assert shown.exit_code == 1 and "tranibor login" in shown.output
