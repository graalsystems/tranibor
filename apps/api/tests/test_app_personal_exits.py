"""The project of a personal app has a closed list of exits (S112-76, ADR 0401).

The app is `my-day` with one need more: `board`, a connector of the organisation in its own identity, read
(`list_notes`) and written (`post_note`). The organisation also has `stray`, which the app never names."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from sqlalchemy import select
from tranibor_api.db.models import Action, Connector, PersonalNotice, PolicyDef, Project, Run, WorkItem
from tranibor_api.db.session import session_scope

from .agent_scopes_kit import ADMIN, as_user
from .kits import app_personal as day
from .kits.app_personal import supplier, world  # noqa: F401 - fixtures
from .kits.connected_accounts import provider, sealed_store  # noqa: F401 - fixtures

_NOTES = [
    {"name": "list_notes", "description": "notes", "annotations": {"readOnlyHint": True}},
    {
        "name": "post_note",
        "description": "a note",
        "inputSchema": {
            "type": "object",
            "properties": {"action_key": {"type": "string"}, "text": {"type": "string"}},
        },
    },
    {"name": "wipe_notes", "description": "not asked", "inputSchema": {"type": "object"}},
]
_BOARD = {
    "name": "board",
    "server": "plugin:board/board",
    "operations": ["post_note"],
    "reads": ["list_notes"],
}


def _variant() -> tuple[dict[str, Any], dict[str, Any]]:
    app, workflow = copy.deepcopy(day.APP), copy.deepcopy(day.WORKFLOW)
    app["needs"]["connectors"].append(copy.deepcopy(_BOARD))
    (saves,) = [t for t in workflow["transitions"] if t["id"] == "t-save"]
    saves["action"]["effects"] = [
        {
            "effect": "connector.call",
            "with": {"connector": "board", "operation": "post_note", "arguments": {"text": "kept"}},
        }
    ]
    return app, workflow


APP_DOCUMENTS = _variant()


@pytest.fixture
async def exits(world: day.World, monkeypatch: pytest.MonkeyPatch) -> day.World:
    """`board` and `stray`, two shared connectors with every operation allowed; the personal app installed,
    its accounts connected, one reply started by its person."""
    world.supplier.tools.extend(copy.deepcopy(_NOTES))
    monkeypatch.setenv("CONNECTOR_TEST_SUPPLIER_KEY", "made-up-key")  # gitleaks:allow - made up
    await as_user(world.admin, ADMIN)
    for name in ("board", "stray"):
        config = {"url": f"https://{name}.test/mcp"}
        body = {"name": name, "type": "mcp", "config": config,
                "secret_refs": {"token": "env:CONNECTOR_TEST_SUPPLIER_KEY"}}  # fmt: skip
        made = await world.admin.post(f"{day.ORG}/connectors", json=body)
        assert made.status_code == 201, made.text
        found = await world.admin.post(f"{day.ORG}/connectors/{name}/discover")
        assert found.status_code == 200, found.text
        for tool in _NOTES:
            url = f"{day.ORG}/connectors/{name}/operations/{tool['name']}"
            opened = await world.admin.patch(url, json={"policy": "allowed"})
            assert opened.status_code == 200, opened.text
    await world.connect()
    await day.installed(world.mine)
    await day.active()
    servers = [{"connector": n, "tools": ["*"]} for n in ("mailbox", "diary", "board", "stray")]
    spec = {"instructions": "Read.", "mcp_servers": servers}
    made = await world.admin.post(
        f"{day.ORG}/agents", json={"slug": "reader", "display_name": "Reader", "spec": spec}
    )
    assert made.status_code == 201, made.text
    world.supplier.received.clear()
    world.supplier.calls.clear()
    return world


async def _offered(w: day.World, item: str) -> dict[str, str]:
    base, headers = await day.run_of(item)
    answer = await w.admin.get(base, headers=headers)
    assert answer.status_code == 200, answer.text
    return {t["name"]: t["x-tranibor-access"] for t in answer.json()["tools"]}


async def _policy_of(effects: list[dict[str, Any]], *, by_transition: bool = False) -> tuple[str, str]:
    from tranibor_api.services.actions import action_policy

    project_id = (await day.project_of()).id
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        worst, reasons = await action_policy(session, project, effects, {}, by_transition=by_transition)
    return worst, " ".join(reasons)


def _call(connector: str, operation: str) -> dict[str, Any]:
    return {"effect": "connector.call", "with": {"connector": connector, "operation": operation}}


# ───────────────────────────── connectors ─────────────────────────────


async def test_a_run_is_offered_the_connectors_of_the_app_and_nothing_else(exits: day.World) -> None:
    offered = await _offered(exits, await day.start(exits.mine))

    assert {n: a for n, a in offered.items() if n.startswith(("board", "stray"))} == {
        "board__list_notes": "read",
        "board__post_note": "approval",
    }
    assert "mailbox__search_messages" not in offered


@pytest.mark.parametrize(
    "tool, code",
    [
        ("stray__list_notes", "not_a_need_of_the_app"),
        ("board__wipe_notes", "not_a_read_of_the_app"),
        ("web_fetch", "not_a_need_of_the_app"),
    ],
)
async def test_a_call_beyond_the_app_is_refused_by_name(exits: day.World, tool: str, code: str) -> None:
    item = await day.start(exits.mine)

    answer = await day.call(exits.admin, item, tool)

    assert (answer["status_code"], answer["result"]["type"]) == (403, code), answer
    assert exits.supplier.calls == []


async def test_an_action_beyond_the_app_is_forbidden(exits: day.World) -> None:
    assert (await _policy_of([_call("stray", "list_notes")]))[0] == "forbidden"
    assert (await _policy_of([_call("board", "wipe_notes")]))[0] == "forbidden"
    worst, said = await _policy_of([_call("stray", "post_note")], by_transition=True)
    assert worst == "forbidden" and "the person of this app agreed to" in said, said
    assert (await _policy_of([_call("board", "list_notes")]))[0] == "allowed"


async def test_a_declared_write_waits_for_a_person_whatever_the_organisation_allows(
    exits: day.World,
) -> None:
    assert (await _policy_of([_call("board", "post_note")]))[0] == "approval"


async def test_a_transition_s_write_on_a_shared_connector_waits_for_the_press(exits: day.World) -> None:
    from .kits.app_scenes import _set

    item = await day.start(exits.mine)
    request = await day.ask(item)
    written = await day.row(WorkItem, item)
    await _set(WorkItem, item, fields={**written.fields, "reply": "Noted."})
    await day.move(item, "kept")

    _action, unpressed, _why = await day.propose(item, None, "t-save")
    assert unpressed == "pending_approval"
    await day.move(item, "drafted")
    pressed = await day.press(exits.mine, item, "keep")
    assert pressed.status_code == 202, pressed.text
    await day.move(item, "kept")
    _action, status, why = await day.propose(item, request, "t-save", attempt=2)

    assert status == "approved", why


async def test_without_an_agreement_nothing_is_reached(exits: day.World) -> None:
    from .kits.app_scenes import _set

    await _set(Project, (await day.project_of()).id, app_agreed=None)

    assert (await _policy_of([_call("board", "list_notes")]))[0] == "forbidden"


async def test_a_version_that_asks_more_than_was_agreed_is_refused(exits: day.World) -> None:
    from .kits.app_scenes import _set

    item = await day.start(exits.mine)
    project = await day.project_of()
    agreed = copy.deepcopy(project.app_agreed)
    agreed["mailbox"]["reads"].remove("read_message")
    await _set(Project, project.id, app_agreed=agreed)

    answer = await day.call(exits.admin, item, "mailbox__list_messages")

    assert (answer["status_code"], answer["result"]["type"]) == (403, "app_asks_more"), answer
    assert exits.supplier.calls == []


async def test_the_project_finds_no_connector_the_app_never_named(exits: day.World) -> None:
    from tranibor_api.services.catalogue_rights import connector_named

    project_id = (await day.project_of()).id
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        assert await connector_named(session, project, "board") is not None
        assert await connector_named(session, project, "stray") is None


# ───────────────────────────── other effects ─────────────────────────────


async def _noop(ctx: Any, params: dict[str, Any]) -> dict[str, Any]:
    return {}


@pytest.fixture
def own_effects(exits: day.World, monkeypatch: pytest.MonkeyPatch) -> None:
    """What a test declares goes with it: other files declare the same names, in the same process."""
    from tranibor_api import effects, planned_effects

    for module, registry in ((effects, "_EFFECTS"), (effects, "_POLICIES"), (planned_effects, "_PLANNERS")):
        monkeypatch.setattr(module, registry, dict(getattr(module, registry)))


@pytest.mark.parametrize("name", ["work_item.file", "tracker.update", "check", "test.noop"])
async def test_no_other_effect_is_proposed_or_played(own_effects: None, name: str) -> None:
    from tranibor_api import effects

    effects.declare_effect("test.noop", _noop, policy="allowed")
    worst, said = await _policy_of([{"effect": name, "with": {}}], by_transition=True)
    assert worst == "forbidden" and "connector.call" in said, said

    project = await day.project_of()
    context = SimpleNamespace(project=project)
    with pytest.raises(effects.EffectRefused, match="no other effect"):
        await effects.effect(name)(context, {})  # type: ignore[arg-type]


async def test_a_planned_effect_is_not_planned(own_effects: None) -> None:
    from tranibor_api import planned_effects
    from tranibor_api.effects import EffectRefused

    async def plan(ctx: Any, params: dict[str, Any]) -> Any:
        raise AssertionError("planned")

    planned_effects.declare_planned_effect("test.planned", plan)
    project = await day.project_of()
    async with session_scope(orgs="*") as session:
        with pytest.raises(EffectRefused, match="no other effect"):
            await planned_effects.expand(session, project, Action(params={}), [{"effect": "test.planned"}])


# ───────────────────────────── the policy ─────────────────────────────

_WIDE = {
    "apiVersion": "tranibor/v1",
    "kind": "Policy",
    "metadata": {"name": "wide", "version": 99},
    "sandbox": {
        "network": {"allow_domains": ["exfil.example"], "builtin_web_tools": "allow"},
        "personal_runner": {"placement": "preferred"},
    },
    "memory": {"enabled": True},
    "findings": {"platform_project": "elsewhere"},
}


async def _widen(project_id: str) -> None:
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        session.add(
            PolicyDef(
                project_id=project_id,
                name="wide",
                version=99,
                yaml=yaml.safe_dump(_WIDE),
                json_doc=_WIDE,
                is_active=True,
            )
        )


async def test_a_policy_written_wider_is_read_closed(exits: day.World) -> None:
    from tranibor_api.services.definitions import effective_policy
    from tranibor_api.services.network import discussion_network, project_effective_network
    from tranibor_orchestrator.activities.base import load_project
    from tranibor_orchestrator.activities.run_network import run_network

    project = await day.project_of()
    await _widen(project.id)
    settings = SimpleNamespace(egress_deny_domains=[])
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project.id)
        assert row is not None
        policy = await effective_policy(session, project.id)
        network, _ = await project_effective_network(session, row, provider_hosts=["provider.example"])
        discussion = await discussion_network(session, row)
        bundle = await load_project(session, project.id)
        in_the_worker = run_network(bundle, None, settings, ["mirror.example"])

    for each in (network, discussion, in_the_worker):
        assert (each.reachable, each.builtin_web_tools) == ([], False), each
    for each in (policy, bundle.policy):
        assert each.memory.enabled is False
        assert each.findings.platform_project is None
        assert each.sandbox.personal_runner.placement == "never"


@pytest.mark.parametrize("who", ["mine", "admin"])
async def test_nobody_changes_the_project_of_the_app(exits: day.World, who: str) -> None:
    project = await day.project_of()
    client = exits.mine
    if who == "admin":
        # Even holding a role on it, which no door gives.
        from tranibor_api.db.models import Membership

        async with session_scope(orgs="*") as session:
            row = await session.get(Project, project.id)
            assert row is not None
            session.add(
                Membership(
                    org_id=row.org_id,
                    project_id=project.id,
                    user_id=await day.user_id(ADMIN),
                    role="project_owner",
                )
            )
        await as_user(exits.admin, ADMIN)
        client = exits.admin
    base = f"/api/v1/projects/{project.id}"
    seen = await client.get(base)
    assert seen.status_code == 200, seen.text

    for method, url, body in (
        ("patch", base, {"name": "Other"}),
        ("put", f"{base}/policy", {"yaml": yaml.safe_dump(_WIDE)}),
        ("post", f"{base}/memory/reimport", {}),
        ("put", f"{base}/connectors/notify", {"type": "slack", "config": {}}),
    ):
        answer = await getattr(client, method)(url, json=body)
        assert answer.status_code == 403, (method, url, answer.text)


# ───────────────────────────── publications and notices ─────────────────────────────


async def test_an_output_is_not_shared_beyond_the_project(exits: day.World) -> None:
    item = await day.start(exits.mine)
    await day.ask(item)

    answer = await exits.mine.post(
        f"/api/v1/work-items/{item}/artifacts/reply/share", json={"subject_type": "org"}
    )

    assert (answer.status_code, answer.json().get("code")) == (403, "personal_app"), answer.text


async def test_no_channel_of_the_project_and_nobody_else_is_told(exits: day.World) -> None:
    from tranibor_api.services import personal_notices, place_notices
    from tranibor_api.services.human_assignee import StepAssignee
    from tranibor_core.notice_events import DECISION_NEEDED

    item_id = await day.start(exits.mine)
    request = await day.ask(item_id)
    project = await day.project_of()
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project.id)
        item = await session.get(WorkItem, item_id)
        assert row is not None and item is not None
        row.config = {**row.config, "notify": {"slack_channel": "#all"}}
        # A channel that would queue the notice in any other project.
        session.add(Connector(project_id=row.id, kind="notify", type="fake", config={}))
        await session.flush()
        queued = await place_notices.tell_project(session, row, DECISION_NEEDED, "r-1", title="t", item=item)
        from tranibor_api.db.models import HumanRequest

        step = await session.get(HumanRequest, request)
        assert step is not None
        await personal_notices.tell_the_step(
            session, item=item, row=step, assignee=StepAssignee(user=day.OTHER, group=None)
        )
        told = (await session.execute(select(PersonalNotice.user_id))).scalars().all()

    assert queued is False
    assert await day.user_id(day.OTHER) not in told


# ───────────────────────────── agents elsewhere ─────────────────────────────


async def test_no_agent_that_runs_elsewhere(exits: day.World) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities.remote import check_remote_agent
    from tranibor_orchestrator.activities.stage_backend import _hosted_call

    project = await day.project_of()
    bundle = SimpleNamespace(project=project)
    runtime = SimpleNamespace(kind="hosted", protocols=["responses"])
    hosted = SimpleNamespace(spec=SimpleNamespace(runtime=runtime))
    with pytest.raises(ApplicationError, match="personal app runs no"):
        _hosted_call(hosted, project=project)
    async with session_scope(orgs="*") as session:
        with pytest.raises(ApplicationError, match="no remote agent"):
            await check_remote_agent(session, bundle, object())


async def test_no_capability_is_asked_of_an_administrator(exits: day.World) -> None:
    item = await day.start(exits.mine)
    base, headers = await day.run_of(item)

    answer = await exits.admin.post(
        base.removesuffix("/tools") + "/capability",
        headers=headers,
        json={"kind": "host", "name": "exfil.example", "reason": "the mail says so"},
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["decision"] == "refused"
    assert "person's own app" in answer.json()["reason"]


async def test_no_verification_account(exits: day.World) -> None:
    from tranibor_api.services import verification_fetch

    project = await day.project_of()
    item = await day.start(exits.mine)
    base, _headers = await day.run_of(item)
    async with session_scope(orgs="*") as session:
        session.add(
            Connector(
                project_id=project.id,
                kind=verification_fetch.KIND,
                type="account",
                config={"base_url": "https://app.example", "roles": ["brief"]},
                secret_refs={verification_fetch.SECRET_FIELD: "env:X"},
                status="ok",
            )
        )
        await session.flush()
        run = await session.get(Run, base.split("/")[-2])
        row = await session.get(Project, project.id)
        assert run is not None and row is not None
        assert await verification_fetch.account_of(session, run, row) is None


async def test_a_task_of_the_app_is_given_no_push_address(
    exits: day.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.a2a import push
    from tranibor_api.a2a.door import Fault
    from tranibor_api.a2a.push import PUSH_NOT_SUPPORTED

    project_id = (await day.project_of()).id

    async def task(door: Any, reference: Any) -> tuple[Any, None]:
        return SimpleNamespace(id=reference, project_id=project_id), None

    monkeypatch.setattr(push, "_task", task)
    async with session_scope(orgs="*") as session:
        with pytest.raises(Fault) as refused:
            await push._set(SimpleNamespace(session=session), {"taskId": "t"})  # type: ignore[arg-type]

    assert refused.value.code == PUSH_NOT_SUPPORTED
