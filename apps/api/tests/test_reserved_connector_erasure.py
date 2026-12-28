"""Erasing a project erases the connector instances reserved to it (S112-04, ADR 0393). One that could not be
removed stays reserved to the erased project: it never becomes an instance of the organisation."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi

from .agent_scopes_kit import add_member, as_user, make_project
from .catalogue_kit import project_only
from .kits.exclusive_connectors import (  # noqa: F401
    ADMIN,
    ORG,
    _agent,
    _call,
    _declare,
    _reserve,
    _run,
    _tokens,
    _tools,
    vendor,
)
from .kits.plugin_instances import INSTANCES, _connector, _install, kube  # noqa: F401


async def _erase(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    await as_user(client, ADMIN)
    assert (await client.delete(f"/api/v1/projects/{project['id']}")).status_code == 204
    erased = await client.post(f"/api/v1/projects/{project['id']}/erase", json={"confirm": project["slug"]})
    assert erased.status_code == 200, erased.text
    return dict(erased.json())


async def _other_owner(client: AsyncClient, project: dict[str, Any]) -> None:
    await add_member(client, "owner@northwind.dev", "project_owner", project["slug"])
    await project_only(client, "owner@northwind.dev")


async def _sealed(org_id: str, prefix: str) -> list[str]:
    """One organisation's sealed names: the store in memory outlives a test, and so do its other names."""
    from tranibor_api.db.models import OrgSecret
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import FakeSecretStore, get_secret_store

    store = get_secret_store()
    async with session_scope(orgs="*") as session:
        names = set(
            (await session.execute(select(OrgSecret.name).where(OrgSecret.org_id == org_id))).scalars()
        )
    if isinstance(store, FakeSecretStore):
        names |= {name for org, name in store.values if org == org_id}
    return sorted(n for n in names if n.startswith(prefix))


async def _count(model: Any, *where: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int(
            (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()
        )


async def test_an_erased_project_s_connector_is_nobody_else_s(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import AuditLog, ConnectorOperation

    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", other)
    await _agent(client, "acme-mail")

    erased = await _erase(client, other)

    assert erased["connectors"] == ["acme-mail"] and erased["left_in_place"] == []
    assert await _count(ConnectorOperation) == 0
    assert await _count(AuditLog, AuditLog.action == "org.connector.delete") == 1
    await _other_owner(client, project)
    listed = await client.get(f"/api/v1/projects/{project['id']}/org-connectors")
    assert listed.json()["items"] == []
    enabled = await client.put(f"/api/v1/projects/{project['id']}/org-connectors/acme-mail/enablement")
    assert enabled.status_code == 404, enabled.text
    run = await _run(project)
    assert await _tools(client, run) == []
    assert (await _call(client, run, "acme-mail__search_news")).status_code == 404
    assert _tokens(vendor) == []


async def test_a_reserved_plugin_instance_goes_whole_with_its_project(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi
) -> None:
    from tranibor_api.db.models import ConnectedAccount, OrgConnector, User
    from tranibor_api.db.session import session_scope

    other = await make_project(client, "checkout")
    await _install(client)
    body = {"name": "acme-hello", "exclusive_project": other["id"], "serves_as": "hello"}
    assert (await client.post(INSTANCES, json=body)).status_code == 201
    typed = await client.patch(f"{ORG}/connectors/acme-hello", json={"secret_values": {"token": "s3cret"}})
    assert typed.status_code == 200, typed.text
    instance = await _connector("acme-hello")
    async with session_scope(orgs="*") as session:
        person = (await session.execute(select(User).limit(1))).scalar_one()
        session.add(
            ConnectedAccount(
                org_id=instance.org_id, user_id=person.id, connector="acme-hello",
                secret_ref=f"store:user/{person.id}/consent/acme-hello",
            )
        )  # fmt: skip
    assert await _sealed(instance.org_id, "connector/acme-hello/")
    workload = instance.plugin_server["object"]
    assert workload in str(kube.objects["deployments"])

    erased = await _erase(client, other)

    assert erased["connectors"] == ["acme-hello"]
    assert await _count(OrgConnector, OrgConnector.name == "acme-hello") == 0
    assert await _count(ConnectedAccount) == 0
    assert await _sealed(instance.org_id, "connector/acme-hello/") == []
    assert workload not in str(kube.objects.get("deployments"))
    assert await _count(OrgConnector, OrgConnector.name == "hello") == 1, "the default instance stays"


@pytest.mark.parametrize("away", ["runtime", "store"])
async def test_a_connector_that_cannot_be_removed_stays_closed_and_is_said(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, monkeypatch: pytest.MonkeyPatch, away: str
) -> None:
    from tranibor_api.secret_store import SecretStoreUnavailable
    from tranibor_api.services import plugin_servers

    other = await make_project(client, "checkout")
    await _install(client)
    body = {"name": "acme-hello", "exclusive_project": other["id"]}
    assert (await client.post(INSTANCES, json=body)).status_code == 201

    async def unreachable(*_: Any, **__: Any) -> Any:
        if away == "store":
            raise SecretStoreUnavailable("the store does not answer")
        from tranibor_adapters.errors import UpstreamError

        raise UpstreamError("kubernetes", "no answer")

    if away == "store":
        monkeypatch.setattr(plugin_servers, "drop_replaced_store_values", unreachable)
    else:
        monkeypatch.setattr(type(plugin_servers.runtime()), "delete", unreachable)

    erased = await _erase(client, other)

    assert erased["connectors"] == []
    assert any("`acme-hello`" in line for line in erased["left_in_place"]), erased
    assert (await _connector("acme-hello")).exclusive_project_id == other["id"]
    open_to = await make_project(client, "billing-other")
    refused = await client.put(f"/api/v1/projects/{open_to['id']}/org-connectors/acme-hello/enablement")
    assert refused.status_code == 409 and refused.json()["code"] == "connector_exclusive", refused.text
    monkeypatch.undo()
    assert (await client.delete(f"{INSTANCES}/acme-hello")).status_code == 204, "an administrator ends it"


async def test_an_archived_project_keeps_its_connector(
    client: AsyncClient, project: dict[str, Any], vendor: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = await make_project(client, "checkout")
    await _declare(client, monkeypatch, "acme-mail")
    await _reserve("acme-mail", other)
    await as_user(client, ADMIN)
    assert (await client.delete(f"/api/v1/projects/{other['id']}")).status_code == 204
    assert (await _connector("acme-mail")).exclusive_project_id == other["id"]
