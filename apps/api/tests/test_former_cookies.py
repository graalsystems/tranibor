"""ADR 0226 (R7): the cookies are `tranibor_*`. The former `choregos_*` names were read for the window
(0.30.x to 0.33.x) and are not since 0.34.0: a browser that still holds only the former session is signed
out, and nothing sets or clears a former cookie any more."""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient
from starlette.types import ASGIApp
from tranibor_api.config import get_settings


async def test_the_session_cookie_is_tranibor_session_by_default(client: AsyncClient, admin: str) -> None:
    assert get_settings().session_cookie == "tranibor_session"
    assert client.cookies.get("tranibor_session")
    assert not client.cookies.get("choregos_session"), "the former name is never set"


async def test_a_session_held_under_the_former_name_alone_no_longer_signs_in(
    client: AsyncClient, app: ASGIApp, admin: str
) -> None:
    value = client.cookies.get("tranibor_session")
    assert value
    browser = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    me = await browser.get("/api/v1/me", headers={"cookie": f"choregos_session={value}"})
    assert me.status_code == 401, me.text
    assert not [c for c in me.headers.get_list("set-cookie") if c.startswith("choregos_")], (
        "the former cookie is neither moved nor cleared any more"
    )
    # The same value under the new name is the session.
    again = await browser.get("/api/v1/me", headers={"cookie": f"tranibor_session={value}"})
    assert again.status_code == 200 and again.json()["email"] == admin
