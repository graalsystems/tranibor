"""The session and OIDC cookies are `Secure` whenever the deployment is served over HTTPS.

A dev tenant behind a TLS-terminating ingress (`https://agentic.dev.example.com`) has
`env=dev`: the cookies used to be `Secure` in staging/prod only, so its session cookie would have
travelled in clear on any http hop. The URL says what the transport is, the environment does not.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from .conftest import login


def _flags(response_headers: list[str], name: str) -> str:
    lines = [h for h in response_headers if h.startswith(f"{name}=")]
    assert len(lines) == 1, f"expected one Set-Cookie for {name}, got {response_headers}"
    return lines[0].lower()


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    from tranibor_api.config import reset_settings_cache

    for key, value in env.items():
        monkeypatch.setenv(f"TRANIBOR_{key.upper()}", value)
    reset_settings_cache()


@pytest.mark.parametrize(
    ("env", "public_url", "api_url", "secure"),
    [
        ("dev", "http://localhost:3000", "http://localhost:8000", False),
        ("dev", "https://agentic.dev.example.test", "https://agentic.dev.example.test", True),
        ("dev", "http://front.test", "HTTPS://api.example.test", True),
        ("dev", "https://front.example.test", "http://api.test", True),
        ("staging", "http://front.test", "http://api.test", True),
        ("prod", "http://front.test", "http://api.test", True),
    ],
)
def test_cookies_secure_follows_the_url_and_the_environment(
    monkeypatch: pytest.MonkeyPatch, env: str, public_url: str, api_url: str, secure: bool
) -> None:
    from tranibor_api.config import Settings

    settings_obj = Settings(env=env, public_url=public_url, api_url=api_url, dev_login_enabled=False)  # type: ignore[arg-type]
    assert settings_obj.cookies_secure is secure


async def test_over_https_in_dev_both_cookies_are_secure(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(
        monkeypatch,
        public_url="https://agentic.dev.example.test",
        api_url="https://agentic.dev.example.test",
    )
    # a browser returns a Secure cookie over https only
    client.base_url = "https://agentic.dev.example.test"
    start = await client.get("/api/v1/auth/login", params={"as": "admin@northwind.dev"})
    assert start.status_code == 307, start.text
    assert "secure" in _flags(start.headers.get_list("set-cookie"), "tranibor_oidc")
    end = await client.get(start.headers["location"])
    assert end.status_code == 307, end.text
    assert "secure" in _flags(end.headers.get_list("set-cookie"), "tranibor_session")


async def test_over_http_in_dev_cookies_stay_usable_on_a_bench(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(monkeypatch, public_url="http://localhost:3000", api_url="http://localhost:8000")
    start = await client.get("/api/v1/auth/login", params={"as": "admin@northwind.dev"})
    assert "secure" not in _flags(start.headers.get_list("set-cookie"), "tranibor_oidc")
    end = await client.get(start.headers["location"])
    assert "secure" not in _flags(end.headers.get_list("set-cookie"), "tranibor_session")
    await login(client, "admin@northwind.dev")


async def test_no_cookie_of_a_sign_in_or_a_sign_out_names_a_domain(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cookie without a `Domain` is its host's alone: the content host, a sibling where a page written by a
    model is served from, never receives the session (ADR 0301 point 3). The source is read as a whole by
    `tests/architecture/test_no_cookie_has_a_domain.py`; here, what a browser is told."""
    from tranibor_api.former_cookies import SESSION

    _settings(
        monkeypatch,
        public_url="https://app.example.com",
        api_url="https://app.example.com",
        content_origin="https://content.example.com",
    )
    client.base_url = "https://app.example.com"
    start = await client.get("/api/v1/auth/login", params={"as": "admin@northwind.dev"})
    end = await client.get(start.headers["location"])
    session = _flags(end.headers.get_list("set-cookie"), "tranibor_session")
    # A cookie under the former name is moved and cleared by hand (`former_cookies.py`).
    moved = await client.get("/api/v1/edition", headers={"Cookie": f"{SESSION.former}=x"})
    out = await client.post("/api/v1/auth/logout", headers={"Origin": "https://app.example.com"})
    assert out.status_code < 400, out.text
    said = [c for r in (start, end, moved, out) for c in r.headers.get_list("set-cookie")]
    assert len(said) >= 5, said
    assert "samesite=lax" in session and "httponly" in session
    assert not [cookie for cookie in said if "domain" in cookie.lower()]
