# SPDX-License-Identifier: Apache-2.0
"""The content host opens a page on PostgreSQL as the person its address names, under forced row-level
security (S95-15, ADR 0301 point 6).

It is handed no cookie and opens its own database session, so it must tell the database what a request
tells: the person, their organisations, and for a reader the subjects a grant may name. Through the real
application, as the non-superuser role: an owner, a reader and a member of the project each open their page,
and the same address opens nothing once the policies show the row to nobody.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import without_postgres
from .kits.artifact_pages import (
    API,
    OWNER,
    PAGE,
    READER,
    Enter,
    a_page,
    a_runs_output,
    an_organisation,
    as_served,
    ask,
    ask_item,
    opened,
    pages_run,
    shape,
    token_of,
)
from .kits.artifacts import _work_item
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture
from .kits.person_artifacts import _ids

pytestmark = [without_postgres, pytest.mark.usefixtures("on_postgres", "content_host")]


async def test_the_owner_and_a_reader_open_a_persons_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    owner, reader = await people(OWNER), await people(READER)
    head = await a_page(page_store)
    _, reader_id = await _ids(READER)
    shared = await owner.post(
        f"{API}/artifacts/{head}/grants", json={"subject_type": "user", "subject": reader_id}
    )
    assert shared.status_code == 201, shared.text
    (grant,) = shared.json()["grants"]
    held = {"owner": token_of(await ask(owner, head)), "reader": token_of(await ask(reader, head))}
    for name, token in held.items():
        for part in ("s", "p"):
            answer = await opened(client, token, part)
            assert answer.status_code == 200, (name, part)
        assert answer.content == as_served(PAGE)
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")).status_code == 204
    assert (await opened(client, held["reader"])).status_code == 404
    assert (await opened(client, held["owner"])).status_code == 200


async def test_a_member_of_the_project_opens_a_runs_page(
    client: AsyncClient, admin: str, project: dict[str, Any], people: Enter, page_store: FakeObjectStore
) -> None:
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    member = await people(READER, org_role=None, projects={project["slug"]: "viewer"})
    token = token_of(await ask_item(member, item["id"]))
    assert (await opened(client, token)).content == as_served(PAGE)
    await shape(READER, None, {}, "northwind")
    assert (await opened(client, token)).status_code == 404


async def test_the_database_alone_closes_the_address_of_another_person(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the application's rule taken away, the policies still show a member's session no head that is not
    theirs: the resolver's session names the person, and is not the platform's."""
    from tranibor_api.config import get_settings
    from tranibor_api.content import tokens
    from tranibor_api.services import artifact_access

    owner, member = await people(OWNER), await people(READER)
    head = await a_page(page_store)
    mine = tokens.read(token_of(await ask(owner, head)), get_settings())
    assert mine is not None
    other = await a_page(page_store, READER)
    theirs = tokens.read(token_of(await ask(member, other)), get_settings())
    assert theirs is not None
    stolen, _ = tokens.mint(
        tokens.PageToken(
            user_id=theirs.user_id,
            session_id=theirs.session_id,
            holder=tokens.HEAD,
            holder_id=mine.holder_id,
            name="",
            version=1,
            digest=mine.digest,
            console=mine.console,
        ),
        get_settings(),
    )
    assert (await opened(client, stolen)).status_code == 404
    monkeypatch.setattr(artifact_access, "readable", lambda *_, **__: "owner")
    assert (await opened(client, stolen)).status_code == 404


async def test_the_resolvers_session_sees_the_persons_organisations_and_no_other(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    """The person is read under the platform's scope, since nobody is known yet: it does not outlive that."""
    from sqlalchemy import select
    from tranibor_api.config import get_settings
    from tranibor_api.content import tokens
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_of_session

    await an_organisation("southwind")
    page = tokens.read(token_of(await ask(await people(OWNER), await a_page(page_store))), get_settings())
    assert page is not None
    seen = select(Organization.slug).order_by(Organization.slug)
    async with session_scope(orgs="*") as session:
        assert {"northwind", "southwind"} <= set((await session.execute(seen)).scalars())
        assert await principal_of_session(session, page.user_id, page.session_id) is not None
        assert list((await session.execute(seen)).scalars()) == ["northwind"]
