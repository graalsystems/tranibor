"""S89-19 (ADR 0264 §7): a subscription run's free tool calls raise no budget alert and suspend no agent.

The registry agent's gateway runs spent 5 USD this month, and its monthly cap was lowered to 4 (or a person
resumed it after its 100 % stop). A gateway run of that agent is refused before it starts (`_daily_budget`);
a run on its work owner's own subscription is not, since none of the agent's USD caps counts it, so it does
reach the tool route. There, a call that booked no USD (a tool at 0, or a call the platform refused before it
left, which books no line at all, whatever its operation's price) spent nothing of the organisation's: it
raises no alert and suspends no agent. A priced call of the same run that is booked is the organisation's
money and keeps its alerts: past the cap, it suspends the agent, the control that shows the probe looks."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from .kits import extension_tools as _kit
from .kits.agent_monthly_cap import agent as _agent
from .test_broker import ORG, _prepare, supplier  # noqa: F401 - `supplier` is a fixture
from .test_budget_alerts import _spend
from .test_network_policy_api import CEILING_URL
from .test_web_search_tool import KEY, QUERY, _ready

pytestmark = pytest.mark.asyncio

#: The installed extension; a test asks for it BEFORE `client`.
extension_tools = _kit.installed_extension
RUN = "run-on-the-subscription"
#: What one search costs, as the organisation declared it on its connector.
PRICE = 0.005
#: The broker's harness: its agent, its run, and the read it calls (`test_broker._prepare`).
BROKER_AGENT = "coordinateur"
BROKER_RUN = "run-courtier-1"
READ = "fournisseur__suivi_commande"
#: What one read costs, as the organisation declared it on the operation.
READ_PRICE = 0.1


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend

    fake = FakeSearchBackend()
    monkeypatch.setattr(tranibor_adapters, "FAKE_WEB_SEARCH", fake)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", KEY)
    yield fake


async def _past_its_cap_on_the_gateway(project: dict[str, Any], agent: str) -> None:
    """The agent's gateway runs spent 5 USD this month; its cap is then lowered to 4."""
    from sqlalchemy import select
    from tranibor_api.db.models import AgentVersion
    from tranibor_api.db.session import session_scope

    await _spend(project["id"], 5.0, agent=agent, run_id="r-on-the-gateway")
    async with session_scope() as session:
        version = (await session.execute(select(AgentVersion))).scalars().one()
        version.spec = {**dict(version.spec), "budget": {"monthly_usd": 4.0}}


async def _on_the_subscription(run_id: str, agent: str) -> None:
    """The run, as S89-18 placed it: the agent's, on Ada's subscription, at her runner."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.credential = "subscription"
        run.executed_at = "outpost:ada-laptop"
        run.agent_slug, run.agent_version = agent, 1


async def _status(client: AsyncClient, agent: str) -> str:
    response = await client.get(f"{ORG}/agents/{agent}")
    assert response.status_code == 200, response.text
    return str(response.json()["status"])


async def _stopped() -> tuple[list[Any], list[Any]]:
    """The agent's budget suspensions in the audit log, and its monthly alerts."""
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, BudgetAlert
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        suspensions = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "agent.budget_suspend")))
            .scalars()
            .all()
        )
        alerts = (await session.execute(select(BudgetAlert).where(BudgetAlert.period == "month"))).scalars()
        return list(suspensions), [alert.threshold for alert in alerts]


async def _tool_lines(run_id: str) -> list[tuple[str, float]]:
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(select(CostLedger).where(CostLedger.run_id == run_id))
        return [(row.model, float(row.cost_usd)) for row in rows.scalars()]


async def test_a_subscription_run_s_free_tool_calls_suspend_no_agent(
    extension_tools: None, client: AsyncClient, project: dict[str, Any], backend: Any
) -> None:
    from tranibor_core.redaction import forget_secrets, remember_secret

    agent = "coordinator"
    await _agent(client, monthly=None)
    base, headers = await _ready(
        client, project, ceiling={"mode": "allow"}, run=RUN, price_usd_per_query=PRICE
    )
    await _on_the_subscription(RUN, agent)
    await _past_its_cap_on_the_gateway(project, agent)
    assert await _status(client, agent) == "active" and await _stopped() == ([], [])

    # A search the platform refused before it left: no line at all.
    remember_secret("tenant-db-passphrase-77")
    try:
        refused = await client.post(
            f"{base}/web_search", headers=headers, json={"query": "error tenant-db-passphrase-77 login"}
        )
    finally:
        forget_secrets()
    assert refused.status_code == 200 and refused.json()["result"]["type"] == "query_redacted", refused.text
    assert backend.calls == [] and await _tool_lines(RUN) == []
    assert await _status(client, agent) == "active", "a refused call suspends no agent"
    # A tool at 0: its line is booked, and spends nothing of the organisation's.
    free = await client.post(f"{base}/internal_directory", headers=headers, json={"name": "Ada"})
    assert free.status_code == 200 and free.json()["status_code"] == 200, free.text
    assert await _tool_lines(RUN) == [("internal_directory", 0.0)]

    assert await _status(client, agent) == "active", "a subscription run's free tool call suspends no agent"
    assert await _stopped() == ([], []), "and raises no budget alert"

    # The control: a priced search by the same run is the organisation's money, past the agent's cap.
    priced = await client.post(f"{base}/web_search", headers=headers, json={"query": QUERY})
    assert priced.status_code == 200 and priced.json()["status_code"] == 200, priced.text
    assert ("web_search", PRICE) in await _tool_lines(RUN)
    suspensions, alerts = await _stopped()
    assert await _status(client, agent) == "suspended", "a priced call past the cap stops it"
    assert len(suspensions) == 1 and sorted(alerts) == [50, 80, 100]


@pytest.mark.usefixtures("supplier")
async def test_a_priced_read_the_network_refused_suspends_no_agent(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The read is priced, and the organisation's network ceiling refuses its host: it never left and books
    no line, so it spent nothing, whatever its operation's price. The control: the ceiling lifted, the same
    read is booked at its price, and that line suspends the agent."""
    base, headers = await _prepare(client, project, ["*"])
    operation = f"{ORG}/connectors/fournisseur/operations/suivi_commande"
    assert (await client.patch(operation, json={"price_usd": READ_PRICE})).status_code == 200
    await _on_the_subscription(BROKER_RUN, BROKER_AGENT)
    await _past_its_cap_on_the_gateway(project, BROKER_AGENT)
    denied = await client.put(
        CEILING_URL, json={"ceiling": {"network": {"deny_domains": ["fournisseur.test"]}}}
    )
    assert denied.status_code == 200, denied.text

    read = await client.post(f"{base}/{READ}", headers=headers, json={"numero": "1"})
    assert read.status_code == 200 and read.json()["result"]["type"] == "network_policy", read.text
    assert await _tool_lines(BROKER_RUN) == []
    assert await _status(client, BROKER_AGENT) == "active", "a read that never left suspends no agent"
    assert await _stopped() == ([], []), "and raises no budget alert"

    # The control: the ceiling lifted, the same read is booked at its price, past the agent's cap.
    lifted = await client.put(CEILING_URL, json={"ceiling": {}})
    assert lifted.status_code == 200, lifted.text
    read = await client.post(f"{base}/{READ}", headers=headers, json={"numero": "1"})
    assert read.status_code == 200 and read.json()["status_code"] == 200, read.text
    assert await _tool_lines(BROKER_RUN) == [(READ, READ_PRICE)]
    suspensions, alerts = await _stopped()
    assert await _status(client, BROKER_AGENT) == "suspended", "a booked priced read past the cap stops it"
    assert len(suspensions) == 1 and sorted(alerts) == [50, 80, 100]
