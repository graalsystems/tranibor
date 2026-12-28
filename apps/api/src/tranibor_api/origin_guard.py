# SPDX-License-Identifier: Apache-2.0
"""Refuse a change made with the console's session cookie from another origin, and any request a browser makes
in advance for another one.

Threat: the session cookie is `SameSite=Lax`, which stops a page on another *site* but not a page on a
sibling subdomain (same site, other origin). Such a page can submit a form or a `fetch` to the API and
the browser attaches the cookie. The cookie branch of `deps.current_principal` has no Origin check.

Rule: a request that is not a safe method, carries the session cookie and no `Authorization: Bearer`
header must come from the console's origin (or a listed CORS origin). A browser always sends `Origin` on
such a request, or `Sec-Fetch-Site` when it omits it (an empty `Origin` counts as omitted); an `Origin`
of `null` is refused. Origins are compared normalised (lower-case, default port dropped). A request with
neither header (a CLI) passes, and so does every request without the session cookie (webhooks, bearer
tokens). Any other `Authorization` scheme does not exempt: the cookie still authenticates it.

A second rule covers every method (S95-15, #3139). `<link rel="prerender">` makes Chromium fetch an address
in advance, as a top-level navigation: `SameSite=Lax` lets it carry the cookie, and no content policy of the
page that wrote it stops it. A page a model wrote can send it from its frame (ADR 0301), and so can any site.
So a request with the session cookie whose `Sec-Purpose` says `prefetch` must be announced by
`Sec-Fetch-Site` as `same-origin` (the console's own: opened in advance from the address bar, it calls the API
that way) or `none` (the address bar's). `same-site` is refused: the console calls the API on its own origin
only, and the host of the pages is its sibling. Over plain http a browser sends no `Sec-Fetch-Site`, so the
`Referer` must be a console's. A page can forge none of the three. Out of reach: a speculation rule of a
sibling site is announced `none` too. A model's page has no such rule, its policy stops them.

A host an organisation owns (ADR 0175) is an origin of the console too, at runtime, without listing it:
the `Origin` must be that host's own (same scheme as the console's, no port), the host must be one the
tenant-host resolver says is VERIFIED (`tenant_host.verified_host_cached`, cached for seconds), and it must
be the host this very request was made for (`X-Forwarded-Host`, else `Host`). The last condition keeps a
page on one verified host from acting on another's cookie when two of them share a registrable domain.
An unverified host, a claimed-but-unproved one and any sibling sub-domain stay refused.

An app's cookie (`tranibor_app`, ADR 0392) is a session cookie like the console's, under both rules: an app is
served by the console's origin, or by the organisation's own host.

A personal installation (ADR 0242 §5) has a session cookie per door, and the rule holds for both: the loopback
door's `tranibor_session` and the relay door's `__Host-tranibor_session`. The console's loopback address
(`TRANIBOR_LOOPBACK_URL`) is an origin of the console beside the public one, the relay's.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

from .config import Settings, get_settings
from .doors import APP_COOKIE, session_cookie_names
from .errors import PROBLEM_JSON
from .tenant_host import normalise_host, request_host, verified_host_cached

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_FOREIGN_FETCH_SITES = frozenset({"cross-site", "same-site"})
#: Who may ask for an address in advance with the session cookie: the console itself, and the address bar.
_OWN_FETCH_SITES = frozenset({"same-origin", "none"})


def origin_of(url: str) -> str:
    """`scheme://host[:port]`, lower-cased, without the scheme's default port (`:443` https, `:80` http)."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme  # urlsplit lower-cases the scheme and `hostname`
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None or (scheme, port) in {("https", 443), ("http", 80)}:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def allowed_origins(settings: Settings) -> set[str]:
    """The console's, the API's, every `TRANIBOR_CORS_ORIGINS` origin and the console's loopback address."""
    loopback = [settings.loopback_url] if settings.loopback_url.strip() else []
    return {
        origin_of(settings.public_url),
        origin_of(settings.api_url),
        *map(origin_of, settings.cors_list),
        *map(origin_of, loopback),
    }


def origin_allowed(origin: str | None, settings: Settings) -> bool:
    """No `Origin` (a CLI, a server) passes; a browser's must be the console's, the API's, or CORS's."""
    if not origin:
        return True
    return origin_of(origin) in allowed_origins(settings)


async def tenant_origin_allowed(origin: str, request: Request, settings: Settings) -> bool:
    """`origin` is the verified tenant host this request was made for (ADR 0175)."""
    parts = urlsplit(origin.strip())
    try:
        port = parts.port
    except ValueError:
        return False
    if port is not None or parts.scheme != urlsplit(settings.public_url).scheme:
        return False
    host = normalise_host(parts.hostname)
    if host is None or host != request_host(request.headers):
        return False
    return await verified_host_cached(host) is not None


async def _is_a_console(origin: str, request: Request, settings: Settings) -> bool:
    """A change may come from `origin`, a browser's `Origin` that was sent (neither empty nor `null`)."""
    return origin not in {"", "null"} and (
        origin_allowed(origin, settings) or await tenant_origin_allowed(origin, request, settings)
    )


async def console_of(request: Request, settings: Settings) -> str:
    """The origin of the console this request was made from: its `Origin` when the guard below lets a change
    come from it (the console's, or an organisation's own verified host, ADR 0175), else the instance's."""
    origin = request.headers.get("origin", "").strip()
    return origin_of(origin if await _is_a_console(origin, request, settings) else settings.public_url)


def made_in_advance(headers: Headers) -> bool:
    """Whether a browser says it makes this request before anybody asked for it. `Sec-Purpose` is a list of
    tokens with parameters: `prefetch`, `prefetch;prerender`."""
    purposes = ",".join(headers.getlist("sec-purpose")).lower().split(",")
    return any(purpose.partition(";")[0].strip() == "prefetch" for purpose in purposes)


async def _is_the_consoles_own(request: Request, settings: Settings) -> bool:
    """A request made in advance comes from the console itself, or from the address bar."""
    if site := request.headers.get("sec-fetch-site", "").strip():
        return site in _OWN_FETCH_SITES
    referer = request.headers.get("referer", "").strip()
    return bool(referer) and await _is_a_console(origin_of(referer), request, settings)


def _refusal(request: Request, detail: str, **headers: str) -> JSONResponse:
    return JSONResponse(
        {
            "type": "about:blank",
            "title": "Forbidden",
            "status": status.HTTP_403_FORBIDDEN,
            "detail": f"cross-origin request refused: {detail}",
            "instance": request.url.path,
        },
        status_code=status.HTTP_403_FORBIDDEN,
        media_type=PROBLEM_JSON,
        headers=headers,
    )


def check_cors_origins(settings: Settings) -> None:
    if "*" in settings.cors_list:
        raise RuntimeError(
            "TRANIBOR_CORS_ORIGINS lists `*`: with credentials, any origin would be reflected; "
            "list the console origin(s)"
        )


def install_origin_guard(app: FastAPI) -> None:
    @app.middleware("http")
    async def origin_guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        settings = get_settings()
        # Only a bearer token exempts the request: `deps.current_principal` falls back to the cookie for
        # any other `Authorization` value.
        bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        cookie = any(name in request.cookies for name in (*session_cookie_names(settings), APP_COOKIE))
        ahead = cookie and not bearer and made_in_advance(request.headers)
        if ahead and not await _is_the_consoles_own(request, settings):
            # Chromium serves what it fetched in advance for some minutes: the refusal must not be what the
            # person gets when they open the address themselves.
            return _refusal(
                request,
                "what a browser fetches in advance with the session cookie must be for the console",
                **{"Cache-Control": "no-store"},
            )
        if request.method not in SAFE_METHODS and cookie and not bearer:
            origin = request.headers.get("origin", "").strip()
            if origin:
                refused = not await _is_a_console(origin, request, settings)
            else:
                refused = request.headers.get("sec-fetch-site", "").lower() in _FOREIGN_FETCH_SITES
            if refused:
                return _refusal(
                    request, "a change made with the session cookie must come from the console origin"
                )
        return await call_next(request)
