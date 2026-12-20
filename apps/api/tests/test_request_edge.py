"""The API's edge: cookie mutations from another origin, CORS, and the client's request id (S47-03)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from starlette.requests import Request
from tranibor_api import errors
from tranibor_api.config import reset_settings_cache
from tranibor_api.db.models import ApiToken, UserSession
from tranibor_api.db.session import session_scope
from tranibor_api.former_cookies import SESSION
from tranibor_api.main import create_app
from tranibor_core import utcnow

pytestmark = pytest.mark.asyncio

TOKENS = "/api/v1/me/tokens"
CONSOLE = "http://localhost:3000"


async def _token_count() -> int:
    async with session_scope() as db:
        return int((await db.execute(select(func.count()).select_from(ApiToken))).scalar_one())


async def test_a_foreign_origin_cannot_use_the_session_cookie(client: AsyncClient, admin: str) -> None:
    before = await _token_count()
    for origin in ("https://evil.example", "null"):
        refused = await client.post(TOKENS, json={"name": "x"}, headers={"Origin": origin})
        assert refused.status_code == 403, origin
        assert refused.headers["content-type"].startswith("application/problem+json")
        assert refused.json()["status"] == 403
    assert await _token_count() == before


async def test_a_cross_site_request_without_origin_is_refused(client: AsyncClient, admin: str) -> None:
    for site in ("cross-site", "same-site"):
        refused = await client.post(TOKENS, json={"name": "x"}, headers={"Sec-Fetch-Site": site})
        assert refused.status_code == 403, site


async def test_the_console_origin_the_cli_and_bearer_tokens_pass(client: AsyncClient, admin: str) -> None:
    console = await client.post(TOKENS, json={"name": "x"}, headers={"Origin": "http://localhost:3000"})
    assert console.status_code == 201, console.text
    cli = await client.post(TOKENS, json={"name": "y"})
    assert cli.status_code == 201, cli.text
    bearer = cli.json()["token"]
    assert bearer.startswith("chg_")
    # The cookies stay on the client: the Bearer header alone must exempt the request.
    assert client.cookies
    api = await client.post(
        TOKENS,
        json={"name": "z"},
        headers={"Authorization": f"Bearer {bearer}", "Origin": "https://evil.example"},
    )
    assert api.status_code == 201, api.text


async def test_cors_wildcard_stops_the_start(app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_CORS_ORIGINS", "*")
    reset_settings_cache()
    with pytest.raises(RuntimeError, match="TRANIBOR_CORS_ORIGINS"):
        create_app()


async def test_an_oversized_or_odd_request_id_is_replaced(client: AsyncClient) -> None:
    for odd in ("a" * 5000, "x y<z>"):
        answer = await client.get("/healthz", headers={"X-Request-Id": odd})
        got = answer.headers["x-request-id"]
        assert got != odd
        assert 0 < len(got) <= 64
    kept = await client.get("/healthz", headers={"X-Request-Id": "req-du-front-42"})
    assert kept.headers["x-request-id"] == "req-du-front-42"


async def test_the_correlation_id_never_reflects_a_raw_header() -> None:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-request-id", b"a" * 100)],
        "query_string": b"",
    }
    got = errors.correlation_id(Request(scope))
    assert len(got) == 16
    assert int(got, 16) >= 0


async def test_only_a_bearer_header_exempts_the_cookie(client: AsyncClient, admin: str) -> None:
    before = await _token_count()
    for authorization in ("Basic Zm9vOmJhcg==", ""):
        refused = await client.post(
            TOKENS,
            json={"name": "x"},
            headers={"Authorization": authorization, "Origin": "https://evil.example"},
        )
        assert refused.status_code == 403, authorization
    assert await _token_count() == before


async def test_safe_methods_are_not_guarded(client: AsyncClient, admin: str) -> None:
    answer = await client.get(TOKENS, headers={"Origin": "https://evil.example"})
    assert answer.status_code == 200, answer.text


async def test_origins_are_compared_normalised(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for public_url, origin in (
        ("https://app.example.com:443", "https://app.example.com"),
        ("https://App.Example.com", "https://app.example.com"),
        ("http://app.example.com:80", "http://app.example.com"),
        ("https://app.example.com", "HTTPS://APP.EXAMPLE.COM:443"),
    ):
        monkeypatch.setenv("TRANIBOR_PUBLIC_URL", public_url)
        reset_settings_cache()
        ok = await client.post(TOKENS, json={"name": "x"}, headers={"Origin": origin})
        assert ok.status_code == 201, (public_url, origin, ok.text)
    other_port = await client.post(
        TOKENS, json={"name": "x"}, headers={"Origin": "https://app.example.com:8443"}
    )
    assert other_port.status_code == 403
    reset_settings_cache()


async def test_an_empty_origin_falls_back_to_sec_fetch_site(client: AsyncClient, admin: str) -> None:
    refused = await client.post(
        TOKENS, json={"name": "x"}, headers={"Origin": "", "Sec-Fetch-Site": "cross-site"}
    )
    assert refused.status_code == 403
    passed = await client.post(TOKENS, json={"name": "y"}, headers={"Origin": ""})
    assert passed.status_code == 201, passed.text


async def test_sec_fetch_site_is_case_insensitive(client: AsyncClient, admin: str) -> None:
    refused = await client.post(TOKENS, json={"name": "x"}, headers={"Sec-Fetch-Site": "CROSS-SITE"})
    assert refused.status_code == 403


PRERENDER = "prefetch;prerender"
ME = "/api/v1/me"


@pytest.mark.parametrize("site", ["cross-site", "same-site", "CROSS-SITE", "new-in-2030", ""])
@pytest.mark.parametrize(
    "purpose",
    ["prefetch", PRERENDER, "Prefetch ; prerender", "prefetch;anonymous-client-ip", "other, prefetch"],
)
async def test_what_a_browser_fetches_in_advance_for_another_page_is_refused(
    client: AsyncClient, admin: str, purpose: str, site: str
) -> None:
    """`<link rel="prerender">` on any page, a model's included, makes Chromium send this GET with the cookie
    (#3139). `same-site` is what the host of the pages is to the console. The answer is kept by nobody:
    Chromium would serve it to the person who then opens the address."""
    headers = {"Sec-Purpose": purpose, "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    refused = await client.get(ME, headers=headers | {"Sec-Fetch-Site": site})
    assert refused.status_code == 403, refused.text
    assert refused.headers["content-type"].startswith("application/problem+json")
    assert refused.headers["cache-control"] == "no-store"
    assert (await client.head(ME, headers=headers | {"Sec-Fetch-Site": site})).status_code == 403


async def test_a_refused_prefetch_reaches_no_route_and_does_not_use_the_session(
    app: Any, client: AsyncClient, admin: str
) -> None:
    """Refused before a route is looked for (an unknown one is a 403 too), and before the session is read:
    the moment it was last seen does not move. The same request without `Sec-Purpose` moves it."""
    before = utcnow() - timedelta(minutes=10)
    async with session_scope(orgs="*") as db:
        await db.execute(update(UserSession).values(last_seen_at=before))

    async def last_seen() -> datetime:
        async with session_scope(orgs="*") as db:
            (moment,) = (await db.execute(select(UserSession.last_seen_at))).scalars()
        assert moment is not None
        return moment.replace(tzinfo=UTC)

    from_a_page = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    ahead = from_a_page | {"Sec-Purpose": PRERENDER}
    for path in (ME, TOKENS, "/api/v1/nothing-here", "/mcp", "/api/v1/auth/login"):
        assert (await client.get(path, headers=ahead)).status_code == 403, path
    assert await last_seen() == before
    assert (await client.get(ME, headers=from_a_page)).status_code == 200
    assert await last_seen() > before


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}, id="a link elsewhere"),
        pytest.param({"Sec-Fetch-Site": "same-site"}, id="a sibling's ordinary request"),
        pytest.param(
            {"Sec-Purpose": PRERENDER, "Sec-Fetch-Site": "same-origin"}, id="the console, in advance"
        ),
        pytest.param({"Sec-Purpose": "prefetch", "Sec-Fetch-Site": "none"}, id="the address bar, in advance"),
        pytest.param({"Sec-Purpose": "prefetching", "Sec-Fetch-Site": "cross-site"}, id="another token"),
        pytest.param({"Sec-Purpose": "x;prefetch", "Sec-Fetch-Site": "cross-site"}, id="only a parameter"),
        pytest.param({"Sec-Purpose": "", "Sec-Fetch-Site": "cross-site"}, id="an empty purpose"),
        pytest.param({}, id="a CLI"),
        pytest.param(
            {"Sec-Purpose": PRERENDER, "Referer": f"{CONSOLE}/ask"}, id="the console over plain http"
        ),
    ],
)
async def test_what_must_still_pass_the_guard_of_a_prefetch(
    client: AsyncClient, admin: str, headers: dict[str, str]
) -> None:
    answer = await client.get(ME, headers=headers)
    assert answer.status_code == 200, answer.text


async def test_a_prefetch_without_the_cookie_or_with_a_bearer_passes(
    app: Any, client: AsyncClient, admin: str
) -> None:
    """The guard protects the cookie: what does not use it is answered as any other request."""
    ahead = {"Sec-Purpose": PRERENDER, "Sec-Fetch-Site": "cross-site"}
    bearer = (await client.post(TOKENS, json={"name": "cli"})).json()["token"]
    with_both = await client.get(ME, headers=ahead | {"Authorization": f"Bearer {bearer}"})
    assert with_both.status_code == 200, with_both.text
    assert (await client.get(ME, headers=ahead | {"Authorization": "Basic Zm9vOmJhcg=="})).status_code == 403
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as nobody:
        assert (await nobody.get("/api/v1/edition", headers=ahead)).status_code == 200
        assert (await nobody.get(ME, headers=ahead)).status_code == 401


async def test_a_former_cookie_is_a_session_cookie_for_a_prefetch(
    app: Any, client: AsyncClient, admin: str
) -> None:
    """A cookie under its former name is read under its new one (ADR 0226): the guard sees it."""
    former = f"{SESSION.former}={client.cookies['tranibor_session']}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as browser:
        ahead = {"Cookie": former, "Sec-Purpose": PRERENDER, "Sec-Fetch-Site": "cross-site"}
        assert (await browser.get(ME, headers=ahead)).status_code == 403
        assert (await browser.get(ME, headers={"Cookie": former})).status_code == 200


async def test_over_plain_http_the_referer_says_whose_prefetch_it_is(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `Sec-Fetch-Site` there: a console opened in advance names itself, or the organisation's own
    verified host the request was made for (ADR 0175); a page cannot name it."""
    from tranibor_api import origin_guard

    async def verified(host: str) -> Any:
        return object() if host == "ai.northwind.example" else None

    monkeypatch.setattr(origin_guard, "verified_host_cached", verified)
    for referer, host, status in (
        (f"{CONSOLE}/ask?q=1", "test", 200),
        ("http://ai.northwind.example/ask", "ai.northwind.example", 200),
        ("http://ai.northwind.example/ask", "test", 403),
        ("http://pages.example.net/", "test", 403),
        ("http://localhost:3000.evil.example/", "test", 403),
        ("null", "test", 403),
        ("", "test", 403),
    ):
        headers = {"Sec-Purpose": "prefetch", "Referer": referer, "X-Forwarded-Host": host}
        assert (await client.get(ME, headers=headers)).status_code == status, (referer, host)
    # A `Referer` does not vouch for a request whose `Sec-Fetch-Site` says another page made it.
    lying = {"Sec-Purpose": "prefetch", "Referer": CONSOLE, "Sec-Fetch-Site": "same-site"}
    assert (await client.get(ME, headers=lying)).status_code == 403


async def _preflight(client: AsyncClient, method: str, headers: str) -> int:
    answer = await client.options(
        "/healthz",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )
    return answer.status_code


async def test_the_preflight_allows_only_listed_headers_and_methods(client: AsyncClient) -> None:
    assert await _preflight(client, "POST", "content-type") == 200
    # A section's upload names its file (S95-21): a console on another origin may send the header.
    assert await _preflight(client, "POST", "content-type,x-file-name") == 200
    assert await _preflight(client, "POST", "x-evil") == 400
    assert await _preflight(client, "TRACE", "content-type") == 400


async def test_the_console_origin_can_read_the_request_id(client: AsyncClient) -> None:
    answer = await client.get("/healthz", headers={"Origin": "http://localhost:3000"})
    assert "x-request-id" in answer.headers["access-control-expose-headers"].lower()


async def test_the_correlation_id_prefers_the_one_the_logging_middleware_set() -> None:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-request-id", b"from-the-header")],
        "query_string": b"",
        "state": {"request_id": "from-the-middleware"},
    }
    assert errors.correlation_id(Request(scope)) == "from-the-middleware"
