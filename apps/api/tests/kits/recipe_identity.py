"""Who a recipe's calls are made as (ADR 0334 §3-4, S102-03): a recipe's run, its schedule and the scene that
the recipe identity tests and the member's token mode's (S102-09) play on. The connectors and the data are
invented."""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ..agent_scopes_kit import add_member, as_user
from ..test_broker import _prepare, supplier  # noqa: F401 - a fixture imported for its use here
from ..test_member_secrets import (  # noqa: F401 - fixtures imported for their use here
    ADMIN,
    CAROL,
    FIELDS,
    _put,
    sealed_store,
)

CALL = "fournisseur__stock"


async def _recipe(
    client: AsyncClient, *, initiated_by: str, member_secrets: bool = True, scheduled: bool = True
) -> dict[str, str]:
    """The run of `_prepare` becomes the job step of a recipe's run: its work item is the `make` task's,
    started by `initiated_by`, run again from an artifact on its owner's schedule (whose latest run it is).
    `fournisseur` is a plugin's server, asking each member for a secret when `member_secrets`, which the owner
    then sets."""
    from tranibor_api.db.models import (
        ArtifactHead,
        ArtifactSchedule,
        AssistantInstallation,
        Organization,
        OrgConnector,
        Run,
        User,
        WorkItem,
    )
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.plugin_servers import SERVER_TOKEN_FIELD

    async with session_scope(orgs=ALL_ORGS) as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        owner = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        connector.plugin_server = {
            "url": "http://boond.test/mcp",
            "plugin": "ledger",
            "operations": {"stock": {"name": "stock", "access": "read"}},
            **({"member_secret_fields": FIELDS} if member_secrets else {}),
        }
        connector.secret_refs = {SERVER_TOKEN_FIELD: "env:CONNECTOR_MEMBER_SECRETS_TEST_SERVER_TOKEN"}
        installation = AssistantInstallation(
            org_id=org_id,
            slug="house",
            plugin="ask",
            plugin_version="1",
            manifest_digest="d",
            assistant_name="house",
            audience_groups=[],
            owner_groups=[],
        )
        session.add(installation)
        await session.flush()
        head = ArtifactHead(org_id=org_id, owner_user_id=owner.id, name="totals.html", origin="gone")
        session.add(head)
        await session.flush()
        item = (await session.execute(select(WorkItem))).scalars().one()
        item.initiated_by = initiated_by
        item.documents = {
            "task": {"installation_id": installation.id, "task": "make", "trigger": "schedule"},
            "make": {
                "again": {
                    "artifact": head.id,
                    "output": "totals.html",
                    "by": "on_schedule" if scheduled else "by_hand",
                    "window": "20261221T0700Z" if scheduled else None,
                }
            },
        }
        (run,) = (await session.execute(select(Run))).scalars().all()
        run.initiated_by = initiated_by
        session.add(
            ArtifactSchedule(
                org_id=org_id,
                artifact_id=head.id,
                owner_user_id=owner.id,
                cron="0 7 * * *",
                last_work_item_id=item.id,
            )
        )
        found = {"artifact": head.id, "item": item.id, "owner": owner.id}
    if member_secrets:
        assert (await _put(client, name="fournisseur")).status_code == 200, "the owner set their own secret"
    return found


async def _schedule(artifact: str) -> Any:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.make_again import schedule_of

    async with session_scope(orgs=ALL_ORGS) as session:
        found = await schedule_of(session, artifact)
        assert found is not None
        session.expunge(found)
        return found


@pytest.fixture
async def seeded(
    client: AsyncClient, project: dict[str, Any], sealed_store: None, supplier: Any
) -> AsyncIterator[tuple[str, dict[str, str]]]:
    base, headers = await _prepare(client, project, ["*"])
    await add_member(client, CAROL, "contributor")
    await as_user(client, ADMIN)
    yield base, headers
