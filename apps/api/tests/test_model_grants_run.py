"""A model granted to a project runs there and nowhere else (S106-41, ADR 0384).

One test per place of the API that reads the catalogue for a context: each grants `platform/standard`, named
directly, to one project and asks that project and another. A caller that forgot its project would refuse the
granted one; a caller that read a grant where there is none would accept the other. Then the administrator's
`granted_projects`, the list with `include=all` in the three modes of the data policy, and the tiers.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.db.models import Organization, Project
from tranibor_api.db.models.gateway import ModelRequestRow
from tranibor_api.db.session import session_scope
from tranibor_api.errors import ApiError

from .egress_support import as_person
from .kits.code_sessions import open_session, served, turn_on  # noqa: F401
from .kits.conversations import ME, _open, _say
from .kits.data_reach import ATTESTED, DECLARED, agent, attest, classify, connect, policy, vendor  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
MODELS = f"{ORG}/models"
MODEL = "platform/standard"
HERE, ELSEWHERE = "billing-api", "other-api"
ONLY = "enabled for other projects only"


@pytest.fixture
async def other(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    config = {k: v for k, v in project["config"].items() if v is not None}
    payload = {"slug": ELSEWHERE, "name": "Other", "config": {**config, "slug": ELSEWHERE}}
    created = await client.post(f"{ORG}/projects", json=payload)
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _entry(client: AsyncClient, name: str = MODEL) -> dict[str, Any]:
    entries = (await client.get(MODELS)).json()["entries"]
    return next(e for e in entries if e["model_name"] == name)


async def _granted(client: AsyncClient, *slugs: str, name: str = MODEL) -> str:
    """`name` in the catalogue, not enabled for the organisation, granted to `slugs`."""
    if not any(e["model_name"] == name for e in (await client.get(MODELS)).json()["entries"]):
        await attest(name)
    entry = await _entry(client, name)
    closed = {"enabled": False, "granted_projects": list(slugs)}
    done = await client.patch(f"{MODELS}/{entry['id']}", json=closed)
    assert done.status_code == 200, done.text
    return str(entry["id"])


async def _row(slug: str) -> Project:
    async with session_scope(orgs="*") as session:
        found = (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()
        session.expunge(found)
        return found


# ───────────────────────────── the administrator ─────────────────────────────


async def test_the_patch_replaces_the_grants_and_the_catalogue_says_them(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    entry_id = await _granted(client, ELSEWHERE, HERE)
    assert (await _entry(client))["granted_projects"] == [HERE, ELSEWHERE]
    kept = await client.patch(f"{MODELS}/{entry_id}", json={"notes": "long documents"})
    assert kept.json()["granted_projects"] == [HERE, ELSEWHERE], "absent is no change"
    wrong = {"granted_projects": ["nowhere"], "enabled": True}
    unknown = await client.patch(f"{MODELS}/{entry_id}", json=wrong)
    assert unknown.status_code == 422 and "`nowhere`" in unknown.text
    held = await _entry(client)
    assert (held["enabled"], held["granted_projects"]) == (False, [HERE, ELSEWHERE]), "nothing was written"
    emptied = await client.patch(f"{MODELS}/{entry_id}", json={"granted_projects": []})
    assert emptied.json()["granted_projects"] == []


@pytest.mark.parametrize("mode", ["open", "curated"])
async def test_a_tier_names_only_an_enabled_entry(
    client: AsyncClient, project: dict[str, Any], mode: str
) -> None:
    await _granted(client, HERE)
    refused = await client.put(f"{MODELS}/settings", json={"mode": mode, "tiers": {"standard": MODEL}})
    assert refused.status_code == 422 and "not an enabled model" in refused.text


# ───────────────────────────── one test per caller ─────────────────────────────


async def test_a_projects_profiles(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    await _granted(client, HERE)
    body = {"profiles": {"standard": {"litellm_model": MODEL}}, "allow_unvalidated": True}
    taken = await client.put(f"/api/v1/projects/{project['id']}/models", json=body)
    assert taken.status_code == 200, taken.text
    refused = await client.put(f"/api/v1/projects/{other['id']}/models", json=body)
    assert refused.status_code == 422 and ONLY in refused.text


async def test_the_built_in_agent_preview_and_the_agents_access(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    await agent(client)
    named = await client.post(
        f"{ORG}/agents",
        json={
            "slug": "long",
            "display_name": "long",
            "scope": "project",
            "project": HERE,
            "spec": {"instructions": "x", "runtime": {"kind": "prompt"}},
        },
    )
    assert named.status_code == 201, named.text
    await _granted(client, HERE)
    params = {"role": "implement", "model": MODEL}
    for held, error in ((project, None), (other, ONLY)):
        shown = await client.get(f"/api/v1/projects/{held['id']}/builtin-agent", params=params)
        assert shown.status_code == 200, shown.text
        said = shown.json()["models"][0].get("error")
        assert said is None if error is None else error in said

    from tranibor_api.schemas.agents import AgentSpec
    from tranibor_api.services.agent_reach import access_resolver, model_with

    spec = AgentSpec(instructions="x", model=MODEL)
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization.id))).scalars().first()
        resolver = await access_resolver(session, str(organisation))
    granted = model_with(resolver, spec, await _row(HERE))
    assert (granted.resolved, granted.reason) == (MODEL, None)
    assert ONLY in str(model_with(resolver, spec, await _row(ELSEWHERE)).reason)


async def test_publishing_and_trying_an_agent(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    await _granted(client, HERE)
    spec = {"instructions": "x", "model": MODEL, "runtime": {"kind": "prompt"}}

    def body(slug: str, home: str | None) -> dict[str, Any]:
        scoped = {"scope": "project", "project": home} if home else {}
        return {"slug": slug, "display_name": slug, "spec": spec, **scoped}

    for slug, home in (("wide", None), ("away", ELSEWHERE)):
        refused = await client.post(f"{ORG}/agents", json=body(slug, home))
        assert refused.status_code == 422 and "projects only" in refused.text, refused.text
    home = await client.post(f"{ORG}/agents", json=body("home", HERE))
    assert home.status_code == 201, home.text
    next_version = await client.post(f"{ORG}/agents/home/versions", json={**spec, "instructions": "y"})
    assert next_version.status_code == 201, next_version.text
    trial = {"spec": spec, "input": {"body": "hello"}}
    refused = await client.post(f"{ORG}/agent-trials", json={**trial, "project": ELSEWHERE})
    assert refused.status_code == 422 and ONLY in refused.text, refused.text
    taken = await client.post(f"{ORG}/agent-trials", json={**trial, "project": HERE})
    assert taken.status_code == 201, taken.text


async def test_the_curation_preview(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    await _granted(client, HERE)
    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(Project))).scalars():
            row.config = {**row.config, "models": {"profiles": {"standard": {"litellm_model": MODEL}}}}
    refused = (await client.get(f"{MODELS}/curate-preview")).json()["refused"]
    refs = [r["ref"] for r in refused if r["kind"] == "project_profile"]
    assert refs == [f"{ELSEWHERE}/standard", "member spaces/standard"], "and never the granted project"


async def test_an_agent_session(client: AsyncClient, project: dict[str, Any], upstream: Upstream) -> None:
    await _granted(client, HERE)
    named = {"instructions": "x", "model": MODEL, "runtime": {"kind": "prompt"}}
    home = {"slug": "home", "display_name": "home", "spec": named, "scope": "project", "project": HERE}
    assert (await client.post(f"{ORG}/agents", json=home)).status_code == 201
    body = {"input": "hello", "project": HERE}
    responses = f"{ORG}/agents/home/responses"
    upstream.model.say("Three.")
    answered = await client.post(responses, json=body)
    assert answered.status_code == 200, answered.text
    # A grant taken away: the same agent is refused in its project before any key.
    await _granted(client)
    keys = len(upstream.gateway.keys)
    refused = await client.post(responses, json=body)
    assert refused.status_code == 422 and "is disabled" in refused.text, refused.text
    assert len(upstream.gateway.keys) == keys


async def test_a_discussion_lists_chooses_and_checks_again_in_its_records_project(
    client: AsyncClient, admin: str, project: dict[str, Any], other: dict[str, Any], upstream: Upstream
) -> None:
    """A discussion opens in its person's space, which is granted nothing; the three reads take the project
    of the record, so one held in a team's project reads that project's grants."""
    from tranibor_api.db.models import AgentSessionRecord

    await agent(client)
    conversation = await _open("northwind", admin)
    await _granted(client, HERE)
    params = {"conversation": conversation}

    async def listed() -> list[str]:
        items = (await client.get(f"{ME}/models", params=params)).json()["items"]
        return [m["name"] for m in items]

    async def moved_to(slug: str) -> None:
        async with session_scope(orgs="*") as session:
            record = await session.get_one(AgentSessionRecord, conversation)
            record.project_id = (await _row(slug)).id

    assert MODEL not in await listed(), "a member's space is granted nothing"
    anywhere = (await client.get(f"{ME}/models", params={"org": "northwind"})).json()
    assert MODEL not in [m["name"] for m in anywhere["items"]], "no project: enabled models only"
    await moved_to(ELSEWHERE)
    assert MODEL not in await listed()
    refused = await client.patch(f"{ME}/{conversation}", json={"model": MODEL})
    assert refused.status_code == 422, refused.text
    await moved_to(HERE)
    assert MODEL in await listed()
    chosen = await client.patch(f"{ME}/{conversation}", json={"model": MODEL})
    assert chosen.status_code == 200, chosen.text
    upstream.model.say("Three.")
    turn = await _say(client, conversation, "How many?")
    assert turn.status_code == 200, turn.text
    await _granted(client, ELSEWHERE)
    refused = await _say(client, conversation, "And now?")
    assert refused.status_code == 422 and "model_not_choosable" in refused.text, refused.text


async def test_a_code_session(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any], served: Any
) -> None:
    await turn_on(client)
    await _granted(client, HERE)
    refused = await open_session(client, other, model=MODEL)
    assert refused.status_code == 422 and ONLY in refused.text, refused.text
    assert served.keys == {}
    opened = await open_session(client, project, model=MODEL)
    assert opened.status_code == 201, opened.text


async def test_a_conversation_on_a_runner(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    from tranibor_api.schemas.agents import AgentSpec
    from tranibor_api.services.conversation_placement import resolve_model

    name = "anthropic/claude-sonnet-5"
    await _granted(client, HERE, name=name)
    spec = AgentSpec(instructions="x", model=name)
    async with session_scope(orgs="*") as session:
        await resolve_model(session, await _row(HERE), spec)
        with pytest.raises(ApiError) as refused:
            await resolve_model(session, await _row(ELSEWHERE), spec)
    assert ONLY in str(refused.value.detail)


async def test_a_decision_step_when_a_workflow_is_saved(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters import base
    from tranibor_api.services.definitions import _check_decision_steps
    from tranibor_contracts import DecisionActor, Workflow

    name = "platform/decide"
    await attest(name)
    entry = await _entry(client, name)
    await client.patch(f"{MODELS}/{entry['id']}", json={"usages": ["decide"]})
    await _granted(client, HERE, name=name)
    monkeypatch.setattr(base, "decision_route_refusal", lambda gateway: None)
    actor = DecisionActor.model_construct(model=name)
    transition = type("T", (), {"by": "judge"})()
    workflow = Workflow.model_construct(transitions=[transition], actors={"judge": actor})
    async with session_scope(orgs="*") as session:
        await _check_decision_steps(session, await _row(HERE), workflow)
        with pytest.raises(ApiError) as refused:
            await _check_decision_steps(session, await _row(ELSEWHERE), workflow)
    assert ONLY in str(refused.value.detail)


def test_no_caller_reads_the_catalogue_without_saying_its_context() -> None:
    """`load_policy` has no default `project`, and each call that says `None` is one listed here: a use with
    no project of its own (a base of the organisation, the routing model) or a report that says it per
    project afterwards (`agent_reach.model_with`)."""
    from tranibor_api.services.model_catalogue import load_policy

    assert inspect.signature(load_policy).parameters["project"].default is inspect.Parameter.empty
    apps = Path(__file__).resolve().parents[2]
    without: set[str] = set()
    for path in [*apps.glob("api/src/**/*.py"), *apps.glob("orchestrator/src/**/*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", None) != "load_policy":
                continue
            for keyword in node.keywords:
                if keyword.arg == "project" and getattr(keyword.value, "value", 0) is None:
                    without.add(path.name if path.name != "policy.py" else "ocr/policy.py")
    assert without == {"llm_routing.py", "embeddings.py", "ocr/policy.py", "rerank.py", "agent_reach.py"}


# ───────────────────────────── the list of usable models ─────────────────────────────


async def _usable(client: AsyncClient, **params: Any) -> dict[str, dict[str, Any]]:
    answered = await client.get(f"{MODELS}/usable", params={"limit": 200, **params})
    assert answered.status_code == 200, answered.text
    return {m["model_name"]: m for m in answered.json()["items"]}


def _state(item: dict[str, Any]) -> tuple[Any, ...]:
    return item["availability"], item["requestable"], item["granted"]


async def test_the_default_list_holds_what_the_context_may_use(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    await _granted(client, HERE)
    assert _state((await _usable(client, project=HERE))[MODEL]) == ("usable", False, True)
    assert MODEL not in await _usable(client, project=ELSEWHERE)
    assert MODEL not in await _usable(client)


@pytest.mark.parametrize("mode", ["off", "report", "enforce"])
async def test_all_says_the_state_of_every_entry_in_each_mode(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any], vendor: Any, mode: str
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await attest(MODEL, DECLARED)  # fit for `internal`, not for `secret`
    await attest("platform/strong", ATTESTED)
    await _granted(client, HERE)
    await _granted(client, HERE, name="platform/strong")
    await attest("acme/unpriced")
    unpriced = await _entry(client, "acme/unpriced")
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import ModelCatalogueRow

        row = await session.get_one(ModelCatalogueRow, unpriced["id"])
        row.gateway_facts = {}
    await classify(client, "hr-suite", "secret")
    await policy(client, mode)

    here = await _usable(client, include="all", project=HERE, agent="helper")
    away = await _usable(client, include="all", project=ELSEWHERE)
    nowhere = await _usable(client, include="all")
    refused = mode == "enforce"
    assert _state(here[MODEL]) == (("refused_by_data", False, False) if refused else ("usable", False, True))
    assert _state(here["platform/strong"]) == ("usable", False, True)
    assert _state(away[MODEL]) == ("on_request", True, False)
    assert _state(nowhere[MODEL]) == ("on_request", False, False)
    assert here["acme/unpriced"]["availability"] == "unavailable"
    assert "no price" in here["acme/unpriced"]["availability_reason"]
    assert "acme/unpriced" not in await _usable(client, project=HERE)
    assert "availability_reason" not in here["platform/strong"]
    if mode != "off":
        assert here[MODEL]["allowed"] is False, "the data policy's word is said beside the state"


@pytest.mark.parametrize("usage", ["agent", "any"])
async def test_all_drops_no_entry_for_its_usages(
    client: AsyncClient, project: dict[str, Any], usage: str
) -> None:
    """An embedding-only entry and a synced one with no usage at all are listed, each with its state; `any`
    keeps each entry's usages."""
    for name, usages in (("acme/vectors", ["embed"]), ("acme/fresh", [])):
        await attest(name)
        entry = await _entry(client, name)
        done = await client.patch(f"{MODELS}/{entry['id']}", json={"enabled": False, "usages": usages})
        assert done.status_code == 200, done.text
    listed = await _usable(client, include="all", usage=usage, project=HERE)
    assert _state(listed["acme/vectors"]) == _state(listed["acme/fresh"]) == ("on_request", True, False)
    if usage == "any":
        assert (listed["acme/vectors"]["usages"], listed["acme/fresh"]["usages"]) == (["embed"], [])
    assert not {"acme/vectors", "acme/fresh"} & set(await _usable(client, usage=usage, project=HERE))


async def test_all_with_no_agent_reads_what_the_projects_pinned_agents_reach(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    """As a request for a model reads it (ADR 0384): the floor is `internal`, one pinned agent reaches
    `secret`. The model is fit for `internal` and not for `secret`."""
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await attest(MODEL, DECLARED)
    await policy(client, "enforce")
    assert (await _usable(client, include="all", project=HERE))[MODEL]["availability"] == "usable"
    pinned = await client.put(f"/api/v1/projects/{project['id']}/agents/helper", json={"version": 1})
    assert pinned.status_code == 200, pinned.text
    held = (await _usable(client, include="all", project=HERE))[MODEL]
    assert (held["availability"], held["allowed"]) == ("refused_by_data", False)
    assert "`hr-suite`" in held["availability_reason"]


async def test_all_says_a_missing_entry_is_unavailable_and_names_the_request_waiting(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any]
) -> None:
    from tranibor_api.db.models import ModelCatalogueRow
    from tranibor_core import utcnow

    entry_id = await _granted(client)
    async with session_scope(orgs="*") as session:
        here = await _row(HERE)
        request = ModelRequestRow(
            org_id=here.org_id,
            entry_id=entry_id,
            project_id=here.id,
            requested_by="member@northwind.dev",
            reason="long documents",
        )
        session.add(request)
        await session.flush()
        request_id = request.id
    assert (await _usable(client, include="all", project=HERE))[MODEL]["pending_request_id"] == request_id
    assert "pending_request_id" not in (await _usable(client, include="all", project=ELSEWHERE))[MODEL]
    async with session_scope(orgs="*") as session:
        (await session.get_one(ModelCatalogueRow, entry_id)).missing_since = utcnow()
    gone = (await _usable(client, include="all", project=HERE))[MODEL]
    assert (gone["availability"], gone["requestable"]) == ("unavailable", False)


async def test_a_members_space_is_granted_nothing(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        user = (await session.execute(select(User).where(User.email == admin))).scalar_one()
        assert organisation is not None
        slug = (await space_of(session, organisation, user)).slug
    entry_id = await _granted(client)
    refused = await client.patch(f"{MODELS}/{entry_id}", json={"granted_projects": [slug]})
    assert refused.status_code == 422
    listed = await client.get(f"{MODELS}/usable", params={"include": "all", "project": slug})
    if listed.status_code == 200:
        item = next(m for m in listed.json()["items"] if m["model_name"] == MODEL)
        assert _state(item) == ("on_request", False, False)


# ───────────────────────────── who is told what ─────────────────────────────


async def test_requestable_is_for_those_who_may_start_a_run_in_the_project(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The right the request route asks (S106-42): a viewer sees the state, and is offered nothing."""
    await _granted(client)
    for email, role, asks in (
        ("reader@northwind.dev", "viewer", False),
        ("dev@northwind.dev", "contributor", True),
    ):
        async with as_person(client, email, role) as person:
            item = (await _usable(person, include="all", project=HERE))[MODEL]
        assert _state(item) == ("on_request", asks, False), role


async def test_the_default_list_reads_the_same_data_as_the_whole_catalogue(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    await attest(MODEL, DECLARED)
    await policy(client, "enforce")
    pinned = await client.put(f"/api/v1/projects/{project['id']}/agents/helper", json={"version": 1})
    assert pinned.status_code == 200, pinned.text
    default = (await _usable(client, project=HERE))[MODEL]
    whole = (await _usable(client, include="all", project=HERE))[MODEL]
    said = ("availability", "availability_reason", "allowed", "refusal")
    assert {k: default[k] for k in said} == {k: whole[k] for k in said}
    assert (default["availability"], default["allowed"]) == ("refused_by_data", False)


async def test_a_member_is_told_only_the_grants_to_projects_they_can_read(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every organisation role reads every team project today, so the narrower reader is made here: whoever
    reads the catalogue is denied the read of one project."""
    from tranibor_api.rbac import Permission, Principal

    await _granted(client, HERE, ELSEWHERE)
    can = Principal.can

    def narrowed(self: Principal, permission: Permission, org: str, slug: str | None = None) -> bool:
        if permission is Permission.PROJECT_READ and slug == ELSEWHERE:
            return False
        return can(self, permission, org, slug)

    monkeypatch.setattr(Principal, "can", narrowed)
    async with as_person(client, "dev@northwind.dev", "contributor") as dev:
        assert (await _entry(dev))["granted_projects"] == [HERE]
    assert (await _entry(client))["granted_projects"] == [HERE, ELSEWHERE], "who decides reads them all"
