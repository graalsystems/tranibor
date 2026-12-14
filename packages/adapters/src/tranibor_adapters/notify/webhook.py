# SPDX-License-Identifier: Apache-2.0
"""A notice posted to a receiver the organisation writes itself (ADR 0294 §5): one signed JSON document.

`notice-webhook.schema.json`, version 1. `X-Tranibor-Signature` proves who sent it and `Idempotency-Key`, the
notice's id, lets the receiver drop the second copy of a delivery that is at least once. The organisation's
egress list decides whether the host may be reached, a redirect is an answer like any other that is not a 2xx,
and the answer's body is never read: it would be a stranger's text in our records.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from tranibor_contracts.wire import header
from tranibor_core.domain import Message

from ..errors import AdapterError, UpstreamError
from ..http.egress import guarded
from ..http.signature import signature
from .web_push import public_addresses, system_resolver

VERSION: Final = 1
#: A key somebody types: short of this, an HMAC is guessed from one document.
MIN_KEY: Final = 32


class NoSigningKeyError(AdapterError):
    """Nothing leaves unsigned: the destination waits for its key."""


def check_url(url: object) -> str:
    """An `https` URL with a host and no credentials in it."""
    text = str(url or "").strip()
    try:
        parts = urlsplit(text)
        usable = parts.scheme == "https" and bool(parts.hostname) and not (parts.username or parts.password)
        _ = parts.port  # a port that is not one raises
    except ValueError:
        usable = False
    if not usable:
        raise AdapterError("a webhook is an `https` URL with a host and no credentials in it")
    return text


def check_config(config: dict[str, Any]) -> None:
    check_url(config.get("url"))


def document(message: Message) -> dict[str, Any]:
    """The body: references, a title and a link, as every notice (ADR 0294 §8)."""
    notice = message.notice
    if notice is None:
        raise AdapterError("a webhook carries notices only")
    return {
        "version": VERSION,
        "id": notice.id,
        "event": notice.event,
        "organisation": notice.organisation,
        "project": notice.project,
        "severity": message.severity,
        "finding_severity": notice.finding_severity,
        "title": message.title,
        "line": message.body,
        "refs": notice.refs,
        "url": message.url,
        "created_at": notice.created_at.isoformat(),
    }


class PublicOnlyTransport(httpx.AsyncBaseTransport):
    """Opens the request to an address it resolved and found public: a second DNS answer sends it nowhere
    else. `Host` and the TLS server name stay the host's."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport | None = None,
        resolver: Callable[[str], Awaitable[list[str]]] = system_resolver,
    ) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._resolver = resolver

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        try:
            address = (await public_addresses(host, self._resolver))[0]
        except ValueError as refusal:
            raise AdapterError(f"webhook refused: {refusal}") from None
        request.extensions = {**request.extensions, "sni_hostname": host}
        request.url = request.url.copy_with(host=address)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class WebhookNotifier:
    """Posts the signed document. `public_only` is a project's own webhook: whoever wrote its URL does not
    administer the organisation, and is given no way to its private network."""

    channel_kind = "webhook"

    def __init__(
        self,
        *,
        url: str,
        signing_key: str,
        public_only: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        self._url = check_url(url)
        if not signing_key:
            raise NoSigningKeyError("this webhook has no signing key: create it first")
        if len(signing_key) < MIN_KEY:
            raise NoSigningKeyError(f"a signing key has at least {MIN_KEY} characters")
        self._key = signing_key
        self._transport = guarded(PublicOnlyTransport(transport) if public_only else transport)
        self._timeout_s = timeout_s

    def __repr__(self) -> str:
        return f"WebhookNotifier(host={urlsplit(self._url).hostname})"

    async def send(self, channel: str, message: Message) -> None:
        content = document(message)
        body = json.dumps(content, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode()
        headers = {
            "Content-Type": "application/json",
            "Idempotency-Key": str(content["id"]),
            header("Signature"): signature(self._key, body),
        }
        try:
            async with (
                httpx.AsyncClient(
                    transport=self._transport, timeout=self._timeout_s, follow_redirects=False
                ) as http,
                http.stream("POST", self._url, content=body, headers=headers) as response,
            ):
                status = response.status_code
        except AdapterError:
            raise  # an egress refusal, or a private address: its text names the host, never the path
        except httpx.HTTPError as failure:
            raise UpstreamError("webhook", f"unreachable ({type(failure).__name__})") from None
        if not 200 <= status < 300:
            raise UpstreamError("webhook", f"the receiver answered {status}", status_code=status)

    async def test(self) -> dict[str, Any]:
        return {"ok": True, "mode": "webhook"}
