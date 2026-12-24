# SPDX-License-Identifier: Apache-2.0
"""The data the `@` tests ask about, one builder per kind of `named_objects.registry.KINDS` (S109-06).

A builder writes objects whose names hold `WORD`, and says which refs its persona may name and which they may
not (another project, another person, a restricted base, another organisation). A new kind adds its builder
to `CASES`: `test_mentionables.py` then holds it to the same proof."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import utcnow
from tranibor_core.domain import CodeEntry, CodeFile, CodeMatch

WORD = "zanzibar"
#: A name no hidden object may show.
SECRET = "xylophone"
PERSON = "dev@northwind.dev"


@dataclass
class World:
    """Two organisations and two projects of the first one; the person has a role on `billing-api` alone."""

    org: str
    billing: str
    checkout: str
    globex: str
    rocket: str
    person: str
    other: str
    monkeypatch: pytest.MonkeyPatch


@dataclass
class Data:
    readable: set[str]
    hidden: set[str]
    #: `within` of the question, for a kind listed only inside something.
    within: str | None = None


@dataclass
class Case:
    build: Callable[[World], Awaitable[Data]]
    org_role: str | None = None
    projects: dict[str, str] = field(default_factory=lambda: {"billing-api": "contributor"})


async def add(*rows: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for row in rows:
            session.add(row)
            await session.flush()
        session.expunge_all()


async def world(project: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> World:
    """Once the person and `other@northwind.dev` have signed in."""
    from tranibor_api.db.models import Organization, Project, User
    from tranibor_api.db.session import session_scope

    checkout = Project(org_id=project.get("org_id"), slug="checkout-web", name=f"{SECRET} {WORD} checkout")
    globex = Organization(slug="globex", name="Globex")
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        billing = await session.get(Project, project["id"])
        assert billing is not None
        billing.name = f"{WORD} billing"
        users = {u.email: u.id for u in (await session.execute(select(User))).scalars()}
        checkout.org_id = org.id
    await add(checkout, globex)
    rocket = Project(org_id=globex.id, slug="rocket", name=f"{SECRET} {WORD} rocket")
    await add(rocket)
    return World(
        org.id,
        project["id"],
        checkout.id,
        globex.id,
        rocket.id,
        users[PERSON],
        users["other@northwind.dev"],
        monkeypatch,
    )


async def _restricted_base(w: World) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeGrant

    base = KnowledgeBase(org_id=w.org, slug="sealed", name="Sealed", scope="org", kind="personal")
    await add(base)
    await add(
        KnowledgeGrant(
            org_id=w.org, knowledge_base_id=base.id, subject_type="user", subject=w.other, role="owner"
        )
    )


async def items(w: World) -> dict[str, Any]:
    """`mine` (read), `marked` (by a base the person does not read), `theirs` and `outside`."""
    from tranibor_api.db.models import WorkItem

    await _restricted_base(w)
    made = {
        "mine": WorkItem(project_id=w.billing, tracker_key="BIL-1", title=f"{WORD} rounding"),
        "marked": WorkItem(
            project_id=w.billing,
            tracker_key="BIL-2",
            title=f"{SECRET} {WORD} sealed",
            restricted_knowledge=["sealed"],
        ),
        "theirs": WorkItem(project_id=w.checkout, tracker_key="CHE-1", title=f"{SECRET} {WORD} cart"),
        "outside": WorkItem(project_id=w.rocket, tracker_key="ROC-1", title=f"{SECRET} {WORD} launch"),
    }
    await add(*made.values())
    return made


def _split(made: dict[str, Any]) -> Data:
    return Data({made["mine"].id}, {made[k].id for k in ("marked", "theirs", "outside")})


async def _project(w: World) -> Data:
    from tranibor_api.db.models import Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import Organization

        org = await session.get(Organization, w.org)
        user = await session.get(User, w.person)
        assert org is not None and user is not None
        space = await space_of(session, org, user)
        space.name = f"{SECRET} {WORD} mine"
        slug = space.slug
        assert await session.get(Project, space.id) is not None
    return Data({"billing-api"}, {"checkout-web", "rocket", slug})


async def _work_item(w: World) -> Data:
    return _split(await items(w))


async def _run(w: World) -> Data:
    from tranibor_api.db.models import Run

    made = await items(w)
    runs = {
        name: Run(id=f"run-{name}", work_item_id=item.id, project_id=item.project_id, stage_role="developer")
        for name, item in made.items()
    }
    await add(*runs.values())
    return _split(runs)


async def _workflow(w: World) -> Data:
    from tranibor_api.db.models import WorkflowDef

    def flow(project: str, name: str) -> Any:
        return WorkflowDef(project_id=project, name=name, yaml=f"name: {name}", checksum=name)

    await add(
        flow(w.billing, f"{WORD}-flow"),
        flow(w.checkout, f"{SECRET}-{WORD}"),
        flow(w.rocket, f"{SECRET}-{WORD}"),
    )
    return Data(
        {f"billing-api/{WORD}-flow"},
        {f"checkout-web/{SECRET}-{WORD}", f"rocket/{SECRET}-{WORD}"},
    )


async def _automation(w: World) -> Data:
    from tranibor_api.db.models import EventRule

    def rule(org: str, user: str, name: str) -> Any:
        return EventRule(org_id=org, user_id=user, name=name, action="notify", kinds=["mention"])

    rules = {
        "mine": rule(w.org, w.person, f"{WORD} mentions"),
        "theirs": rule(w.org, w.other, f"{SECRET} {WORD}"),
        "outside": rule(w.globex, w.person, f"{SECRET} {WORD}"),
    }
    await add(*rules.values())
    return Data(
        {f"event_rule:{rules['mine'].id}"},
        {f"event_rule:{rules[k].id}" for k in ("theirs", "outside")},
    )


async def _decision(w: World) -> Data:
    from tranibor_api.db.models import HumanRequest

    made = await items(w)
    requests = {
        name: HumanRequest(
            work_item_id=item.id, project_id=item.project_id, kind="approval", requested_at=utcnow()
        )
        for name, item in made.items()
    }
    await add(*requests.values())
    return _split(requests)


async def _finding(w: World) -> Data:
    from tranibor_api.db.models import Finding

    made = await items(w)
    findings = {
        name: Finding(
            project_id=item.project_id,
            origin_work_item_id=item.id,
            title=f"{WORD} leak" if name == "mine" else f"{SECRET} {WORD}",
            type="bug",
            severity="high",
            evidence="seen",
        )
        for name, item in made.items()
    }
    await add(*findings.values())
    return _split(findings)


def discussion(w: World, user: str, org: str, title: str, **extra: Any) -> Any:
    from tranibor_api.db.models import AgentSessionRecord

    return AgentSessionRecord(
        org_id=org,
        project_id=w.billing,
        agent_slug="helper",
        agent_version=1,
        user_id=user,
        kind="conversation",
        title=title,
        expires_at=utcnow() + timedelta(days=1),
        **extra,
    )


async def _discussion(w: World) -> Data:
    mine = discussion(w, w.person, w.org, f"{WORD} plan")
    theirs = discussion(w, w.other, w.org, f"{SECRET} {WORD}")
    outside = discussion(w, w.person, w.globex, f"{SECRET} {WORD}")
    await add(mine, theirs, outside)
    return Data({mine.id}, {theirs.id, outside.id})


class Forge:
    """A source control of no plugin."""

    capabilities = frozenset({"read_code", "search_code"})

    async def read_code(self, repo: str, path: str) -> CodeFile | None:
        return None

    async def list_code(self, repo: str, path: str = "") -> list[CodeEntry] | None:
        return [CodeEntry(path=f"{WORD}.py", directory=False), CodeEntry(path=WORD, directory=True)]

    async def search_code(self, repo: str, query: str, path: str = "") -> list[CodeMatch]:
        return [CodeMatch(path=f"api/{WORD}.py", url="https://forge.example/x", excerpts=[])]


async def connect(w: World, *projects: str, forge: type = Forge) -> None:
    from tranibor_adapters.registry import _REGISTRY
    from tranibor_api.db.models import Connector

    w.monkeypatch.setitem(_REGISTRY, ("scm", "fake"), lambda config: forge())
    await add(*(Connector(project_id=p, kind="scm", type="fake", config={}) for p in projects))


async def _file(w: World) -> Data:
    await connect(w, w.billing, w.checkout, w.rocket)
    return Data(
        {f"billing-api:{WORD}.py", f"billing-api:api/{WORD}.py"},
        {f"checkout-web:{WORD}.py", f"rocket:{WORD}.py", "billing-api:../secrets", "billing-api:"},
        within="project:billing-api",
    )


async def _artifact(w: World) -> Data:
    from tranibor_api.db.models import ArtifactHead

    def head(org: str, owner: str, title: str) -> Any:
        return ArtifactHead(org_id=org, owner_user_id=owner, name=title, title=title, origin="elsewhere")

    # Neither kept nor published: named all the same by its owner, and by nobody else.
    mine = head(w.org, w.person, f"{WORD} plan")
    theirs = head(w.org, w.other, f"{SECRET} {WORD}")
    outside = head(w.globex, w.person, f"{SECRET} {WORD}")
    await add(mine, theirs, outside)
    return Data({mine.id}, {theirs.id, outside.id})


async def _bases(w: World) -> dict[str, Any]:
    from tranibor_api.db.models import KnowledgeBase

    def base(org: str, slug: str, name: str, **extra: Any) -> Any:
        return KnowledgeBase(org_id=org, slug=slug, name=name, scope="org", **extra)

    made = {
        "handbook": base(w.org, "handbook", f"{WORD} handbook"),
        "vault": base(w.org, "vault", f"{SECRET} {WORD}", restricted=True),
        "files": base(w.org, "files", f"{SECRET} {WORD}", kind="personal"),
        "abroad": base(w.globex, "abroad", f"{SECRET} {WORD}"),
    }
    await add(*made.values())
    return made


async def _knowledge_base(w: World) -> Data:
    await _bases(w)
    return Data({"handbook"}, {"vault", "files", "abroad"})


async def _document(w: World) -> Data:
    from tranibor_api.db.models import KnowledgeDocument

    documents = {
        slug: KnowledgeDocument(
            org_id=base.org_id,
            knowledge_base_id=base.id,
            filename=f"{slug}.md",
            title=f"{WORD} refunds" if slug == "handbook" else f"{SECRET} {WORD}",
            mime="text/markdown",
            size_bytes=1,
            digest=f"sha256:{slug}",
            status="ready",
        )
        for slug, base in (await _bases(w)).items()
    }
    await add(*documents.values())
    read = documents.pop("handbook")
    return Data({read.id}, {d.id for d in documents.values()}, within="knowledge_base:handbook")


async def _agent(w: World) -> Data:
    from tranibor_api.db.models import Agent

    def agent(org: str, slug: str, **extra: Any) -> Any:
        return Agent(org_id=org, slug=slug, display_name=slug, **extra)

    await add(
        agent(w.org, f"{WORD}-reviewer"),
        agent(w.org, f"{WORD}-mine", scope="personal", owner_id=w.person),
        agent(w.org, f"{SECRET}-{WORD}-theirs", scope="personal", owner_id=w.other),
        agent(w.org, f"{SECRET}-{WORD}-checkout", scope="project", project_id=w.checkout),
        agent(w.globex, f"{SECRET}-{WORD}-abroad"),
    )
    return Data(
        {f"{WORD}-reviewer", f"{WORD}-mine"},
        {f"{SECRET}-{WORD}-{name}" for name in ("theirs", "checkout", "abroad")},
    )


async def _assistant(w: World) -> Data:
    from tranibor_api.db.models import AssistantInstallation

    def installation(org: str, slug: str, audience: str) -> Any:
        return AssistantInstallation(
            org_id=org,
            slug=slug,
            plugin="desk",
            plugin_version="1.0.0",
            manifest_digest="sha256:desk",
            assistant_name=slug,
            audience_groups=[audience],
        )

    await add(
        installation(w.org, f"{WORD}-desk", "@members"),
        installation(w.org, f"{SECRET}-{WORD}", "payroll"),
        installation(w.globex, f"{SECRET}-{WORD}-abroad", "@members"),
    )
    return Data({f"{WORD}-desk"}, {f"{SECRET}-{WORD}", f"{SECRET}-{WORD}-abroad"})


async def _skill(w: World) -> Data:
    from tranibor_api.db.models import ScopedSkill, ScopedSkillVersion, Skill, SkillVersion

    def scoped(name: str, **owner: Any) -> Any:
        return ScopedSkill(
            org_id=w.org, slug=name, scope="project" if "project_id" in owner else "personal", **owner
        )

    own = {
        "mine": scoped(f"{WORD}-mine", owner_id=w.person),
        "billing": scoped(f"{WORD}-billing", project_id=w.billing),
        "theirs": scoped(f"{SECRET}-{WORD}", owner_id=w.other),
        "checkout": scoped(f"{SECRET}-{WORD}", project_id=w.checkout),
        "put-away": scoped(f"{SECRET}-{WORD}-old", owner_id=w.person, status="archived"),
    }
    library = {
        # The library's own rule: a role on one project alone does not read it.
        "library": Skill(org_id=w.org, slug=f"{SECRET}-{WORD}-house"),
        "abroad": Skill(org_id=w.globex, slug=f"{SECRET}-{WORD}"),
    }
    await add(*own.values(), *library.values())
    text = {"version": 1, "files": {"SKILL.md": "# How"}, "digest": "sha256:how", "risk": "low"}
    await add(
        *(ScopedSkillVersion(org_id=s.org_id, skill_id=s.id, **text) for s in own.values()),
        *(
            SkillVersion(
                org_id=s.org_id,
                skill_id=s.id,
                **text,
            )
            for s in library.values()
        ),
    )
    made = {**own, **library}
    readable = {made[name].id for name in ("mine", "billing")}
    return Data(readable, {s.id for s in made.values()} - readable)


async def _connector(w: World) -> Data:
    from tranibor_api.db.models import OrgConnector

    def connector(org: str, name: str) -> Any:
        return OrgConnector(org_id=org, name=name, kind="mcp", type="mcp", config={"url": SECRET})

    await add(connector(w.org, f"{WORD}-crm"), connector(w.globex, f"{SECRET}-{WORD}"))
    return Data({f"{WORD}-crm"}, {f"{SECRET}-{WORD}"})


async def _member(w: World) -> Data:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    stranger = User(email="stranger@globex.dev", display_name=f"{SECRET} {WORD}")
    async with session_scope(orgs="*") as session:
        person = await session.get(User, w.person)
        assert person is not None
        person.display_name = f"{WORD} Dev"
    await add(stranger)
    await add(Membership(user_id=stranger.id, org_id=w.globex, role="viewer"))
    return Data({w.person}, {stranger.id})


async def _group(w: World) -> Data:
    from tranibor_api.db.models import OrgGroup

    await add(
        OrgGroup(org_id=w.org, slug="finance", name=f"{WORD} finance"),
        OrgGroup(org_id=w.globex, slug="abroad", name=f"{SECRET} {WORD}"),
    )
    return Data({"finance"}, {"abroad"})


async def _plugin(w: World) -> Data:
    from tranibor_api.db.models import OrgPlugin

    def plugin(org: str, name: str) -> Any:
        return OrgPlugin(org_id=org, name=name, source=SECRET, version="1.0.0", digest="sha256:desk")

    await add(plugin(w.org, f"{WORD}-desk"), plugin(w.globex, f"{SECRET}-{WORD}"))
    return Data({f"{WORD}-desk"}, {f"{SECRET}-{WORD}"})


_MEMBER: dict[str, Any] = {"org_role": "viewer", "projects": {}}

CASES: dict[str, Case] = {
    "project": Case(_project),
    "work_item": Case(_work_item),
    "run": Case(_run),
    "workflow": Case(_workflow),
    "automation": Case(_automation, **_MEMBER),
    "decision": Case(_decision, projects={"billing-api": "project_owner"}),
    "finding": Case(_finding),
    "discussion": Case(_discussion, **_MEMBER),
    "file": Case(_file),
    "artifact": Case(_artifact, **_MEMBER),
    "knowledge_base": Case(_knowledge_base, **_MEMBER),
    "document": Case(_document, **_MEMBER),
    "agent": Case(_agent),
    "assistant": Case(_assistant, **_MEMBER),
    "skill": Case(_skill),
    "connector": Case(_connector, **_MEMBER),
    "member": Case(_member, **_MEMBER),
    "group": Case(_group, **_MEMBER),
    "plugin": Case(_plugin, **_MEMBER),
}
