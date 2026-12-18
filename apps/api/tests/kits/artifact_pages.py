# SPDX-License-Identifier: Apache-2.0
"""What the tests of a page that runs share (S95-15): a deployment with a content host, people signed in with
the memberships a test gives them, a page in a person's artifact and one left by a run, and the two ends of an
address: asked of the API, opened on the content host as a frame does."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import pytest
from httpx import ASGITransport, AsyncClient, Response
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.content import look
from tranibor_api.theme import DEFAULT_THEME, Mode

from ..conftest import login
from .person_artifacts import _write

API = "/api/v1"
CONTENT = "pages.example.net"
CONSOLE = "http://localhost:3000"
OWNER = "dev@northwind.dev"
READER = "reader@northwind.dev"
ORIGIN = "conv-pages"
PAGE = b"<!doctype html><title>Sales</title><p>MARMOTFALCON</p><script>document.title='ran'</script>"
DIAGRAM = b"flowchart LR\n  A[Order] --> B[Invoice]\n"
#: A discussion that read nothing: the only provenance a page of a person runs with, sources aside.
CLEAN: dict[str, Any] = {"sources": [], "truncated": False, "tainted": False}


def as_served(data: bytes, theme: dict[str, Any] | None = None, mode: Mode | None = None) -> bytes:
    """The bytes of a page as the content host gives them: its own, and the theme's colours (S95-19)."""
    return look.dressed(data, look.style(theme or DEFAULT_THEME, mode))


Enter = Callable[..., Awaitable[AsyncClient]]


@pytest.fixture
def page_store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
def content_host(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The deployment has a content host. The console and the API keep the kit's own addresses."""
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", f"https://{CONTENT}")
    reset_settings_cache()
    yield
    reset_settings_cache()


def another_browser(client: AsyncClient) -> AsyncClient:
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    return AsyncClient(transport=transport, base_url="http://test")


async def shape(email: str, org_role: str | None, projects: dict[str, str], org: str) -> None:
    """Gives the person exactly these memberships (the development sign-in adds one of its own)."""
    from sqlalchemy import delete, select
    from tranibor_api.db.models import Membership, Organization, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        await session.execute(delete(Membership).where(Membership.user_id == user.id))
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org))
        ).scalar_one()
        if org_role:
            session.add(Membership(user_id=user.id, org_id=organisation.id, role=org_role))
        for slug, role in projects.items():
            project_id = (
                await session.execute(
                    select(Project.id).where(Project.org_id == organisation.id, Project.slug == slug)
                )
            ).scalar_one()
            session.add(Membership(user_id=user.id, org_id=organisation.id, project_id=project_id, role=role))


@asynccontextmanager
async def _signed_in(
    client: AsyncClient, email: str, org_role: str | None, projects: dict[str, str] | None, org: str
) -> AsyncIterator[AsyncClient]:
    async with another_browser(client) as other:
        await login(other, email)
        await shape(email, org_role, projects or {}, org)
        yield other


@pytest.fixture
async def people(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    """Signs people in for the length of the test: `await people(email, org_role=..., projects=...)`."""
    async with AsyncExitStack() as stack:

        async def entered(
            email: str,
            *,
            org_role: str | None = "viewer",
            projects: dict[str, str] | None = None,
            org: str = "northwind",
        ) -> AsyncClient:
            return await stack.enter_async_context(_signed_in(client, email, org_role, projects, org))

        yield entered


async def an_organisation(slug: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=slug, name=slug.title()))


async def pages_run(value: object) -> None:
    """The organisation's `artifacts.pages`, as stored. An output of a run needs `all`."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        organisation.settings = {**(organisation.settings or {}), "artifacts.pages": value}


async def a_page(store: FakeObjectStore, email: str = OWNER, **what: Any) -> str:
    """The person's artifact `sales`, a page written as the assistant's tool writes one; its head's id."""
    what = {"type_": "html", "data": PAGE, "layout": "page", "title": "Sales", "provenance": CLEAN, **what}
    head, _ = await _write(store, email, ORIGIN, "sales", **what)
    return head


async def a_runs_output(
    store: FakeObjectStore,
    project: dict[str, Any],
    item: dict[str, Any],
    *,
    name: str = "dashboard",
    type_: str = "html",
    data: bytes = PAGE,
) -> None:
    """A file a run of the work item left, as the runner's upload records it."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import store_file

    async with session_scope(orgs="*") as session:
        held = await session.get_one(WorkItem, item["id"])
        owner = await session.get_one(Project, project["id"])
        run = await session.get(Run, "run-pages")
        if run is None:
            run = Run(
                id="run-pages",
                work_item_id=held.id,
                project_id=owner.id,
                stage_role="build",
                attempt=1,
                status="succeeded",
                stage_input={},
            )
            session.add(run)
            await session.flush()
        await store_file(
            session, store, org_id=owner.org_id, item=held, run=run, name=name, type_=type_, data=data
        )


async def ask(person: AsyncClient, head: str, version: int = 1, **headers: str) -> Response:
    return await person.post(f"{API}/artifacts/{head}/versions/{version}/page", headers=headers)


async def ask_item(person: AsyncClient, item: str, ref: str = "dashboard", **headers: str) -> Response:
    return await person.post(f"{API}/work-items/{item}/artifacts/{ref}/page", headers=headers)


def token_of(answer: Response) -> str:
    assert answer.status_code == 200, answer.text
    url = urlsplit(answer.json()["url"])
    assert (url.scheme, url.netloc, url.query, url.fragment) == ("https", CONTENT, "", "")
    assert url.path.startswith("/s/")
    return url.path.removeprefix("/s/")


async def opened(client: AsyncClient, token: str, part: str = "p", **headers: str) -> Response:
    """What the content host answers a frame, without a cookie: from a browser that is signed in nowhere."""
    sent = {"Host": CONTENT, "Sec-Fetch-Dest": "iframe", **headers}
    async with another_browser(client) as nobody:
        return await nobody.get(f"/{part}/{token}", headers=sent)
