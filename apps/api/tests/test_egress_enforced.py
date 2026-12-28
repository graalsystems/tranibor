"""The platform's outbound clients refuse a host the organisation has not opened — before sending
(S39-22b, ADR 0066). Every test here fails if its guard is removed: the recorders see the call."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from httpx import AsyncClient

from .egress_support import ORG, rules_in_db
from .test_broker import TOOLS as BROKER_TOOLS
from .test_broker import _prepare
from .test_skills_from_git import ANTHROPICS, REPO_V1, SHA1, tarball

TOOLS = [{"name": "order_status", "inputSchema": {"type": "object"}}]


@pytest.fixture
def enforce(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "enforce")
    reset_settings_cache()


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS])
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


async def _revoke(client: AsyncClient, host: str) -> None:
    rule = next(r for r in await rules_in_db("allowed") if r.host == host)
    assert (await client.delete(f"{ORG}/egress/rules/{rule.id}")).status_code == 200


async def test_discovery_on_a_revoked_host_is_a_connector_error_and_the_vendor_sees_nothing(
    client: AsyncClient, admin: str, enforce: None, vendor: Any
) -> None:
    body = {"name": "vendor", "type": "mcp", "config": {"url": "https://vendor.test/mcp"}}
    assert (await client.post(f"{ORG}/connectors", json={**body, "allow_egress": True})).status_code == 201
    assert (await client.post(f"{ORG}/connectors/vendor/discover")).status_code == 200
    reached = len(vendor.received)
    assert reached > 0
    await _revoke(client, "vendor.test")
    refused = await client.post(f"{ORG}/connectors/vendor/discover")
    assert refused.status_code == 502 and "egress refused" in refused.text, refused.text
    assert "vendor.test" in refused.text and "/admin/egress" in refused.text
    assert len(vendor.received) == reached, "the refused call never left"
    connector = (await client.get(f"{ORG}/connectors/vendor")).json()
    assert connector["status"] == "error" and "egress refused" in connector["last_error"]


async def test_a_broker_call_during_a_run_on_a_revoked_host_is_a_tool_error_not_a_timeout(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    enforce: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(o) for o in BROKER_TOOLS])
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_CLE_FOURNISSEUR", "x")
    # open the host first (the setup declares and discovers under enforce), for every family that
    # calls a connector (#2835)
    opened = {"host": "fournisseur.test", "used_by": ["api", "workers"]}
    assert (await client.post(f"{ORG}/egress/rules", json=opened)).status_code == 201
    base, headers = await _prepare(client, project, ["*"])
    ok = await client.post(f"{base}/fournisseur__stock", headers=headers, json={})
    assert ok.json()["status_code"] == 200, ok.text
    reached = len(server.received)
    await _revoke(client, "fournisseur.test")
    refused = await client.post(f"{base}/fournisseur__stock", headers=headers, json={})
    assert refused.json()["status_code"] == 422 and "egress refused" in refused.text, refused.text
    assert len(server.received) == reached, "nothing left for the vendor"


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[httpx.Request]]:
    """GitHub, recorded: the HTTPS fetcher through a `MockTransport`."""
    from tranibor_api.services.skill_sources import HttpsSourceFetcher, set_fetcher

    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.github.com":
            return httpx.Response(200, text=SHA1)
        return httpx.Response(200, content=tarball(REPO_V1))

    set_fetcher(HttpsSourceFetcher(transport=httpx.MockTransport(answer)))
    yield seen
    set_fetcher(None)


def _import_body(**extra: Any) -> dict[str, Any]:
    return {"repo_url": ANTHROPICS, "sha": SHA1, "path": "skills", "skills": ["onboarding"], **extra}


async def test_a_git_import_outside_the_deployment_ceiling_is_a_422_that_names_egress(
    client: AsyncClient,
    admin: str,
    enforce: None,
    github: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_EGRESS_CEILING", '{"api": ["api.github.com"]}')
    reset_settings_cache()
    refused = await client.post(f"{ORG}/skills/import-git", json=_import_body(allow_egress=True))
    assert refused.status_code == 422, refused.text
    assert "codeload.github.com" in refused.text and "egress refused" in refused.text
    assert [r.url.host for r in github] == [], "the tarball host was refused before any request"
    monkeypatch.delenv("TRANIBOR_EGRESS_CEILING")
    reset_settings_cache()
    assert await rules_in_db() == [], "the refused import took its rules with it: one transaction"
    done = await client.post(f"{ORG}/skills/import-git", json=_import_body(allow_egress=True))
    assert done.status_code == 201, done.text
    assert [r.url.host for r in github] == ["codeload.github.com"]


async def test_a_git_preview_with_a_revoked_api_host_is_refused_with_no_request(
    client: AsyncClient, admin: str, enforce: None, github: list[httpx.Request]
) -> None:
    request = {"repo_url": ANTHROPICS, "ref": "main", "path": "skills", "allow_egress": True}
    assert (await client.post(f"{ORG}/skills/import-git/preview", json=request)).status_code == 200
    await _revoke(client, "api.github.com")
    github.clear()
    gated = await client.post(f"{ORG}/skills/import-git/preview", json={**request, "allow_egress": False})
    assert gated.status_code == 409 and gated.json()["code"] == "egress_required"
    assert github == []


async def test_a_web_sync_with_the_host_absent_fails_the_source_and_sends_nothing(
    client: AsyncClient, admin: str, enforce: None
) -> None:
    from tranibor_adapters.documents import WebCrawlSource
    from tranibor_api.knowledge.sync import sync_source

    base = "/api/v1/orgs/northwind/knowledge"
    assert (
        await client.post(base, json={"slug": "docs", "name": "Docs", "serving_mode": "index"})
    ).status_code == 201
    created = await client.post(
        f"{base}/docs/sources",
        json={
            "kind": "web",
            "name": "Site",
            "config": {"url": "https://docs.example.test/guide/"},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["id"]
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(404)

    def crawler() -> WebCrawlSource:
        return WebCrawlSource(
            url="https://docs.example.test/guide/",
            transport=httpx.MockTransport(answer),
            resolver=_public,
        )

    await sync_source("northwind", source_id, adapter=crawler())
    assert sent, "while the host is open, the crawler reaches it"
    await _revoke(client, "docs.example.test")
    sent.clear()
    with pytest.raises(Exception, match="egress refused"):
        await sync_source("northwind", source_id, adapter=crawler())
    assert sent == [], "no HTTP request was made"
    source = (await client.get(f"{base}/docs")).json()["sources"][0]
    assert source["status"] == "failed" and "egress refused" in source["last_error"]


async def _public(host: str) -> list[str]:
    return ["93.184.216.34"]


async def test_a_remote_agents_card_fetch_outside_the_ceiling_is_refused_and_never_sent(
    client: AsyncClient, admin: str, enforce: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.a2a import FakeA2aAgent

    from .conftest_remote import remote_agent, set_sealing_key

    set_sealing_key(monkeypatch)
    for remote in remote_agent():
        assert isinstance(remote, FakeA2aAgent)
        await client.post(f"{ORG}/remote-credentials", json={"name": "rovo", "type": "none"})
        remote.security = "none"
        host = urlsplit(remote.card_url).hostname or ""
        await client.post(f"{ORG}/egress/rules", json={"host": host, "used_by": ["api", "runners"]})
        discover = {"card_url": remote.card_url}
        assert (await client.post(f"{ORG}/agents/discover", json=discover)).status_code == 200
        fetched = remote.card_fetches
        # the organisation still allows it, the deployment's ceiling no longer does: the gate passes,
        # the guard refuses before the card is requested
        from tranibor_api.config import reset_settings_cache

        monkeypatch.setenv("TRANIBOR_EGRESS_CEILING", '{"api": ["elsewhere.example.test"]}')
        reset_settings_cache()
        refused = await client.post(f"{ORG}/agents/discover", json=discover)
        assert refused.status_code == 422 and "egress refused" in refused.text, refused.text
        assert remote.card_fetches == fetched, "the card was never requested"


async def test_creating_a_web_source_checks_its_start_url_inside_the_organisations_policy(
    client: AsyncClient, admin: str, enforce: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the dev tenant (0.18.3, `enforce`) a web source was refused at creation with "no egress
    policy in context" although its host was allowed: the start URL check ran outside the
    organisation's policy (S39-28). Fakes skip that check, so it is switched on here."""
    from tranibor_adapters.documents import web
    from tranibor_api.routers.knowledge import source_config as router

    monkeypatch.setattr(router, "fakes_enabled", lambda: False)
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(
            200, text="<html><body>Guide</body></html>", headers={"content-type": "text/html"}
        )

    real = web.WebCrawlSource

    class Recorded(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs.setdefault("transport", httpx.MockTransport(answer))
            kwargs["resolver"] = _public
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(web, "WebCrawlSource", Recorded)
    base = "/api/v1/orgs/northwind/knowledge"
    assert (await client.post(base, json={"slug": "site", "name": "Site"})).status_code == 201
    created = await client.post(
        f"{base}/site/sources",
        json={
            "kind": "web",
            "name": "Site",
            "config": {"url": "https://site.example.test/"},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text
    assert sent, "the start URL was checked, through the guarded client"


@pytest.fixture
def connector_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(o) for o in BROKER_TOOLS], token="cle-fournisseur")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_CLE_FOURNISSEUR", "cle-fournisseur")
    yield server


async def _job_step_call(project: dict[str, Any]) -> Any:
    """What a job step's tool call plays (`effects._connector_call`, under the workers' family)."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, _connector_call

    async with session_scope() as session:
        stored = (await session.execute(select(Project).where(Project.id == project["id"]))).scalar_one()
        call = {"connector": "fournisseur", "operation": "stock", "arguments": {}}
        action = Action(id="a-2835", project_id=project["id"], kind="x", title="t", status="approved",
                        effects=[{"effect": "connector.call", "with": call}],
                        decisions=[{"by": "ops@northwind.dev", "decision": "approve"}])  # fmt: skip
        return await _connector_call(EffectContext(session, action, stored), call)


async def test_a_job_step_calls_the_connector_its_registration_opened(
    client: AsyncClient, admin: str, project: dict[str, Any], enforce: None, connector_server: Any
) -> None:
    """#2835: the rules a connector's registration writes cover the workers too, so a job step's call goes
    out; narrowed to the API, the refusal names the family the rule lacks, not a host nobody opened."""
    from tranibor_api.effects import EffectRefused

    body = {"name": "fournisseur", "type": "mcp", "config": {"url": "https://fournisseur.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_CLE_FOURNISSEUR"}, "allow_egress": True}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    (rule,) = await rules_in_db("allowed")
    assert (rule.host, rule.used_by, rule.origin) == (
        "fournisseur.test",
        ["api", "workers"],
        "org-connector:fournisseur",
    )
    assert (await client.post(f"{ORG}/connectors/fournisseur/discover")).status_code == 200
    approval = {"policy": "approval"}
    assert (
        await client.patch(f"{ORG}/connectors/fournisseur/operations/stock", json=approval)
    ).status_code == 200
    reached = len(connector_server.received)
    await _job_step_call(project)
    assert len(connector_server.received) > reached, "the job step's call reached the connector"
    # the rule as #2835 found it: allowed, for the API only
    narrowed = await client.patch(f"{ORG}/egress/rules/{rule.id}", json={"used_by": ["api"]})
    assert narrowed.status_code == 200, narrowed.text
    reached = len(connector_server.received)
    with pytest.raises(EffectRefused) as refused:
        await _job_step_call(project)
    message = str(refused.value)
    missing = "`fournisseur.test` is allowed in organisation northwind for api but not for workers (used_by)"
    assert missing in message
    assert "is not allowed" not in message
    assert len(connector_server.received) == reached, "the refused call never left"
