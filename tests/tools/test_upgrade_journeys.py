# SPDX-License-Identifier: Apache-2.0
"""`tools/upgrade_journeys.py` against a scripted console: what fails a journey, what it cleans up."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
_spec = importlib.util.spec_from_file_location("upgrade_journeys", ROOT / "tools" / "upgrade_journeys.py")
assert _spec is not None and _spec.loader is not None
uj = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uj)


class Scripted:
    """A console that answers from a table; `calls` keeps what was asked."""

    def __init__(self, **over: tuple[int, Any]) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.answers: dict[str, tuple[int, Any]] = {
            "GET /login": (200, "<html>"),
            "GET /api/v1/auth/methods": (200, {"methods": [{"kind": "oidc"}]}),
            "GET /api/v1/me": (200, {"email": "p@example.org", "memberships": [{"org": "acme"}]}),
            "POST /api/v1/me/conversations": (201, {"id": "c1"}),
            "POST /api/v1/me/conversations/c1/messages": (
                200,
                {"status": "completed", "output_text": "ok"},
            ),
            "DELETE /api/v1/me/conversations/c1": (204, None),
            "GET /api/v1/me/artifacts": (200, {"items": []}),
            "GET /api/v1/me/artifacts/shared": (200, {"items": [{"id": "a1", "published_version": 2}]}),
            "GET /api/v1/artifacts/a1": (200, {"access": "reader", "published_version": 2}),
            "GET /api/v1/artifacts/a1/versions/2/content": (200, "# Report"),
            "POST /api/v1/projects/acme:test/work-items": (201, {"id": "w1", "state": "new"}),
            "POST /api/v1/work-items/w1/actions": (202, None),
            "GET /api/v1/work-items/w1": (200, {"state": "coding", "tracker_key": "T-1"}),
        }
        self.answers.update(over)

    def request(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        self.calls.append((method, path, body))
        return self.answers[f"{method} {path}"]


def _run(console: Scripted, *extra: str) -> int:
    now = ["--timeout", "0", "--interval", "0"]
    args = uj.parse(["--url", "https://x", "--project", "acme:test", *now, *extra])
    return int(uj.run(console, args))


def test_the_four_journeys_pass_and_clean_up(capsys: pytest.CaptureFixture[str]) -> None:
    console = Scripted()
    assert _run(console) == 0
    assert capsys.readouterr().out.count("ok    ") == 4
    asked = [(method, path) for method, path, _ in console.calls]
    assert ("DELETE", "/api/v1/me/conversations/c1") in asked
    stop = console.calls[-1]
    assert stop[1] == "/api/v1/work-items/w1/actions" and stop[2]["action"] == "stop"


@pytest.mark.parametrize(
    ("call", "answer", "journey"),
    [
        ("GET /api/v1/me", (401, {}), "sign-in"),
        ("POST /api/v1/me/conversations/c1/messages", (200, {"status": "failed"}), "ask"),
        ("GET /api/v1/artifacts/a1/versions/2/content", (200, ""), "artifact"),
        ("GET /api/v1/work-items/w1", (200, {"state": "new", "tracker_key": "T-1"}), "work item"),
    ],
)
def test_a_broken_journey_fails_the_command_and_the_others_still_run(
    call: str, answer: tuple[int, Any], journey: str, capsys: pytest.CaptureFixture[str]
) -> None:
    console = Scripted(**{call: answer})
    assert _run(console) == 1
    out = capsys.readouterr().out
    assert f"FAIL  {journey}:" in out
    assert out.count("\n") == 4


def test_a_journey_that_was_not_run_does_not_pass(capsys: pytest.CaptureFixture[str]) -> None:
    assert uj.run(Scripted(), uj.parse(["--url", "https://x"])) == 1
    assert "NOT CHECKED" in capsys.readouterr().out


def test_the_token_is_never_sent_in_the_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_TOKEN", "made-up")  # gitleaks:allow
    assert uj.main(["--url", "http://console.example.org"]) == 2
