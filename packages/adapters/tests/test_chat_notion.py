# SPDX-License-Identifier: Apache-2.0
"""Notion webhooks, verified and normalised (S89-63, ADR 0271 §5, §7 and §8).

Notion signs the body with the subscription's verification token (`X-Notion-Signature: sha256=<hex>`)
and carries ids, never content. What these tests hold is that nothing is decided from a body that was
changed or signed under another token, that the one unsigned delivery (the subscription's token) can
never replace a token already recorded, that another workspace is refused, and that the ChatEvent has
no token and no page content.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest
from tranibor_adapters.chat.notion import NotionDelivery, NotionRefusedError, receive, verify_signature
from tranibor_adapters.errors import ConfigurationError
from tranibor_contracts import ChatEvent

TOKEN = "secret_vt_0123456789abcdef"  # a verification token's shape, not a credential
WORKSPACE = "ws-0001"
INSTANCE = f"https://api.notion.com/{WORKSPACE}"
NOW = 1_700_000_000.0


def sign(body: bytes, token: str = TOKEN) -> dict[str, str]:
    return {"X-Notion-Signature": "sha256=" + hmac.new(token.encode(), body, hashlib.sha256).hexdigest()}


def payload(**over: Any) -> bytes:
    base: dict[str, Any] = {
        "id": "evt-0001",
        "timestamp": "2023-11-14T22:13:20.000Z",
        "workspace_id": WORKSPACE,
        "workspace_name": "Acme",
        "subscription_id": "sub-1",
        "integration_id": "int-1",
        "type": "comment.created",
        "authors": [{"id": "user-ada", "type": "person"}],
        "accessible_by": [{"id": "bot-1", "type": "bot"}],
        "entity": {"id": "comment-1", "type": "comment"},
        "data": {"page_id": "page-1", "parent": {"id": "page-1", "type": "page"}},
    }
    return json.dumps(base | over).encode()


def run(body: bytes, headers: dict[str, str] | None = None, *, token: str | None = TOKEN) -> NotionDelivery:
    return receive(
        body,
        headers if headers is not None else sign(body),
        verification_token=token,
        connector="notion-main",
        instance=INSTANCE,
    )


def event_of(body: bytes, headers: dict[str, str] | None = None) -> ChatEvent:
    delivery = run(body, headers)
    assert delivery.kind == "event" and delivery.event is not None, delivery
    return delivery.event


def refused(body: bytes, headers: dict[str, str] | None = None, **kwargs: Any) -> str:
    with pytest.raises(NotionRefusedError) as caught:
        run(body, headers, **kwargs)
    return caught.value.reason


# ───────────────────────────── the signature ─────────────────────────────


def test_a_signed_delivery_is_accepted() -> None:
    assert event_of(payload()).kind == "comment_mention"


def test_a_changed_body_is_refused() -> None:
    body = payload()
    headers = sign(body)
    assert refused(body.replace(b"user-ada", b"user-adm"), headers) == "bad_signature"


def test_a_signature_under_another_token_is_refused() -> None:
    body = payload()
    assert refused(body, sign(body, "secret_vt_other")) == "bad_signature"


def test_a_missing_or_malformed_signature_is_refused() -> None:
    body = payload()
    assert refused(body, {}) == "missing_signature"
    assert refused(body, {"X-Notion-Signature": ""}) == "missing_signature"
    good = sign(body)["X-Notion-Signature"]
    assert refused(body, {"X-Notion-Signature": good.removeprefix("sha256=")}) == "bad_signature"
    assert refused(body, {"X-Notion-Signature": "sha1=" + good.removeprefix("sha256=")}) == "bad_signature"
    assert refused(body, {"X-Notion-Signature": good.upper()}) == "bad_signature"
    # The header's name is case-insensitive, as HTTP's is.
    assert event_of(body, {"x-notion-signature": good}).kind == "comment_mention"


def test_a_connector_without_a_token_accepts_no_event() -> None:
    body = payload()
    with pytest.raises(NotionRefusedError) as caught:
        run(body, sign(body), token=None)
    assert caught.value.reason == "missing_signature"
    with pytest.raises(ConfigurationError):
        verify_signature("", body, sign(body))


# ───────────────────────────── the subscription's own token ─────────────────────────────


def test_the_verification_token_is_handed_over_once_when_none_is_recorded() -> None:
    body = json.dumps({"verification_token": TOKEN}).encode()
    delivery = run(body, {}, token=None)
    assert delivery.kind == "verification" and delivery.verification_token == TOKEN
    assert delivery.event is None


def test_a_token_already_recorded_is_never_replaced_by_an_unsigned_delivery() -> None:
    body = json.dumps({"verification_token": "secret_vt_attacker"}).encode()
    assert refused(body, {}) == "missing_signature"
    # Nor is one that is signed by something other than the recorded token.
    assert refused(body, sign(body, "secret_vt_attacker")) == "bad_signature"


def test_a_verification_without_a_token_is_malformed() -> None:
    for body in (b'{"verification_token": 5}', b'{"verification_token": ""}'):
        with pytest.raises(NotionRefusedError) as caught:
            run(body, {}, token=None)
        assert caught.value.reason == "malformed"


def test_an_unsigned_event_is_not_a_verification() -> None:
    body = payload()
    with pytest.raises(NotionRefusedError) as caught:
        run(body, {}, token=None)
    assert caught.value.reason == "missing_signature"


# ───────────────────────────── the workspace ─────────────────────────────


def test_a_delivery_of_another_workspace_is_refused() -> None:
    assert refused(payload(workspace_id="ws-other")) == "foreign_instance"
    assert refused(payload(workspace_id=None)) == "foreign_instance"


def test_the_instance_must_be_a_notion_workspace() -> None:
    body = payload()
    with pytest.raises(ConfigurationError):
        receive(body, sign(body), verification_token=TOKEN, connector="c", instance="https://slack.com/T1")


# ───────────────────────────── normalising ─────────────────────────────


def test_a_comment_is_normalised_with_ids_only() -> None:
    event = event_of(payload())
    assert event.source == "notion"
    assert event.connector == "notion-main"
    assert event.instance == INSTANCE
    assert event.event_id == "evt-0001"
    assert event.kind == "comment_mention"
    assert event.actor.id == "user-ada" and event.actor.instance == INSTANCE
    # The delivery does not say who is named: the door reads the page after its commit (ADR 0271 §5).
    assert event.addressed == []
    assert event.where.page == "page-1"
    assert event.text is None
    assert event.ts.year == 2023


def test_a_page_whose_properties_changed_is_an_assignment_to_look_at() -> None:
    body = payload(
        type="page.properties_updated",
        entity={"id": "page-9", "type": "page"},
        data={
            "parent": {"id": "db-1", "type": "database", "data_source_id": "ds-1"},
            "updated_properties": ["AbCd"],
        },
    )
    event = event_of(body)
    assert event.kind == "assigned"
    assert event.where.page == "page-9" and event.where.database == "db-1"


def test_a_page_parented_update_names_no_database() -> None:
    body = payload(
        type="page.properties_updated",
        entity={"id": "page-9", "type": "page"},
        data={"parent": {"id": "p", "type": "page"}, "updated_properties": ["AbCd"]},
    )
    event = event_of(body)
    assert event.kind == "assigned" and event.where.database is None


def test_a_page_update_that_changed_no_property_is_ignored() -> None:
    body = payload(
        type="page.properties_updated", entity={"id": "p", "type": "page"}, data={"updated_properties": []}
    )
    assert run(body).kind == "ignored"


def test_what_is_not_a_comment_or_an_assignment_is_ignored() -> None:
    for kind in (
        "page.created",
        "page.deleted",
        "page.content_updated",
        "comment.updated",
        "comment.deleted",
    ):
        assert run(payload(type=kind)).kind == "ignored", kind


def test_an_event_by_a_bot_or_by_nobody_is_ignored() -> None:
    assert run(payload(authors=[{"id": "bot-1", "type": "bot"}])).kind == "ignored"
    assert run(payload(authors=[])).kind == "ignored"
    # The first person among several authors acts.
    event = event_of(payload(authors=[{"id": "bot-1", "type": "bot"}, {"id": "user-bob", "type": "person"}]))
    assert event.actor.id == "user-bob"


def test_a_delivery_without_an_id_or_a_kind_is_malformed() -> None:
    for body in (payload(id=None), payload(type=None), b"{not json", b"[1]"):
        assert refused(body, sign(body)) == "malformed"


def test_the_event_keeps_neither_the_token_nor_the_workspace_name() -> None:
    dumped = event_of(payload()).model_dump_json()
    assert TOKEN not in dumped and "Acme" not in dumped and "sha256" not in dumped
