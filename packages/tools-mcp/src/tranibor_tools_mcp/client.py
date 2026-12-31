# SPDX-License-Identifier: Apache-2.0
"""The internal API client: the runner's only way out."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from tranibor_contracts import ContextPack, Finding, StageInput, StageResult
from tranibor_contracts.wire import header

#: The page size the runner reads its lists with (the API's ceiling).
_PAGE_LIMIT = 200

#: The headers that say which door a tool call came through (ADR 0122 §4), as `callRunTool` reads them.
#: The new names only since 0.34.0 (ADR 0226, R7).
TOOL_ORIGIN_HEADER = header("Tool-Origin")
SCRIPT_HEADER = header("Script")

#: The pauses before each new try of a call the runner may repeat, when the API answers 5xx or cannot be
#: reached (#3233): five tries over about a minute, the time a database restart or an API pod's rollout
#: takes. A restart of the platform's database during a run's start-up answered 500 to its egress token,
#: and the run failed, counted as one of its step's attempts, through no fault of the agent.
RETRY_DELAYS: tuple[float, ...] = (3.0, 6.0, 12.0, 24.0)

#: The pauses before each new try of the two calls that end a step, its result and the journal batch that
#: carries it: nine tries over about 2.5 minutes, the time a rolling update of the API takes. Posting twice
#: has no second effect (ADR 0008): the result route answers `already_recorded` and the events route skips
#: the `seq`s it knows. The runner's client passes it; the tool sidecar's does not.
DELIVERY_RETRY_DELAYS: tuple[float, ...] = (3.0, 6.0, 12.0, 24.0, 30.0, 30.0, 30.0, 30.0)


class InternalApiError(RuntimeError):
    """The internal API refused a call."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(f"internal API: {status_code} — {detail}")
        self.status_code = status_code
        self.detail = detail


def platform_unavailable(error: BaseException) -> bool:
    """Whether `error` says the platform could not answer, rather than that it refused: a 5xx of the
    internal API, or no answer at all (a refused connection, a timeout, a cut stream)."""
    if isinstance(error, InternalApiError):
        return error.status_code >= 500
    return isinstance(error, httpx.TransportError)


@dataclass(frozen=True)
class Relayed:
    """An answer of the internal API as it came, for a door that hands it on unchanged (the tool
    bridge, ADR 0122 §1): its status, its bytes, its media type, and `Retry-After` when it has one."""

    status_code: int
    content: bytes
    media_type: str
    retry_after: str | None = None

    @classmethod
    def of(cls, response: httpx.Response) -> Relayed:
        return cls(
            response.status_code,
            response.content,
            response.headers.get("content-type", "application/octet-stream"),
            response.headers.get("retry-after"),
        )


@dataclass(frozen=True)
class GitGrant:
    """One token of a run's git grants (ADR 0275 §8, `GitToken.grants[]`): the owner it was minted for, the
    `owner/name` of each repository it opens, and the token itself, kept in memory only."""

    owner: str
    repositories: tuple[str, ...]
    token: str = field(repr=False)


#: What a caller may make of every request before it leaves (the runner's subscription scrub, ADR 0264 §6).
Rewrite = Callable[[httpx.Request], Awaitable[httpx.Request]]


class RewritingClient(httpx.AsyncClient):
    """An `httpx.AsyncClient` that hands every request to `rewrite` before it sends it: `InternalClient`'s,
    and the runner's MCP listener's to the servers it forwards to (ADR 0264 §6).

    Every verb of httpx (`request`, `get`, `post`, `put`, `stream`) ends in `send`, and `send` comes before
    the choice of a transport. Not a transport itself on purpose: httpx takes the proxies of the environment
    only for a client without a transport of its own, and the runner may reach its platform through one (a
    person's machine behind a proxy); a rewrite here keeps them, whichever transport carries the request."""

    def __init__(self, rewrite: Rewrite, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._rewrite = rewrite

    async def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        return await super().send(await self._rewrite(request), **kwargs)


class InternalClient:
    """Calls to the API's `/internal`, authenticated with the run token.

    `rewrite`, when given, sees every request before it leaves, whatever method made it: the runner of a
    subscription run scrubs its person's token out of each URL and body there (ADR 0264 §6).

    With `retry_delays` (the runner's client passes `RETRY_DELAYS`, #3233), a call that can be repeated
    without a second effect (a read, a token minted again) is tried again after each of them while the API
    answers 5xx or cannot be reached; the others, and every 4xx, fail at once. The journal's events are not:
    a lost batch never holds the agent up (`EventJournal.flush`). Without them (the default, the tool
    sidecar's), every call is tried once, and the sidecar's bridge answers a 503 its script tries again.

    `delivery_retry_delays` (the runner's client passes `DELIVERY_RETRY_DELAYS`) is the longer schedule of the
    step's result: the same rule, a 5xx or no answer, never a 4xx. Without it the result is tried once. The
    step's last journal batch waits in `EventJournal.drain`, which repeats a plain `post_events`."""

    def __init__(
        self,
        base_url: str,
        run_id: str,
        token: str,
        *,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        rewrite: Rewrite | None = None,
        retry_delays: Sequence[float] = (),
        delivery_retry_delays: Sequence[float] = (),
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.retry_delays = tuple(retry_delays)
        self.delivery_retry_delays = tuple(delivery_retry_delays)
        self.run_id = run_id
        headers = {"Authorization": f"Bearer {token}"}
        self._client = (
            httpx.AsyncClient(timeout=timeout, headers=headers, transport=transport)
            if rewrite is None
            else RewritingClient(rewrite, timeout=timeout, headers=headers, transport=transport)
        )
        self._event_lock = asyncio.Lock()
        self._scope_listeners: list[Callable[[list[str]], None]] = []

    def on_scope_granted(self, listener: Callable[[list[str]], None]) -> None:
        """Called with the granted paths each time the API widens the run's scope through this client
        (`request_scope_change`, or `request_capability` for a `scope`): the runner's guard rails widen at
        once, so the path is writable for the rest of the run (#3262). A tools server that runs beside the
        runner, with a client of its own, reaches nobody here: the runner reads its scope again before
        the scope check."""
        self._scope_listeners.append(listener)

    def _scope_granted(self, paths: list[str]) -> None:
        for listener in self._scope_listeners:
            listener(list(paths))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> InternalClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def _url(self, suffix: str) -> str:
        return f"{self.base_url}/runs/{self.run_id}{suffix}"

    async def _request(
        self,
        method: str,
        suffix: str,
        *,
        again: bool = False,
        delays: Sequence[float] | None = None,
        **kwargs: Any,
    ) -> Any:
        response = await self._send(method, suffix, again=again, delays=delays, **kwargs)
        if response.status_code >= 400:
            raise InternalApiError(response.status_code, response.text[:400])
        return response.json() if response.content else None

    async def _send(
        self,
        method: str,
        suffix: str,
        *,
        again: bool,
        delays: Sequence[float] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """One call, tried again after each of `delays` (`retry_delays` when `again` says it can be repeated)
        while the API answers 5xx or cannot be reached. The last answer is returned, the last error raised."""
        pauses = delays if delays is not None else (self.retry_delays if again else ())
        schedule: list[float | None] = [*pauses, None]
        for delay in schedule:
            try:
                response = await self._client.request(method, self._url(suffix), **kwargs)
            except httpx.TransportError:
                if delay is None:
                    raise
            else:
                if response.status_code < 500 or delay is None:
                    return response
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover - the last delay is None

    async def _every_page(self, suffix: str) -> list[dict[str, Any]]:
        """A list route read to its end (ADR 0206): the runner needs the whole set, so it follows
        `meta.next_cursor` page after page. A bare array (an API from before the paging) is the whole set."""
        items: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {"limit": _PAGE_LIMIT}
            if cursor:
                params["cursor"] = cursor
            body = await self._request("GET", suffix, again=True, params=params)
            if isinstance(body, list):
                return [dict(item) for item in body]
            items.extend(body.get("items", []) if body else [])
            meta = (body or {}).get("meta") or {}
            cursor = meta.get("next_cursor") if meta.get("has_more") else None
            if not cursor:
                return items

    async def fetch_input(self) -> StageInput:
        return StageInput.model_validate(await self._request("GET", "/input", again=True))

    async def post_events(self, events: list[dict[str, Any]]) -> int:
        """The ACP log in batches; the API deduplicates by `seq`, so a replay has no effect."""
        if not events:
            return 0
        async with self._event_lock:
            payload = await self._request("POST", "/events", json={"events": events})
        return int((payload or {}).get("accepted", 0))

    async def post_result(self, result: StageResult) -> dict[str, Any]:
        """The step's result, tried again over the delivery schedule: the API records the first one and
        answers `already_recorded` to every other (ADR 0142), so a repeat has no second effect."""
        return dict(
            await self._request(
                "POST",
                "/result",
                delays=self.delivery_retry_delays,
                json=result.model_dump(mode="json", by_alias=True),
            )
        )

    async def report_finding(self, finding: Finding) -> dict[str, Any]:
        return dict(await self._request("POST", "/findings", json=finding.model_dump(mode="json")))

    async def request_scope_change(self, paths: list[str], justification: str) -> dict[str, Any]:
        decision = dict(
            await self._request(
                "POST", "/scope-change", json={"paths": paths, "justification": justification}
            )
        )
        if decision.get("decision") == "granted":
            self._scope_granted([*decision.get("allowed_paths", []), *paths])
        return decision

    async def request_capability(
        self, kind: str, name: str, reason: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"kind": kind, "name": name, "reason": reason}
        if arguments is not None:
            body["arguments"] = arguments
        decision = dict(await self._request("POST", "/capability", json=body))
        if kind == "scope" and decision.get("decision") == "granted":
            self._scope_granted([name])
        return decision

    async def ask_human(
        self,
        text: str,
        options: list[str] | None = None,
        *,
        recommended: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"text": text, "options": options or []}
        if recommended is not None:
            body |= {"recommended": recommended, "reason": reason}
        return dict(await self._request("POST", "/question", json=body))

    async def fetch_tools(self) -> list[dict[str, Any]]:
        """The catalogue tools THIS run may call, in MCP format."""
        payload = await self._request("GET", "/tools", again=True)
        tools = (payload or {}).get("tools", [])
        return [dict(t) for t in tools]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Calls a catalogue tool. The provider's key stays on the platform side."""
        return dict(await self._request("POST", f"/tools/{name}", json=arguments))

    async def relay_tools(self) -> Relayed:
        """`getRunTools` as the API answers it, whatever its status: the tool bridge lists it whole."""
        return Relayed.of(await self._client.get(self._url("/tools")))

    async def relay_tool_call(
        self, name: str, arguments: bytes, *, script: str | None, within_s: float
    ) -> Relayed:
        """`callRunTool` from a script (ADR 0122 §4): origin `script`, the script's digest when known,
        and the API's answer as it came — a problem is an answer here, not an error. Raises
        `httpx.TimeoutException` past `within_s` seconds, `httpx.TransportError` when the API is
        unreachable."""
        headers = {"Content-Type": "application/json", TOOL_ORIGIN_HEADER: "script"}
        if script is not None:
            headers[SCRIPT_HEADER] = script
        response = await self._client.post(
            self._url(f"/tools/{quote(name, safe='')}"), content=arguments, headers=headers, timeout=within_s
        )
        return Relayed.of(response)

    async def fetch_context(self) -> ContextPack:
        return ContextPack.model_validate(await self._request("GET", "/context", again=True))

    async def fetch_skills(self) -> list[dict[str, Any]]:
        """The files of the skills the `StageInput` names (ADR 0033); their digest is checked."""
        return await self._every_page("/skills")

    async def fetch_inputs(self) -> list[dict[str, Any]]:
        """The declared inputs an earlier step produced (ADR 0049): name, filename, digest, size."""
        return await self._every_page("/inputs")

    async def fetch_input_content(self, name: str) -> bytes:
        """The bytes of a declared input; the caller checks them against the listed digest."""
        response = await self._send("GET", f"/inputs/{name}", again=True)
        if response.status_code >= 400:
            raise InternalApiError(response.status_code, response.text[:400])
        return response.content

    async def put_output(self, name: str, type_: str, data: bytes, digest: str) -> dict[str, Any]:
        """Hands a deliverable of `.tranibor/outputs/` to the platform, which hashes and stores it."""
        response = await self._client.put(
            self._url(f"/outputs/{name}"),
            params={"type": type_},
            content=data,
            headers={header("Digest"): digest, "Content-Type": "application/octet-stream"},
        )
        if response.status_code >= 400:
            raise InternalApiError(response.status_code, response.text[:400])
        return dict(response.json())

    async def fetch_knowledge(self) -> list[dict[str, Any]]:
        """The pinned documents of the run's `files` knowledge bases (ADR 0051); the digest is checked."""
        return await self._every_page("/knowledge")

    async def search_knowledge(
        self, query: str, k: int = 5, knowledge_base: str | None = None
    ) -> dict[str, Any]:
        """Hybrid search of the run's `index` knowledge bases (ADR 0051): citations and the mode."""
        return dict(
            await self._request(
                "POST",
                "/knowledge/search",
                json={"query": query, "k": k, "knowledge_base": knowledge_base},
            )
        )

    async def read_knowledge(
        self, knowledge_base: str, document_id: str, section: str | None = None
    ) -> dict[str, Any]:
        """One document of the run's `index` knowledge bases, whole or one section (ADR 0051 decision 33)."""
        return dict(
            await self._request(
                "POST",
                "/knowledge/read",
                json={"knowledge_base": knowledge_base, "document_id": document_id, "section": section},
            )
        )

    async def search_memory(self, query: str, k: int = 5, memory: str | None = None) -> list[dict[str, Any]]:
        """Search the memories the run reads (S40-11): hits, each with the label of its memory."""
        return list(
            await self._request("POST", "/memory/search", json={"query": query, "k": k, "memory": memory})
            or []
        )

    async def fetch_ticket(self) -> dict[str, Any]:
        return dict(await self._request("GET", "/ticket", again=True))

    async def fetch_git_token(self) -> str | None:
        """The run's git token (S22-07): its repository only, one hour; `None` without App or off GitHub."""
        payload = await self._request("POST", "/git-token", again=True)
        token = (payload or {}).get("token")
        return str(token) if token else None

    async def fetch_git_grants(self) -> list[GitGrant]:
        """The run's git tokens for a scope of several repositories (ADR 0275 §8): `grants[]` of the same
        answer, one token per owner, opening that owner's repositories of the scope; empty when the API
        mints none (no App, off GitHub, an API from before the field)."""
        payload = await self._request("POST", "/git-token", again=True)
        return [
            GitGrant(
                owner=str(grant["owner"]),
                repositories=tuple(str(name) for name in grant.get("repositories") or ()),
                token=str(grant["token"]),
            )
            for grant in (payload or {}).get("grants") or []
            if isinstance(grant, dict) and grant.get("owner") and grant.get("token")
        ]

    async def fetch_egress_token(self) -> str:
        """The run's egress token (ADR 0115): what the proxy variables carry, so that the agent,
        which inherits them, never holds the run token."""
        payload = await self._request("POST", "/egress-token", again=True)
        return str((payload or {})["token"])

    async def fetch_action(self, action: str) -> dict[str, Any]:
        """An action this run proposed, and what became of it; another run's is a 404 (ADR 0251 §2)."""
        from urllib.parse import quote

        payload = await self._request("GET", f"/actions/{quote(action, safe='')}", again=True)
        return dict(payload or {})

    async def fetch_ci_logs(self, tail: int = 500) -> str:
        payload = await self._request("GET", "/ci-logs", again=True, params={"tail": tail})
        return str((payload or {}).get("logs", ""))
