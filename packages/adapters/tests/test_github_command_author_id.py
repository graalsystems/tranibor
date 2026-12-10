"""A `/choregos` comment carries the commenter's stable numeric id, not only the login (S47-14)."""

from __future__ import annotations

from typing import Any

from tranibor_adapters.tracker.github_events import parse_github_event
from tranibor_contracts import InboundEventType


def _comment(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": "created",
        "repository": {"full_name": "northwind/billing-api"},
        "issue": {"number": 7, "title": "Credit notes fail"},
        "comment": {"body": "/choregos pause", "user": user},
        "sender": user,
    }


def test_a_command_carries_the_commenter_id() -> None:
    events = parse_github_event("issue_comment", "d1", _comment({"login": "mallory", "id": 1001}))
    decision = next(e for e in events if e.type == InboundEventType.HUMAN_DECISION)
    assert decision.payload["by_id"] == "1001"
    assert decision.payload["by"] == "mallory"


def test_a_comment_without_an_id_carries_an_empty_one() -> None:
    events = parse_github_event("issue_comment", "d2", _comment({"login": "mallory"}))
    decision = next(e for e in events if e.type == InboundEventType.HUMAN_DECISION)
    assert decision.payload["by_id"] == ""


def test_a_command_names_the_instance_its_author_is_an_account_of() -> None:
    """ADR 0161, amendment of 2026-12-10: the id is an account of one instance, read from the repository's
    page: github.com, or a GitHub Enterprise Server under its address."""
    for page, instance in (
        ("https://github.com/northwind/billing-api", "https://github.com"),
        ("https://ghes.northwind.example/northwind/billing-api", "https://ghes.northwind.example"),
    ):
        payload = _comment({"login": "mallory", "id": 1001})
        payload["repository"] = {"full_name": "northwind/billing-api", "html_url": page}
        events = parse_github_event("issue_comment", "d3", payload)
        decision = next(e for e in events if e.type == InboundEventType.HUMAN_DECISION)
        assert decision.payload["by_forge"] == {"provider": "github", "base_url": instance}


def test_a_repository_without_its_page_names_no_instance() -> None:
    events = parse_github_event("issue_comment", "d4", _comment({"login": "mallory", "id": 1001}))
    decision = next(e for e in events if e.type == InboundEventType.HUMAN_DECISION)
    assert decision.payload["by_forge"] is None
