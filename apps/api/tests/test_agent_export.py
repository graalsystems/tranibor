"""The export of an agent's definition (S90-20, ADR 0249).

The document validates against `agent-export.schema.json`. With a project, its tools are the ones `/access`
and a run's listing are read from, so the export cannot say a run is offered what it is not; what a run is
not offered carries the contract's reason. The autonomy level is computed, a test per level. The YAML is the
same document, the Markdown sheet is rendered from it and names the same tools. Rights are `/access`'s, and
every export is audited `agent.export`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import tranibor_contracts as contracts
import yaml
from httpx import AsyncClient
from jsonschema import Draft202012Validator

from .agent_scopes_kit import ADMIN, add_member, as_user

ORG = "/api/v1/orgs/northwind"
SCHEMA = {"type": "object", "properties": {"env": {"type": "string"}}}
OPERATIONS = ["deploy", "rollback", "purge", "status", "approve_me", "read_logs"]
PROD = {"properties": {"env": {"const": "prod"}}}
ONLY_SHOP = {"properties": {"env": {"enum": ["staging", "prod"]}}, "required": ["env"]}


def _errors(document: dict[str, Any]) -> list[str]:
    schema = contracts.load_schema("agent-export.schema.json")
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(document)]


@pytest.fixture
def ops(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [
        {
            "name": n,
            "description": n,
            "inputSchema": SCHEMA,
            "annotations": {"readOnlyHint": n == "read_logs"},
        }
        for n in OPERATIONS
    ]
    server = FakeMcpServer(tools=tools, token="ops-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_OPS_KEY", "ops-key")
    yield server


async def _organisation(client: AsyncClient, project: dict[str, Any]) -> None:
    """ops: `deploy` a write allowed with a constraint and a condition (conditional), `rollback` forbidden by
    the organisation, `purge` forbidden by the project, `status` not named, `approve_me` a write under
    approval with an approver group, `read_logs` a read."""
    body = {"name": "ops", "type": "mcp", "config": {"url": "https://ops.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_OPS_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/ops/discover")).status_code == 200
    patches: dict[str, dict[str, Any]] = {
        "deploy": {"access": "write", "policy": "allowed", "arguments": ONLY_SHOP, "approval_when": PROD},
        "rollback": {"policy": "forbidden"},
        "purge": {"policy": "allowed"},
        "status": {"policy": "allowed"},
        "approve_me": {"access": "write", "policy": "approval", "approver_group": "release-managers"},
        "read_logs": {"policy": "allowed"},
    }
    for operation, patch in patches.items():
        done = await client.patch(f"{ORG}/connectors/ops/operations/{operation}", json=patch)
        assert done.status_code == 200, done.text
    narrowed = await client.put(
        f"/api/v1/projects/{project['id']}/operations/ops/purge", json={"policy": "forbidden"}
    )
    assert narrowed.status_code in {200, 201}, narrowed.text


async def _agent(client: AsyncClient, slug: str, grants: list[Any], scope: str = "org", **spec: Any) -> None:
    body = {"mcp_servers": [{"connector": "ops", "tools": grants}], "workspace": "none",
            "instructions": "Deploy what is asked.", **spec}  # fmt: skip
    created = await client.post(
        f"{ORG}/agents",
        json={
            "slug": slug,
            "display_name": slug.title(),
            "description": "Deploys.",
            "scope": scope,
            "spec": body,
        },
    )
    assert created.status_code == 201, created.text


async def _export(client: AsyncClient, slug: str, **params: Any) -> dict[str, Any]:
    response = await client.get(f"{ORG}/agents/{slug}/export", params=params)
    assert response.status_code == 200, response.text
    document: dict[str, Any] = response.json()
    assert _errors(document) == []
    return document


async def test_an_export_validates_and_says_what_the_agent_can_and_cannot_do(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _agent(client, "deployer", ["deploy", "rollback", "purge", "ghost", "approve_me", "read_logs"])

    document = await _export(client, "deployer", project="billing-api")

    assert document["identity"]["slug"] == "deployer" and document["identity"]["version"] == 1
    assert document["identity"]["may_stop"] == ["org_admin"]
    assert document["identity"]["provenance"] == {"kind": "authored"}
    assert document["purpose"] == {"description": "Deploys.", "instructions": "Deploy what is asked."}
    assert document["unresolved"] == [] and document["project"] == "billing-api"
    connector = {t["name"]: t for t in document["can"] if t["source"] == "connector"}
    assert set(connector) == {"ops__deploy", "ops__approve_me", "ops__read_logs"}
    deploy = connector["ops__deploy"]
    assert (deploy["access"], deploy["policy"]) == ("write", "conditional")
    assert deploy["arguments"] == [{"level": "organisation", "schema": ONLY_SHOP}]
    assert deploy["approval_when"] == [{"level": "organisation", "schema": PROD, "inert": False}]
    assert deploy["approvers"]["role"] == "project_owner"
    approve_me = connector["ops__approve_me"]
    assert approve_me["policy"] == "approval"
    assert approve_me["approvers"]["role"] == "contributor"
    assert approve_me["approvers"]["group"] == "release-managers"
    assert connector["ops__read_logs"]["approvers"] is None
    cannot = {t["name"]: t["reason"] for t in document["cannot"] if t["source"] == "connector"}
    assert cannot == {
        "ops__rollback": "forbidden_by_organisation",
        "ops__purge": "forbidden_by_project",
        "ops__status": "not_named_by_version",
        "ops__ghost": "undeclared_by_plugin",
    }
    assert document["autonomy"]["level"] == 2 and document["autonomy"]["label"] == "bounded"


async def test_what_the_export_offers_is_what_access_and_the_run_are_offered(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await _organisation(client, project)
    await _agent(client, "deployer", ["deploy", "rollback", "purge", "approve_me", "read_logs"])
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#1", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(Run(id="run-export", work_item_id=item.id, project_id=project["id"], stage_role="x",
                        status="running", agent_slug="deployer", agent_version=1))  # fmt: skip
    token = mint_run_token(
        "run-export", project_slug="billing-api", work_item_key="northwind/x#1", ttl_minutes=5
    )
    listed = await client.get(
        "/api/v1/internal/runs/run-export/tools", headers={"Authorization": f"Bearer {token}"}
    )
    assert listed.status_code == 200, listed.text
    access = await client.get(f"{ORG}/agents/deployer/access", params={"project": "billing-api"})

    document = await _export(client, "deployer", project="billing-api")

    exported = {t["name"] for t in document["can"]}
    assert exported == {t["name"] for t in access.json()["tools"] if t["origin"] != "refused"}
    assert {n for n in exported if n.startswith("ops__")} == {
        t["name"] for t in listed.json()["tools"] if t["name"].startswith("ops__")
    }
    refused = {t["name"] for t in access.json()["tools"] if t["origin"] == "refused"}
    assert {t["name"] for t in document["cannot"]} == refused


@pytest.mark.parametrize(
    ("grants", "workspace", "level", "label"),
    [
        (["read_logs"], "none", 0, "advisory"),
        (["read_logs", "approve_me"], "read", 1, "supervised"),
        (["read_logs", "deploy"], "none", 2, "bounded"),
        (["read_logs"], "write", 2, "bounded"),
    ],
)
async def test_the_autonomy_level_is_computed_from_what_is_offered(
    client: AsyncClient,
    project: dict[str, Any],
    ops: Any,
    grants: list[str],
    workspace: str,
    level: int,
    label: str,
) -> None:
    await _organisation(client, project)
    await _agent(client, "levelled", grants, workspace=workspace)

    autonomy = (await _export(client, "levelled", project="billing-api"))["autonomy"]

    assert (autonomy["level"], autonomy["label"]) == (level, label), autonomy["reasons"]
    assert autonomy["reasons"]


def test_the_autonomy_function_counts_an_unknown_access_as_a_write_and_never_says_3() -> None:
    from tranibor_api.services.agent_export import autonomy_of

    unknown = {"name": "ext", "access": "unknown", "policy": "allowed"}
    proposed = {"name": "ask", "access": "write", "policy": "approval"}
    read = {"name": "r", "access": "read", "policy": "approval"}
    assert autonomy_of([read], "none")[0] == 0, "a read under approval writes nothing"
    assert autonomy_of([unknown], "none")[0] == 2
    assert autonomy_of([proposed], "none")[0] == 1
    assert autonomy_of(None, "write")[0] is None
    assert all(autonomy_of(c, w)[0] != 3 for c in ([], [unknown], [proposed]) for w in ("none", "write"))


async def test_without_a_project_the_components_that_depend_on_one_are_unresolved(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _agent(client, "deployer", ["deploy"], model="profile:standard")

    document = await _export(client, "deployer")

    assert document["project"] is None
    assert set(document["unresolved"]) >= {"model", "tools", "knowledge", "runtime", "network"}
    assert document["can"] == [] and document["cannot"] == []
    assert document["model"] == {"requested": "profile:standard", "resolved": None, "origin": "agent"}
    assert document["autonomy"]["level"] is None and document["autonomy"]["label"] is None
    assert document["bounds"]["runtime"]["isolation"] is None


async def test_the_yaml_is_the_document_and_the_sheet_names_its_tools(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    await _organisation(client, project)
    await _agent(client, "deployer", ["deploy", "rollback", "approve_me", "read_logs"])
    document = await _export(client, "deployer", project="billing-api")

    as_yaml = await client.get(
        f"{ORG}/agents/deployer/export", params={"project": "billing-api", "format": "yaml"}
    )
    sheet = await client.get(
        f"{ORG}/agents/deployer/export", params={"project": "billing-api", "format": "markdown"}
    )

    assert as_yaml.headers["content-type"].startswith("application/yaml")
    parsed = yaml.safe_load(as_yaml.text)
    assert _errors(parsed) == []
    assert {k: v for k, v in parsed.items() if k != "exported_at"} == {
        k: v for k, v in document.items() if k != "exported_at"
    }
    assert sheet.headers["content-type"].startswith("text/markdown")
    rows = [line for line in sheet.text.splitlines() if line.startswith("| `")]
    named = {line.split("`")[1] for line in rows}
    assert named == {t["name"] for t in document["can"]} | {t["name"] for t in document["cannot"]}
    assert "Deploy what is asked." in sheet.text and "Level 2, bounded." in sheet.text


async def test_the_export_is_read_as_access_is_and_audited(
    client: AsyncClient, project: dict[str, Any], ops: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _organisation(client, project)
    await _agent(client, "mine", ["read_logs"], scope="personal")
    mine = await _export(client, "mine", project="billing-api", format="json")
    assert mine["identity"]["responsible"] == {"email": ADMIN}
    assert mine["identity"]["may_stop"] == ["org_admin", "owner"]
    await add_member(client, "other@northwind.dev", "contributor")
    await as_user(client, "other@northwind.dev")
    access = await client.get(f"{ORG}/agents/mine/access", params={"project": "billing-api"})

    refused = await client.get(f"{ORG}/agents/mine/export", params={"project": "billing-api"})

    assert (access.status_code, refused.status_code) == (404, 404), "someone else's personal agent"
    await as_user(client, ADMIN)
    async with session_scope() as session:
        rows = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "agent.export"))).scalars().all()
        )
    assert [(r.payload or {}).get("project") for r in rows] == ["billing-api"]
    assert [(r.payload or {}).get("format") for r in rows] == ["json"]


def test_every_reason_access_gives_is_one_of_the_contracts() -> None:
    from tranibor_api.services.agent_export import reason_of
    from tranibor_api.services.agent_reach import LEFT_OUT
    from tranibor_api.services.broker import NOT_DECLARED

    assert reason_of("forbidden by the organisation") == "forbidden_by_organisation"
    assert reason_of("forbidden by the project") == "forbidden_by_project"
    assert reason_of("closed by a drift of its definition: a person reviews it") == "closed_by_drift"
    assert reason_of("the version does not name it") == "not_named_by_version"
    assert reason_of(LEFT_OUT) == "not_named_by_version"
    assert reason_of("reserved to the project groups finance") == "forbidden_by_organisation"
    assert reason_of(f"`ops` has no such operation: {NOT_DECLARED}") == "undeclared_by_plugin"
    assert reason_of("the organisation has no connector `ops`") == "undeclared_by_plugin"
    assert reason_of("the connector is not enabled for this project") == "not_opened_by_project"
    assert reason_of("denied by `mcp:ops/*` (ceiling)") == "forbidden_by_organisation"
    assert reason_of("denied by `mcp:ops/*` (project)") == "forbidden_by_project"
