# SPDX-License-Identifier: Apache-2.0
"""What the tests of a shared work item's output share (S95-11, ADR 0295 §14): a work item with its outputs,
the people around it, and the rows read back."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from ..conftest import login
from ..test_knowledge_rights import _shape
from .person_artifacts import DECK, _ids, _rows

API = "/api/v1"
OWNER = "dev@northwind.dev"
READER = "reader@northwind.dev"
OTHER = "other@northwind.dev"
#: What only whoever reads the work item may know, and what its first two versions say.
TITLE = "Renegotiate the HERONLEDGER contract"
KEY = "BILLING-4242"
RUN = "run-heronledger-1"
V1 = "# Report\n\nThe first MARMOTFALCON draft.\n"
V2 = "# Report\n\nThe second OCELOTTERN draft.\n"
#: A role in ANOTHER project and none in the organisation: reads `checkout-web` and not the ticket's.
OUTSIDE = {"org_role": None, "projects": {"checkout-web": "viewer"}}

Enter = Callable[..., Awaitable[AsyncClient]]


@dataclass
class Ticket:
    id: str
    project_id: str
    slug: str
    #: The run that writes its outputs.
    run: str = RUN

    def url(self, ref: str = "report", end: str = "") -> str:
        return f"{API}/work-items/{self.id}/artifacts/{ref}{end}"

    @property
    def secrets(self) -> tuple[str, ...]:
        """What no answer to a reader may hold: the work item's id, key and title, its project's id, slug and
        name, its run, and the prefix of the copy's origin."""
        item = (self.id, KEY, TITLE, "HERONLEDGER", "work-item:")
        return (*item, self.project_id, self.slug, RUN, "presenter")


@asynccontextmanager
async def person(
    client: AsyncClient,
    email: str,
    *,
    org_role: str | None = "viewer",
    projects: dict[str, str] | None = None,
    groups: list[str] | None = None,
    org: str = "northwind",
) -> AsyncIterator[AsyncClient]:
    """A signed-in person with exactly these memberships."""
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as other:
        await login(other, email)
        await _shape(email, org_role, projects or {}, groups or [], org)
        yield other


async def a_ticket(project: dict[str, Any], *, marks: list[str] | None = None) -> Ticket:
    """A work item of `project` and the run that writes its outputs."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=project["id"],
            tracker_key=KEY,
            title=TITLE,
            state="review",
            restricted_knowledge=marks or [],
        )
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id=RUN,
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="write",
                status="succeeded",
                agent_slug="presenter",
                agent_version=2,
                stage_input={},
            )
        )
        return Ticket(item.id, project["id"], project["slug"])


async def a_task(email: str, installation_id: str, key: str) -> Ticket:
    """A task work item of an assistant, in the person's own space, and the run that writes its outputs."""
    from tranibor_api.db.models import Organization, Run, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.personal_spaces import personal_space

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        space = await personal_space(session, organisation, user)
        item = WorkItem(
            project_id=space.id,
            tracker_key=key,
            title=f"{TITLE} {key}",
            state="brief",
            documents={"task": {"installation_id": installation_id, "task": "morning_brief"}},
        )
        session.add(item)
        await session.flush()
        run = Run(
            id=f"run-{key}", work_item_id=item.id, project_id=space.id, stage_role="write",
            status="succeeded", agent_slug="presenter", agent_version=2, stage_input={},
        )  # fmt: skip
        session.add(run)
        return Ticket(item.id, space.id, space.slug, run.id)


async def output(
    ticket: Ticket, content: Any = V1, *, name: str = "report", types: dict[str, str] | None = None
) -> None:
    """One more revision of an inline output, as a step's result writes it."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ticket.id)
        run = await session.get(Run, ticket.run)
        project = await session.get(Project, ticket.project_id)
        assert item is not None and run is not None and project is not None
        kinds = types or {name: "markdown" if isinstance(content, str) else "json"}
        rows = await record_inline_outputs(
            session, org_id=project.org_id, item=item, run=run, outputs={name: content}, types=kinds
        )
        assert len(rows) == 1


async def file_output(
    ticket: Ticket, store: FakeObjectStore, data: bytes = DECK, *, name: str = "deck", type_: str = "pptx"
) -> None:
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import store_file

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ticket.id)
        run = await session.get(Run, ticket.run)
        project = await session.get(Project, ticket.project_id)
        assert item is not None and run is not None and project is not None
        await store_file(
            session, store, org_id=project.org_id, item=item, run=run, name=name, type_=type_, data=data
        )


async def mark(ticket: Ticket, *bases: str) -> None:
    """The work item is marked by these restricted bases from now on (ADR 0114)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ticket.id)
        assert item is not None
        item.restricted_knowledge = list(bases)


async def restricted_base(admin_client: AsyncClient, *emails: str, slug: str = "hr") -> None:
    """A restricted base only these people read: `grants_of_base` changes who."""
    created = await admin_client.post(
        f"{API}/orgs/northwind/knowledge", json={"slug": slug, "name": "Salary bands", "restricted": True}
    )
    assert created.status_code == 201, created.text
    await grants_of_base(admin_client, *emails, slug=slug)


async def grants_of_base(admin_client: AsyncClient, *emails: str, slug: str = "hr") -> None:
    grants = [
        {"subject_type": "user", "subject": (await _ids(email))[1], "role": "viewer"} for email in emails
    ]
    put = await admin_client.put(f"{API}/orgs/northwind/knowledge/{slug}/grants", json={"grants": grants})
    assert put.status_code == 200, put.text


async def setting(value: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core.artifact_sharing import ORG_SETTING

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        organisation.settings = {**(organisation.settings or {}), ORG_SETTING: value}


async def share(
    who: AsyncClient, ticket: Ticket, email: str | None = READER, ref: str = "report", **body: Any
) -> Response:
    """Shares an output of the ticket with one person (the organisation without `email`)."""
    subject = {"subject_type": "org"} if email is None else {"subject_type": "user", "subject": email}
    return await who.post(ticket.url(ref, "/share"), json={**subject, **body})


async def shared(who: AsyncClient, ticket: Ticket, *args: Any, **body: Any) -> str:
    """`share`, which must be a new grant; the artifact's id."""
    made = await share(who, ticket, *args, **body)
    assert made.status_code == 201, made.text
    return str(made.json()["artifact"]["id"])


async def copies() -> list[Any]:
    """Every head copied from a work item, whoever owns it."""
    from tranibor_api.db.models import ArtifactHead

    return [head for head in await _rows(ArtifactHead) if head.source_work_item_id is not None]


def reads(head: str, version: int = 1) -> list[str]:
    """Every route a reader reads the published version of a Markdown artifact through."""
    return [
        f"{API}/artifacts/{head}",
        f"{API}/artifacts/{head}/versions/{version}",
        f"{API}/artifacts/{head}/versions/{version}/content",
        f"{API}/artifacts/{head}/versions/{version}/export?format=md",
    ]


async def reads_it(who: AsyncClient, head: str, content: str, version: int = 1) -> None:
    for path in reads(head, version):
        answered = await who.get(path)
        assert answered.status_code == 200, (path, answered.status_code, answered.text)
    assert (await who.get(reads(head, version)[2])).text == content
    listing = (await who.get(f"{API}/me/artifacts/shared")).json()["items"]
    assert [(item["id"], item["published_version"]) for item in listing] == [(head, version)]


async def reads_nothing(who: AsyncClient, head: str, *versions: int) -> None:
    """404 on every reading route of these versions, with nothing said, and nothing listed."""
    for version in versions or (1,):
        for path in reads(head, version):
            refused = await who.get(path)
            assert refused.status_code == 404, (path, refused.status_code, refused.text)
            assert "MARMOTFALCON" not in refused.text and "OCELOTTERN" not in refused.text
    listing = await who.get(f"{API}/me/artifacts/shared")
    assert all(item["id"] != head for item in listing.json()["items"]), listing.text
