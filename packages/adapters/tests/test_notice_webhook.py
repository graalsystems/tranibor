# SPDX-License-Identifier: Apache-2.0
"""`notify/webhook` (S94-06, ADR 0294 §5): one signed document, to a host the organisation opened."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from jsonschema import Draft202012Validator
from tranibor_adapters import build
from tranibor_adapters.errors import AdapterError, UpstreamError
from tranibor_adapters.notify import webhook
from tranibor_adapters.notify.webhook import PublicOnlyTransport, WebhookNotifier, document
from tranibor_contracts import load_schema
from tranibor_core.domain import Message, NoticeReference
from tranibor_core.egress import AllowedRule, EgressPolicy, EgressRefusedError, use_policy

URL = "https://hooks.example.test/in?room=4"
KEY = "k" * 40  # gitleaks:allow
NOTICE = Message(
    title="Critical finding recorded",
    body="A token is written to the log",
    url="https://c.x/p/routed",
    severity="error",
    notice=NoticeReference(
        id="n-1",
        event="finding.recorded",
        organisation="northwind",
        project="routed",
        finding_severity="critical",
        refs={"work_item_id": "w-1"},
        created_at=datetime(2026, 12, 13, 10, tzinfo=UTC),
    ),
)
OPEN = EgressPolicy(org="northwind", rules=(AllowedRule("hooks.example.test", (443,), ("api",)),))


class Receiver:
    def __init__(self, status: int = 204, **headers: str) -> None:
        self.status, self.headers = status, headers
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status, headers=self.headers, text="a stranger's text")

        return httpx.MockTransport(handle)


def _notifier(receiver: Receiver, **more: Any) -> WebhookNotifier:
    return WebhookNotifier(url=URL, signing_key=KEY, transport=receiver.transport(), **more)


async def test_the_document_is_the_contract_s_and_its_signature_verifies() -> None:
    receiver = Receiver()
    with use_policy(OPEN):
        await _notifier(receiver).send("", NOTICE)

    [request] = receiver.requests
    assert str(request.url) == URL
    assert request.headers["Idempotency-Key"] == "n-1"
    stamp, proof = (part.split("=", 1)[1] for part in request.headers["X-Tranibor-Signature"].split(","))
    expected = hmac.new(KEY.encode(), stamp.encode() + b"." + request.content, hashlib.sha256).hexdigest()
    assert proof == expected
    body = json.loads(request.content)
    Draft202012Validator(load_schema("notice-webhook.schema.json")).validate(body)
    assert (body["event"], body["finding_severity"]) == ("finding.recorded", "critical")


async def test_a_notice_of_the_organisation_has_no_project() -> None:
    assert NOTICE.notice is not None
    own = NOTICE.model_copy(
        update={"notice": NOTICE.notice.model_copy(update={"project": None, "finding_severity": None})}
    )
    body = document(own)
    Draft202012Validator(load_schema("notice-webhook.schema.json")).validate(body)
    assert body["project"] is None


@pytest.mark.parametrize("status", [302, 400, 500])
async def test_only_a_2xx_is_sent_and_a_redirect_is_not_followed(status: int) -> None:
    receiver = Receiver(status, location="https://elsewhere.example.test/")
    with use_policy(OPEN), pytest.raises(UpstreamError, match=f"answered {status}") as refusal:
        await _notifier(receiver).send("", NOTICE)
    assert len(receiver.requests) == 1
    assert "stranger" not in str(refusal.value)


async def test_a_host_the_organisation_did_not_open_is_not_called() -> None:
    receiver = Receiver()
    with use_policy(EgressPolicy(org="northwind")), pytest.raises(EgressRefusedError):
        await _notifier(receiver).send("", NOTICE)
    assert receiver.requests == []


async def test_an_unreachable_receiver_is_named_without_its_url() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timeout on {request.url}", request=request)

    notifier = WebhookNotifier(url=URL, signing_key=KEY, transport=httpx.MockTransport(down))
    with use_policy(OPEN), pytest.raises(UpstreamError) as failure:
        await notifier.send("", NOTICE)
    assert "ConnectTimeout" in str(failure.value)
    assert "room=4" not in str(failure.value) + repr(notifier)


@pytest.mark.parametrize(
    "addresses", [["10.0.0.8"], ["127.0.0.1"], ["169.254.169.254"], ["93.184.215.14", "10.0.0.8"], []]
)
async def test_a_project_s_webhook_reaches_no_private_address(
    addresses: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    receiver = Receiver()
    await _resolve(monkeypatch, addresses)
    with use_policy(OPEN), pytest.raises(AdapterError, match="webhook refused"):
        await _notifier(receiver, public_only=True).send("", NOTICE)
    assert receiver.requests == []


async def test_a_project_s_webhook_is_opened_at_the_address_that_was_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    receiver = Receiver()
    await _resolve(monkeypatch, ["93.184.215.14"])
    with use_policy(OPEN):
        await _notifier(receiver, public_only=True).send("", NOTICE)
    [request] = receiver.requests
    assert request.url.host == "93.184.215.14"
    assert request.headers["Host"] == "hooks.example.test"
    assert request.extensions["sni_hostname"] == "hooks.example.test"


async def _resolve(monkeypatch: pytest.MonkeyPatch, addresses: list[str]) -> None:
    async def resolver(_: str) -> list[str]:
        return addresses

    def transport(inner: Any) -> PublicOnlyTransport:
        return PublicOnlyTransport(inner, resolver)

    monkeypatch.setattr(webhook, "PublicOnlyTransport", transport)


@pytest.mark.parametrize("key", ["", "short"])
def test_nothing_leaves_without_a_key_worth_the_name(key: str) -> None:
    with pytest.raises(webhook.NoSigningKeyError):
        WebhookNotifier(url=URL, signing_key=key)


@pytest.mark.parametrize(
    "url", ["", "http://hooks.example.test/", "https://u:p@hooks.example.test/", "https://h.test:port/"]
)
def test_a_url_that_is_not_one_is_refused(url: str) -> None:
    with pytest.raises(AdapterError):
        webhook.check_config({"url": url})


def test_the_registry_builds_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_FAKES", "0")
    assert isinstance(build("notify", "webhook", {"url": URL, "signing_key": KEY}), WebhookNotifier)
