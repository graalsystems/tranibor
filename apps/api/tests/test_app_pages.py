"""A partner's own page is served as strictly as a stranger's (ADR 0391, ADR 0392 §10, S112-40).

The page is the fixture `field-desk`'s, kept in the database under the digest the installation pins, as an
install keeps it, and read back by the platform's own reader. `TRANIBOR_TEST_SUITE_ON_POSTGRES` runs all of
it on PostgreSQL, under the wall."""

from __future__ import annotations

import itertools
import re
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import delete, select
from tranibor_core import page_policy
from tranibor_core.plugins.apps import read_page

from .conftest import without_postgres
from .kits.app_people import a_customer, a_person, a_session
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"
CONTENT = "pages.example.net"
ORIGIN = f"https://{CONTENT}"
CONSOLE = "http://localhost:3000"
SCREEN = "new-quote"
PAGE_PATH = "apps/field-desk/new-quote.html"
PAGE = (FIXTURE / PAGE_PATH).read_bytes()
#: The one digest of the fixture's one script, as the platform's reader takes it.
DIGESTS = read_page(FIXTURE, PAGE_PATH).inline_scripts
FRAME = {"Host": CONTENT, "Sec-Fetch-Dest": "iframe"}
SHIPPED = ("plugin.yaml", "apps/field-desk.yaml", "apps/field-desk/icon.png", PAGE_PATH)


_NUMBERS = itertools.count(1)


@dataclass
class Scene:
    """One customer of the app and the person who opens it."""

    org_id: str
    project_id: str
    installation_id: str
    app: str
    digest: str
    user_id: str
    headers: dict[str, str]

    def url(self, path: str = "") -> str:
        return f"/api/v1/me/apps/northwind/{self.app}{path}"


async def _set(model: Any, row_id: str, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(model, row_id)
        for name, value in values.items():
            setattr(row, name, value)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """A content host, and nothing kept from another test: files on disk, apps read, limits."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.rate_limit import RateLimiter
    from tranibor_api.services import plugin_files
    from tranibor_api.services.apps import pages

    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", ORIGIN)
    monkeypatch.setenv("TRANIBOR_PLUGIN_FILES_DIR", str(tmp_path / "plugin-files"))
    monkeypatch.setattr(pages, "ASKED", RateLimiter(30))
    monkeypatch.setattr(pages, "OPENED", RateLimiter(120))
    reset_settings_cache()
    plugin_files._apps.clear()
    yield
    plugin_files._apps.clear()
    reset_settings_cache()


async def _keep(scene: Scene, page: bytes = PAGE) -> None:
    """What an install keeps: the plugin's row and its files under the digest the installation pins."""
    from tranibor_api.db.models import OrgPlugin, OrgPluginFile
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    plugin_files._apps.clear()
    async with session_scope(orgs="*") as session:
        kept = (
            await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == scene.org_id))
        ).scalar_one_or_none()
        if kept is None:
            session.add(
                OrgPlugin(
                    org_id=scene.org_id,
                    name="field-desk",
                    source="test",
                    version="1.0.0",
                    digest=scene.digest,
                )
            )
        for path in SHIPPED:
            data = page if path == PAGE_PATH else (FIXTURE / path).read_bytes()
            session.add(OrgPluginFile(org_id=scene.org_id, digest=scene.digest, path=path, content=data))


async def _customer(slug: str = "acme", *, page: bytes = PAGE, role: str = "owner") -> Scene:
    """An installation that pins the fixture's app, a person with a grant and their app session."""
    from tranibor_api.db.models import AppGrant, AppInstallation
    from tranibor_api.db.session import session_scope

    digest = f"sha256:{next(_NUMBERS):064d}"
    customer = await a_customer(slug)
    await _set(
        AppInstallation,
        customer.installation_id,
        plugin="field-desk",
        app_name="field-desk",
        plugin_digest=digest,
    )
    user_id = await a_person(f"{slug}@example.org", customer)
    async with session_scope(orgs="*") as session:
        grant = (await session.execute(select(AppGrant).where(AppGrant.user_id == user_id))).scalar_one()
        grant.role = role
    _, value = await a_session(user_id, customer)
    scene = Scene(
        customer.org_id,
        customer.project_id,
        customer.installation_id,
        slug,
        digest,
        user_id,
        {"Authorization": f"Bearer cha_{value}"},
    )
    await _keep(scene, page)
    return scene


def _asked(scene: Scene, screen: str = SCREEN) -> str:
    return scene.url(f"/screens/{screen}/page")


async def _address(client: AsyncClient, scene: Scene, screen: str = SCREEN) -> str:
    answer = await client.post(_asked(scene, screen), headers=scene.headers)
    assert answer.status_code == 200, answer.text
    return str(answer.json()["url"])


async def _open(client: AsyncClient, url: str, part: str = "p", query: str = "") -> Response:
    token = urlsplit(url).path.rpartition("/")[2]
    return await client.get(f"/{part}/{token}{query}", headers=FRAME)


def _without_style(served: bytes) -> bytes:
    return re.sub(rb"<style>(?:@font-face|:root)[^<]*</style>", b"", served, count=1)


def _directives(policy: str) -> dict[str, str]:
    return {name: value for name, _, value in (part.strip().partition(" ") for part in policy.split(";"))}


async def _refused(client: AsyncClient) -> tuple[int, bytes, dict[str, str]]:
    answer = await _open(client, f"{ORIGIN}/s/nobody", "p")
    assert answer.status_code == 404
    return answer.status_code, answer.content, dict(answer.headers)


async def _closed(client: AsyncClient, url: str) -> None:
    """The shell and the page both give the host's one refusal."""
    expected = await _refused(client)
    for part in ("s", "p"):
        answer = await _open(client, url, part)
        assert (answer.status_code, answer.content, dict(answer.headers)) == expected, part


# ───────────────────────── the policy ─────────────────────────


async def test_the_policy_names_the_page_s_scripts_and_nothing_else(client: AsyncClient) -> None:
    scene = await _customer()
    served = await _open(client, await _address(client, scene))
    assert served.status_code == 200
    (digest,) = DIGESTS
    first, second = served.headers["content-security-policy"].split(", ")
    assert _directives(first) == {
        "sandbox": "allow-scripts",
        "default-src": "'none'",
        "script-src": f"{ORIGIN}/libs/app-1.0.0.js 'sha256-{digest}'",
        "style-src": "'unsafe-inline'",
        "img-src": "data: blob:",
        "media-src": "data: blob:",
        "font-src": f"data: {ORIGIN}/libs/",
        "connect-src": "'none'",
        "form-action": "'none'",
        "base-uri": "'none'",
        "frame-src": "'none'",
        "worker-src": "'none'",
        "object-src": "'none'",
        "webrtc": "'block'",
        "frame-ancestors": f"{ORIGIN} {CONSOLE}",
    }
    # A digest also allows any script whose `integrity` names it, wherever it comes from: the second policy
    # holds every address to the files the page names. Inline scripts still need their digest.
    assert second == f"script-src 'unsafe-inline' {ORIGIN}/libs/app-1.0.0.js"


def test_the_policy_differs_from_a_model_s_page_in_its_scripts_alone() -> None:
    from tranibor_api.content import headers

    model = headers.page_headers(ORIGIN, CONSOLE)
    app = page_policy.app_page_headers(ORIGIN, CONSOLE, DIGESTS, ["/libs/chart-4.6.3.min.js"])
    mine = app.pop("Content-Security-Policy").split(", ")
    theirs = model.pop("Content-Security-Policy")
    assert app == model and page_policy.DENIED_FEATURES == headers.DENIED_FEATURES
    first = _directives(mine[0])
    assert {name: value for name, value in first.items() if value != _directives(theirs)[name]} == {
        "script-src": f"{ORIGIN}/libs/chart-4.6.3.min.js 'sha256-{DIGESTS[0]}'"
    }
    assert first.keys() == _directives(theirs).keys()
    assert mine[1] == f"script-src 'unsafe-inline' {ORIGIN}/libs/chart-4.6.3.min.js"
    assert "unsafe-inline" not in first["script-src"] and "unsafe-hashes" not in str(mine)
    assert "allow-same-origin" not in mine[0]


def test_a_page_without_a_script_runs_none() -> None:
    policy = page_policy.app_page_headers(ORIGIN, CONSOLE, [], [])["Content-Security-Policy"]
    assert _directives(policy)["script-src"] == "'none'" and "unsafe-inline" not in _directives(policy)


@pytest.mark.parametrize(
    "bad",
    [
        {"content_origin": "https://a.test; script-src *"},
        {"console_origin": "https://a.test *"},
        {"script_digests": ["x' 'unsafe-inline"]},
        {"libraries": ["/libs/a.js https://evil.test"]},
        {"libraries": ["/libs/"]},
        {"libraries": ["/libs/theme/o/x.js"]},
        {"libraries": ["https://evil.test/a.js"]},
    ],
)
def test_nothing_else_is_written_in_a_policy(bad: dict[str, Any]) -> None:
    given: dict[str, Any] = {
        "content_origin": ORIGIN,
        "console_origin": CONSOLE,
        "script_digests": [],
        "libraries": [],
    }
    with pytest.raises(ValueError, match="a policy can name"):
        page_policy.app_page_headers(**(given | bad))


# ───────────────────────── the document ─────────────────────────


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"<!doctype html>\r\n<html lang=en>\r\n<head data-a='>'>", b"\r\n<title>t</title></head>"),
        (b"<!DOCTYPE html><HTML><HEAD>", b"</HEAD>"),
        (b"\xef\xbb\xbf<!-- <head> --><!doctype html><!--<head>--><head\n>", b"<body>"),
        (b"<!doctype html><html>", b"<body><script>var a='<head>'</script>"),
        (b"<!doctype html>", b"<header></header><head></head>"),
        (b"<!doctype html>", b"<script>document.write('<head>')</script>"),
        (b"", b"<p>hello</p>"),
        (b"", b"<script>1</script>"),
        (b"<head>", b"<meta charset=utf-8>"),
    ],
)
def test_the_style_stands_at_the_start_of_the_head(before: bytes, after: bytes) -> None:
    assert page_policy.with_style(before + after, b"<style></style>") == before + b"<style></style>" + after


def test_the_style_changes_no_script(tmp_path: Path) -> None:
    page = (
        b"<!doctype html>\r\n<html>\r\n<head>\r\n<script>\r\nvar a = '<head>';\r\n</script>\r\n"
        b"</head><body><script>\ra()\r</script></body></html>\r\n"
    )
    styled = page_policy.with_style(page, page_policy.page_style({"light": {"primary": "#000000"}}, "light"))
    (tmp_path / "a.html").write_bytes(page)
    (tmp_path / "b.html").write_bytes(styled)
    assert read_page(tmp_path, "b.html").inline_scripts == read_page(tmp_path, "a.html").inline_scripts
    assert _without_style(styled) == page


def test_a_hostile_prologue_is_read_at_once() -> None:
    started = time.monotonic()
    for page in (b"<!--" * 100_000, b"<html " + b'a="' * 100_000, b" " * 500_000 + b"<p>"):
        page_policy.with_style(page, b"<style></style>")
    assert time.monotonic() - started < 5


def test_no_value_of_a_theme_leaves_its_element() -> None:
    bad = "#000000;}</style><script>alert(1)</script>"
    style = page_policy.page_style(
        {
            "light": {"primary": bad, "background": "url(https://evil.test)", 'x:url("a")': "#000000"},
            "dark": {"primary": "#112233"},
        },
        "both of them",
        accent=bad,
        fonts={
            "Geist Variable": 'a.woff2")}</style>',
            "Evil": "a.woff2",
            "Geist Mono Variable": "../a.woff2",
        },
    )
    assert style == (
        b"<style>:root{color-scheme:light;}@media (prefers-color-scheme:dark)"
        b"{:root{color-scheme:dark;--g-primary:#112233;}}</style>"
    )


def test_the_text_on_the_partner_s_colour_is_the_one_that_reads() -> None:
    assert page_policy.text_on("#ffee00") == "#000000" and page_policy.text_on("#1a2a6c") == "#ffffff"


# ───────────────────────── the address and what it serves ─────────────────────────


async def test_the_fixture_s_page_is_served_at_the_pinned_version(client: AsyncClient) -> None:
    scene = await _customer()
    before = time.time()
    answer = await client.post(_asked(scene), headers=scene.headers)
    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert said.keys() == {"url", "expires_at", "library"} and said["library"] == "1.0.0"
    assert said["url"].startswith(f"{ORIGIN}/s/app.")
    expires = datetime.fromisoformat(said["expires_at"]).timestamp()
    assert before + 299 <= expires <= time.time() + 300
    shell = await _open(client, said["url"], "s")
    assert shell.status_code == 200 and 'sandbox="allow-scripts"' in shell.text
    assert f"frame-ancestors {CONSOLE}" in shell.headers["content-security-policy"]
    assert f"frame-src {ORIGIN}" in shell.headers["content-security-policy"]
    page = await _open(client, said["url"])
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert _without_style(page.content) == PAGE and b"<head><style>" in page.content.replace(b"\r\n", b"")
    assert b"@media (prefers-color-scheme:dark)" in page.content
    assert b'--g-font-sans:"Geist Variable"' in page.content


async def test_the_file_s_line_ends_and_the_customer_s_colour(client: AsyncClient) -> None:
    crlf = PAGE.replace(b"\n", b"\r\n")
    scene = await _customer(page=crlf)
    from tranibor_api.db.models import AppInstallation

    await _set(AppInstallation, scene.installation_id, look={"colour": "#ffee00"})
    page = await _open(client, await _address(client, scene), query="?mode=dark")
    assert _without_style(page.content) == crlf
    assert b"color-scheme:dark;" in page.content and b"prefers-color-scheme" not in page.content
    assert b"--g-primary:#ffee00;" in page.content and b"--g-primary-foreground:#000000;" in page.content
    assert f"'sha256-{DIGESTS[0]}'" in page.headers["content-security-policy"]


async def test_a_page_that_loads_no_library_is_given_no_version(client: AsyncClient) -> None:
    scene = await _customer(page=PAGE.replace(b'<script src="/libs/app-1.0.0.js"></script>', b""))
    answer = await client.post(_asked(scene), headers=scene.headers)
    assert (answer.status_code, answer.json()["library"]) == (200, ""), answer.text


async def test_a_page_that_asks_its_shell_is_given_the_version_of_its_library(client: AsyncClient) -> None:
    scene = await _customer()
    answer = await client.post(_asked(scene), headers=scene.headers)
    assert (answer.status_code, answer.json()["library"]) == (200, "1.0.0"), answer.text
    page = await _open(client, answer.json()["url"])
    assert f"{ORIGIN}/libs/app-1.0.0.js 'sha256-" in page.headers["content-security-policy"]


async def test_a_listed_library_is_named_and_another_refuses_the_page(client: AsyncClient) -> None:
    listed = PAGE.replace(b"<script>", b'<script src="/libs/chart-4.6.3.min.js"></script>\n  <script>')
    scene = await _customer(page=listed)
    url = await _address(client, scene)
    page = await _open(client, url)
    assert f"{ORIGIN}/libs/chart-4.6.3.min.js 'sha256-" in page.headers["content-security-policy"]
    for number, src in enumerate(
        ["/libs/nobody-1.0.0.js", "/libs/geist-latin-wght-5.3.0.woff2", "/libs/theme/a/b.js"]
    ):
        other = await _customer(
            f"other{number}",
            page=PAGE.replace(b"<script>", f'<script src="{src}"></script><script>'.encode()),
        )
        answer = await client.post(_asked(other), headers=other.headers)
        assert (answer.status_code, answer.json()["code"]) == (409, "pages_off"), answer.text
        assert src in answer.json()["detail"]


# ───────────────────────── 409, 404, 429 ─────────────────────────


@pytest.mark.parametrize("why", ["no_page", "setting", "no_origin"])
async def test_pages_off_says_why(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import Organization

    scene = await _customer()
    screen = "today" if why == "no_page" else SCREEN
    if why == "setting":
        await _set(Organization, scene.org_id, settings={"apps.pages": "off"})
    if why == "no_origin":
        monkeypatch.delenv("TRANIBOR_CONTENT_ORIGIN")
        reset_settings_cache()
    answer = await client.post(_asked(scene, screen), headers=scene.headers)
    assert (answer.status_code, answer.json()["code"]) == (409, "pages_off"), answer.text
    words = {"no_page": "no page", "setting": "turned off", "no_origin": "no host"}
    assert words[why] in answer.json()["detail"]


async def test_a_screen_the_role_does_not_open_and_another_customer_s_app(client: AsyncClient) -> None:
    mine = await _customer("mine", role="office")
    theirs = await _customer("theirs")
    reminders = await client.post(_asked(mine, "reminders"), headers=mine.headers)
    assert reminders.status_code == 404, reminders.text
    assert (await client.post(_asked(mine, "nothing"), headers=mine.headers)).status_code == 404
    assert (await client.post(_asked(theirs), headers=mine.headers)).status_code == 404


async def test_thirty_addresses_a_minute(client: AsyncClient) -> None:
    scene = await _customer()
    for _ in range(30):
        await _address(client, scene)
    answer = await client.post(_asked(scene), headers=scene.headers)
    assert answer.status_code == 429 and int(answer.headers["retry-after"]) > 0, answer.text


# ───────────────────────── what closes an address ─────────────────────────


@pytest.mark.parametrize("how", ["revoked", "expired", "idle", "row_gone"])
async def test_an_address_dies_with_the_session(client: AsyncClient, how: str) -> None:
    from tranibor_api.db.models import UserSession
    from tranibor_api.db.session import session_scope

    scene = await _customer()
    url = await _address(client, scene)
    assert (await _open(client, url)).status_code == 200
    past = datetime.now(UTC) - timedelta(seconds=5)
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(UserSession).where(UserSession.user_id == scene.user_id))
        ).scalar_one()
        if how == "row_gone":
            await session.delete(row)
        else:
            field = {"revoked": "revoked_at", "expired": "expires_at", "idle": "idle_expires_at"}[how]
            setattr(row, field, past)
    await _closed(client, url)


@pytest.mark.parametrize("how", ["ended", "role", "another_person"])
async def test_an_address_dies_with_the_grant(client: AsyncClient, how: str) -> None:
    from tranibor_api.db.models import AppGrant
    from tranibor_api.db.session import session_scope

    # `reminders` is the owner's alone: give it a page.
    scene = await _customer()
    url = await _address(client, scene)
    async with session_scope(orgs="*") as session:
        grant = (
            await session.execute(select(AppGrant).where(AppGrant.installation_id == scene.installation_id))
        ).scalar_one()
        if how == "ended":
            grant.ended_at = datetime.now(UTC)
        elif how == "role":
            grant.role = "nobody"
        else:
            await session.delete(grant)
    if how == "role":
        # A role the app does not declare opens the screens open to all, this one among them.
        assert (await _open(client, url)).status_code == 200
        from tranibor_api.services import plugin_files

        (files,) = plugin_files._apps.values()
        document = {**files.document}
        document["screens"] = [{**one, "roles": ["owner"]} for one in document["screens"]]
        key = next(iter(plugin_files._apps))
        plugin_files._apps[key] = replace(files, document=document)
    await _closed(client, url)


async def test_an_address_dies_after_a_rollout(client: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation

    scene = await _customer()
    url = await _address(client, scene)
    moved = replace(scene, digest="sha256:" + "f" * 64)
    await _keep(moved)
    await _set(AppInstallation, scene.installation_id, plugin_digest=moved.digest)
    await _closed(client, url)
    assert (await _open(client, await _address(client, scene))).status_code == 200


@pytest.mark.parametrize("how", ["suspended", "uninstalled", "pages_off", "plugin_gone", "origin_gone"])
async def test_an_address_dies_with_the_installation(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    from tranibor_api.db.models import AppInstallation, Organization, OrgPlugin
    from tranibor_api.db.session import session_scope

    scene = await _customer()
    url = await _address(client, scene)
    assert (await _open(client, url)).status_code == 200
    if how == "suspended":
        await _set(AppInstallation, scene.installation_id, suspended_at=datetime.now(UTC))
    elif how == "uninstalled":
        async with session_scope(orgs="*") as session:
            await session.execute(delete(AppInstallation).where(AppInstallation.id == scene.installation_id))
    elif how == "pages_off":
        await _set(Organization, scene.org_id, settings={"apps.pages": "off"})
    elif how == "plugin_gone":
        async with session_scope(orgs="*") as session:
            await session.execute(delete(OrgPlugin).where(OrgPlugin.org_id == scene.org_id))
    else:
        from tranibor_api.services.apps import pages

        monkeypatch.setattr(pages.tokens, "read_app_page", lambda *_: None)
    await _closed(client, url)


async def test_an_address_dies_after_five_minutes(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.content import tokens

    scene = await _customer()
    url = await _address(client, scene)
    now = time.time()
    monkeypatch.setattr(tokens.time, "time", lambda: now + 295)
    assert (await _open(client, url)).status_code == 200
    monkeypatch.setattr(tokens.time, "time", lambda: now + 301)
    await _closed(client, url)


async def test_a_console_session_with_a_grant_opens_the_page_until_it_signs_out(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    scene = await _customer()
    async with session_scope(orgs="*") as session:
        person = (await session.execute(select(User).where(User.email == admin))).scalar_one()
        session.add(
            AppGrant(
                org_id=scene.org_id, installation_id=scene.installation_id, user_id=person.id, role="owner"
            )
        )
    answer = await client.post(_asked(scene), headers={"Origin": CONSOLE})
    assert answer.status_code == 200, answer.text
    url = answer.json()["url"]
    assert (await _open(client, url)).status_code == 200
    assert (await client.post("/api/v1/auth/logout", headers={"Origin": CONSOLE})).status_code < 400
    await _closed(client, url)


# ───────────────────────── purposes, and what cannot be named ─────────────────────────


async def test_an_app_page_token_opens_no_artifact_and_the_reverse(client: AsyncClient) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.content import tokens

    settings = get_settings()
    scene = await _customer()
    token = urlsplit(await _address(client, scene)).path.rpartition("/")[2]
    bare = token.removeprefix(tokens.APP_PAGE_PREFIX)
    assert tokens.read_app_page(token, settings) is not None
    for other in (token, bare):
        assert tokens.read(other, settings) is None and tokens.read_interface(other, settings) is None
    assert tokens.read_app_page(bare, settings) is None
    # The keys differ, not the fields alone: an app page's claims sealed for another use open nothing.
    claims = {**asdict(tokens.read_app_page(token, settings)), "exp": time.time() + 60}
    for purpose in (tokens.PURPOSE, tokens.INTERFACE_PURPOSE):
        sealed = tokens._sealed(claims, settings, purpose)
        assert tokens.read_app_page(tokens.APP_PAGE_PREFIX + sealed, settings) is None
    artifact, _ = tokens.mint(
        tokens.PageToken(scene.user_id, "s", tokens.HEAD, "h", "", 1, scene.digest, CONSOLE), settings
    )
    interface, _ = tokens.mint_interface(
        tokens.InterfaceToken(scene.user_id, "s", "i", scene.digest, {}, CONSOLE), settings
    )
    for other in (artifact, interface):
        assert tokens.read_app_page(other, settings) is None
        assert tokens.read_app_page(tokens.APP_PAGE_PREFIX + other, settings) is None
        await _closed(client, f"{ORIGIN}/s/{tokens.APP_PAGE_PREFIX}{other}")


async def test_a_page_of_another_customer_cannot_be_named(client: AsyncClient) -> None:
    """Even an address the platform sealed itself: the person's own grant is what opens an installation."""
    from tranibor_api.config import get_settings
    from tranibor_api.content import tokens

    mine = await _customer("mine")
    theirs = await _customer("theirs")
    settings = get_settings()
    said = tokens.read_app_page(urlsplit(await _address(client, mine)).path.rpartition("/")[2], settings)
    assert said is not None
    for forged in (
        replace(said, installation_id=theirs.installation_id, digest=theirs.digest),
        replace(said, user_id=theirs.user_id),
    ):
        token, _ = tokens.mint_app_page(forged, settings)
        await _closed(client, f"{ORIGIN}/s/{token}")


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_address_is_resolved_behind_the_wall_of_its_project(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On PostgreSQL, where the wall holds: the app's files and everything after them are read by a session
    that names one organisation, the person and the project."""
    from sqlalchemy import text
    from tranibor_api.services.apps import pages

    mine = await _customer("mine")
    await _customer("theirs")
    url = await _address(client, mine)
    seen: list[tuple[str, ...]] = []
    read = pages.app_at

    async def watched(session: Any, *wanted: str) -> Any:
        settings = text(
            "SELECT current_setting('app.current_orgs', true), current_setting('app.current_user', true), "
            "current_setting('app.current_project', true)"
        )
        seen.append(tuple((await session.execute(settings)).one()))
        return await read(session, *wanted)

    monkeypatch.setattr(pages, "app_at", watched)
    page = await _open(client, url)
    assert page.status_code == 200, page.text
    assert seen == [("northwind", mine.user_id, mine.project_id)]
