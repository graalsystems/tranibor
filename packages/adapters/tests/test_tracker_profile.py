"""`tracker/tracker-profile` (ADR 0378): a tool that serves the tracker profile itself, at a typed URL.

Each guard has a test that fails without it: the eight tools are asked for, a redirect is refused before the
token reaches another address, an address the organisation has not opened is refused before any byte leaves,
its network bounds refuse whatever the egress mode, an answer outside the profile is refused, and the
configuration holds the address alone."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from tranibor_adapters import account_of, build, connector_types, egress_hosts, spec_of, validate_config
from tranibor_adapters.errors import ConfigurationError, UpstreamError
from tranibor_adapters.fakes import FakeTracker
from tranibor_adapters.fakes.plugin_tracker import FakePluginTrackerServer
from tranibor_adapters.tracker import tracker_profile
from tranibor_adapters.tracker.plugin import PluginTracker, ProfileTracker
from tranibor_contracts import ProjectConfig
from tranibor_core.domain import NewItem, TrackerStateMapping
from tranibor_core.egress import AllowedRule, EgressPolicy, EgressRefusedError, NetworkBounds
from tranibor_core.plugins import TRACKER_PROFILE

URL = "https://tracker.example.com/api/projects/ACME/tracker/mcp"
PAIR = ("tracker", "tracker-profile")


@pytest.fixture(autouse=True)
def _no_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The type itself, and the guard in the mode production runs."""
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_EGRESS_MODE", "enforce")


def _policy(*hosts: str, port: int = 443, **more: Any) -> EgressPolicy:
    return EgressPolicy(
        org="acme", rules=tuple(AllowedRule(h, (port,), ("api", "workers")) for h in hosts), **more
    )


def _tracker(
    monkeypatch: pytest.MonkeyPatch,
    transport: httpx.AsyncBaseTransport,
    *,
    url: str = URL,
    policy: EgressPolicy | None = None,
) -> ProfileTracker:
    monkeypatch.setattr(tracker_profile, "TRANSPORT", transport)
    built = build(
        *PAIR,
        {"url": url, "token": "t0k", "egress_policy": policy or _policy("tracker.example.com")},
    )
    assert isinstance(built, ProfileTracker) and not isinstance(built, PluginTracker)
    return built


# -- the type ---------------------------------------------------------------------------------------------


def test_the_type_declares_one_field_and_one_secret() -> None:
    spec = {(k, t): s for k, t, s in connector_types()}[PAIR]
    assert spec.capabilities == ("tracker",) and spec.secret_fields == ("token",)
    assert list(spec.config_schema["properties"]) == spec.config_schema["required"] == ["url"]
    assert spec_of(*PAIR) is spec
    assert account_of(*PAIR, {"url": URL}) is None, "a bearer token names no account"


@pytest.mark.parametrize(
    ("url", "hosts"),
    [
        (URL, [("tracker.example.com", 443)]),
        ("https://tracker.example.com:8443/mcp", [("tracker.example.com", 8443)]),
        # Plain http, as for the generic MCP connector: the tool may run in the same cluster.
        ("http://tracker.tools.svc:8080/mcp", [("tracker.tools.svc", 8080)]),
        ("http://tracker.tools.svc/mcp", [("tracker.tools.svc", 80)]),
    ],
)
def test_the_address_gives_the_one_host_the_organisation_opens(
    url: str, hosts: list[tuple[str, int]]
) -> None:
    validate_config(*PAIR, {"url": url})
    assert egress_hosts(*PAIR, {"url": url}) == hosts


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({}, "needs `url`"),
        ({"url": " "}, "needs `url`"),
        ({"url": 3}, "needs `url`"),
        ({"url": "tracker.example.com/mcp"}, "full address"),
        ({"url": "ftp://tracker.example.com/mcp"}, "full address"),
        ({"url": "https:///mcp"}, "full address"),
        ({"url": f" {URL}"}, "full address"),
        ({"url": "https://bot:pw@tracker.example.com/mcp"}, "no user name"),  # gitleaks:allow
        ({"url": f"{URL}#acme"}, "`#` part"),
        ({"url": URL, "project": "ACME"}, "`url` only"),
        # What the platform injects is never typed: a stored policy would open any host.
        ({"url": URL, "egress_policy": {"mode": "off"}}, "`url` only"),
        ({"url": URL, "token": "typed"}, "`url` only"),
    ],
)
def test_a_wrong_configuration_is_refused_with_its_cause(config: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        validate_config(*PAIR, config)


def test_a_missing_token_is_refused_when_the_adapter_is_built() -> None:
    with pytest.raises(ConfigurationError, match="needs its `token`"):
        build(*PAIR, {"url": URL})


def test_under_fakes_the_platform_gets_the_fake_tracker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_FAKES", "1")
    assert isinstance(build(*PAIR, {"url": URL}), FakeTracker)


# -- the profile over real MCP ----------------------------------------------------------------------------


async def test_the_whole_profile_is_called_at_the_address_with_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    tracker = _tracker(monkeypatch, fake.transport())
    assert tracker.owns_items is True
    key = await tracker.create_item(NewItem(title="Disk full", body="db-prod-01"))
    assert await tracker.create_item(NewItem(title="Disk full", body="db-prod-01")) == key
    assert len(fake.items) == 1, "a replayed create answers the same key"
    fake.items[key].labels, fake.items[key].author = ["agent-ready"], "Noah Petit"
    await tracker.set_state(key, TrackerStateMapping(status="In Progress", label="tranibor:build"))
    await tracker.upsert_status_comment(key, "**Build**", "<!-- tranibor:status -->")
    await tracker.comment(key, "a word")
    item = await tracker.fetch_item(key)
    assert (item.state, item.labels, len(item.comments)) == ("In Progress", ["agent-ready"], 2)
    block = item.fields["tracker"]
    assert block["kind"] == "tracker-profile"
    assert block["reporter"] == {"account_id": None, "display_name": "Noah Petit", "email": None}
    project = ProjectConfig.model_validate({"slug": "p", "org": "acme"})
    assert await tracker.list_candidates(project) == [key]
    await tracker.close_item(key)
    assert await tracker.list_candidates(project) == []
    assert {str(r.url) for r in fake.requests} == {URL}
    assert {r.headers["authorization"] for r in fake.requests} == {"Bearer t0k"}


async def test_the_test_asks_for_the_eight_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    tracker = _tracker(monkeypatch, fake.transport())
    assert await tracker.test() == {"ok": True, "server": "tracker-profile:tracker.example.com"}
    for tool in TRACKER_PROFILE:
        fake.tools = [t for t in TRACKER_PROFILE if t != tool]
        tested = await tracker.test()
        assert (tested["ok"], tested["missing"]) == (False, [tool])


async def test_an_answer_outside_the_profile_is_refused_and_names_the_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    fake.answers["tracker_fetch_item"] = {"structuredContent": {"key": "ACME-1"}}
    with pytest.raises(UpstreamError, match=r"tracker\.example\.com.*outside the tracker profile"):
        await _tracker(monkeypatch, fake.transport()).fetch_item("ACME-1")


async def test_a_wrong_token_is_an_upstream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakePluginTrackerServer(token="another")
    with pytest.raises(UpstreamError, match="401"):
        await _tracker(monkeypatch, fake.transport()).fetch_item("ACME-1")


# -- the address was typed by a person --------------------------------------------------------------------


async def test_a_redirect_is_refused_and_the_token_goes_nowhere_else(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both hosts are open, so only the refusal of the redirect keeps the token from the second one."""
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(307, headers={"location": "https://elsewhere.example.com/mcp"})

    tracker = _tracker(
        monkeypatch,
        httpx.MockTransport(answer),
        policy=_policy("tracker.example.com", "elsewhere.example.com"),
    )
    with pytest.raises(UpstreamError, match=r"redirect \(307\), which is not followed"):
        await tracker.fetch_item("ACME-1")
    assert [str(r.url) for r in asked] == [URL]


@pytest.mark.parametrize(
    ("url", "policy"),
    [
        (URL, _policy("another.example.com")),
        ("https://tracker.example.com:8443/mcp", _policy("tracker.example.com")),
        ("http://tracker.example.com/mcp", _policy("tracker.example.com")),
    ],
)
async def test_an_address_the_organisation_has_not_opened_is_refused_before_it_is_called(
    monkeypatch: pytest.MonkeyPatch, url: str, policy: EgressPolicy
) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    tracker = _tracker(monkeypatch, fake.transport(), url=url, policy=policy)
    with pytest.raises(UpstreamError, match=r"tracker\.example\.com"):
        await tracker.fetch_item("ACME-1")
    assert fake.requests == []


async def test_the_test_refuses_an_address_opened_to_the_api_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workers write each step's status: a connector whose test passed would leave them unwritten."""
    fake = FakePluginTrackerServer(token="t0k")
    policy = EgressPolicy(org="acme", rules=(AllowedRule("tracker.example.com", (443,), ("api",)),))
    tracker = _tracker(monkeypatch, fake.transport(), policy=policy)
    with pytest.raises(EgressRefusedError, match="workers"):
        await tracker.test()


async def test_the_network_bounds_refuse_whatever_the_egress_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    bounds = NetworkBounds(allow=None, deny=("tracker.example.com",))
    policy = _policy("tracker.example.com", mode="off", bounds=bounds)
    with pytest.raises(UpstreamError, match=r"tracker\.example\.com"):
        await _tracker(monkeypatch, fake.transport(), policy=policy).fetch_item("ACME-1")
    assert fake.requests == []


async def test_without_a_policy_the_guard_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    monkeypatch.setattr(tracker_profile, "TRANSPORT", fake.transport())
    tracker = build(*PAIR, {"url": URL, "token": "t0k"})
    with pytest.raises(UpstreamError, match="no egress policy in context"):
        await tracker.fetch_item("ACME-1")
    assert fake.requests == []


async def test_a_tool_in_the_cluster_is_reached_over_http_once_its_port_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakePluginTrackerServer(token="t0k")
    url = "http://tracker.tools.svc:8080/mcp"
    tracker = _tracker(monkeypatch, fake.transport(), url=url, policy=_policy("tracker.tools.svc", port=8080))
    assert (await tracker.test())["ok"] is True
