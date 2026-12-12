# SPDX-License-Identifier: Apache-2.0
"""The Ecphoria knowledge index: a `service` key reads the documents API for a person (ADR 0291).

Ecphoria's handlers answer the body itself, with no envelope (`api_ok`), and an error as
`{"error": {"code", "message"}}`. A `{"data": …}` wrapper is unwrapped too, should a deployment add one.

Principals are asserted in the request body, verbatim: the index compares them exactly. They are never
logged. The circuit breaker is `EcphoriaMemory`'s: three failures to answer open it for thirty seconds.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import httpx
import structlog

from .base import (
    MAX_K,
    IndexDocument,
    IndexFilters,
    IndexHit,
    IndexRefusedError,
    IndexSearch,
    IndexStats,
    IndexUnavailableError,
)

log = structlog.get_logger(__name__)

TENANT_HEADER = "X-Ecphoria-Tenant"
#: Failures to answer in a row that open the circuit, and for how long it stays open.
BREAKER_FAILURES = 3
BREAKER_OPEN_SECONDS = 30.0
_EXCERPT_CHARS = 600


class EcphoriaKnowledgeIndex:
    """The REST client of one Ecphoria, with a `service` key. The index project is named per call."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str = "",
        tenant: str | None = None,
        read_timeout_s: float = 5.0,
        connect_timeout_s: float = 2.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.tenant = tenant
        self.timeout = httpx.Timeout(read_timeout_s, connect=connect_timeout_s)
        self._client = client or httpx.AsyncClient(timeout=self.timeout)
        self._breaker_until = 0.0
        self._failures = 0

    async def aclose(self) -> None:
        await self._client.aclose()

    # -- the port ---------------------------------------------------------------------------------

    async def search(
        self,
        *,
        project: str,
        query: str,
        k: int,
        principals: Sequence[str],
        filters: IndexFilters,
    ) -> IndexSearch:
        body: dict[str, Any] = {
            "query": query,
            "k": max(1, min(int(k), MAX_K)),
            "project": project,
            "principals": list(principals),
            "filters": _filters_body(filters),
        }
        payload = await self._call("POST", "/api/v1/documents/search", json=body)
        hits = tuple(_hit(raw) for raw in payload.get("hits") or [])
        return IndexSearch(mode=str(payload.get("mode") or "lexical"), hits=hits)

    async def read(
        self,
        *,
        project: str,
        path: str,
        section: str | None,
        principals: Sequence[str],
        filters: IndexFilters | None = None,
    ) -> IndexDocument | None:
        body: dict[str, Any] = {"project": project, "path": path, "principals": list(principals)}
        if section:
            body["section"] = section
        scope = _filters_body(filters) if filters is not None else {}
        if scope:  # an older index never sees the key when the base has no scope
            body["filters"] = scope
        payload = await self._call("POST", "/api/v1/documents/read", json=body, missing_ok=True)
        if payload is None:  # invisible and absent are the same answer
            return None
        return IndexDocument(
            path=str(payload.get("path") or path),
            title=_text(payload.get("title")),
            url=_text(payload.get("url")),
            markdown=str(payload.get("markdown") or ""),
            sections=tuple(str(s) for s in payload.get("sections") or []),
        )

    async def stats(self, *, project: str) -> IndexStats:
        payload = await self._call("GET", "/api/v1/documents/stats", params={"project": project})
        return IndexStats(
            documents=int(payload.get("documents") or 0),
            sections=int(payload.get("sections") or 0),
            restricted=int(payload.get("restricted") or 0),
            by_source={str(k): int(v) for k, v in (payload.get("by_source") or {}).items()},
            by_container={str(k): int(v) for k, v in (payload.get("by_container") or {}).items()},
            last_ingest_at=_when(payload.get("last_ingest_at")),
        )

    async def health(self) -> bool:
        """True when `/health` answers 2xx. Never raises, never moves the circuit."""
        try:
            response = await self._client.get(
                f"{self.base_url}/health", headers=self._headers(), timeout=self.timeout
            )
        except httpx.HTTPError:
            return False
        return response.is_success

    # -- the wire ---------------------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.tenant:
            headers[TENANT_HEADER] = self.tenant
        return headers

    def _circuit_open(self) -> bool:
        return time.monotonic() < self._breaker_until

    def _failed(self) -> None:
        self._failures += 1
        if self._failures >= BREAKER_FAILURES:
            self._breaker_until = time.monotonic() + BREAKER_OPEN_SECONDS
            self._failures = 0

    async def _call(self, method: str, path: str, *, missing_ok: bool = False, **kwargs: Any) -> Any:
        """One request: the decoded body, `None` for a 404 when `missing_ok`, else a named error."""
        if self._circuit_open():
            raise IndexUnavailableError("[knowledge-index] circuit open: the index failed repeatedly")
        try:
            response = await self._client.request(
                method, f"{self.base_url}{path}", headers=self._headers(), timeout=self.timeout, **kwargs
            )
        except httpx.HTTPError as error:
            self._failed()
            log.warning("knowledge_index_unreachable", path=path, error=type(error).__name__)
            raise IndexUnavailableError(
                f"[knowledge-index] {method} {path}: {type(error).__name__}"
            ) from error
        status = response.status_code
        if status in (401, 403):
            self._failures = 0  # the index answered: it is the credential, not the availability
            raise IndexRefusedError(f"[knowledge-index] {method} {path} → {status}: {_reason(response)}")
        if status == 404 and missing_ok:
            self._failures = 0
            return None
        if status >= 400:
            if status >= 500:
                self._failed()
            raise IndexUnavailableError(f"[knowledge-index] {method} {path} → {status}: {_reason(response)}")
        self._failures = 0
        try:
            payload = response.json() if response.content else {}
        except ValueError as error:
            self._failed()
            raise IndexUnavailableError(
                f"[knowledge-index] {method} {path}: the answer is not JSON"
            ) from error
        return _unwrap(payload)


def _unwrap(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict) and set(payload) == {"data"} and isinstance(payload["data"], dict):
        return payload["data"]
    return payload if isinstance(payload, dict) else {}


def _reason(response: httpx.Response) -> str:
    """The index's stable `code` and message, or the head of its body: never the request."""
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    if isinstance(error, dict):
        return f"{error.get('code', '')} {error.get('message', '')}".strip()[:200]
    return response.text[:200]


def _filters_body(filters: IndexFilters) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for name in ("sources", "containers", "langs", "labels"):
        values = getattr(filters, name)
        if values:
            body[name] = list(values)
    if filters.modified_after is not None:
        body["modified_after"] = filters.modified_after.isoformat()
    if filters.modified_before is not None:
        body["modified_before"] = filters.modified_before.isoformat()
    if filters.path_prefix:
        body["path_prefix"] = filters.path_prefix
    return body


def _text(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _hit(raw: dict[str, Any]) -> IndexHit:
    return IndexHit(
        path=str(raw.get("path") or ""),
        section=str(raw.get("section") or ""),
        ordinal=int(raw.get("ordinal") or 0),
        excerpt=str(raw.get("excerpt") or "")[:_EXCERPT_CHARS],
        score=float(raw.get("score") or 0.0),
        title=_text(raw.get("title")),
        url=_text(raw.get("url")),
        source=_text(raw.get("source")),
        container=_text(raw.get("container")),
        modified_at=_when(raw.get("modified_at")),
    )
