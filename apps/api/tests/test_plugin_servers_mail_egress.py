"""A server's network rule may name a mail port (S112-60, ADR 0395).

A field of `egress.mail_fields` opens 993, 465 or 587 and no other port, a field of `egress.from_fields`
never a mail port; a mail host passes the same checks as an HTTPS one; both network policies take their
ports from there, and a server without mail fields keeps the policy it had.
"""

# ruff: noqa: F811 - fixtures imported from test_plugin_servers
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_adapters.fakes.resolver import FakeResolver
from tranibor_adapters.plugin_servers import PRIVATE_RANGES, PluginServerRuntime

from .kits.private_egress import dns  # noqa: F401 - fixture
from .test_plugin_servers import ORG, _install, _only, _set, kube, settings_env  # noqa: F401 - fixtures

MAILBOX = {"imap": "imaps://imap.vendor.example", "smtp": "smtp://smtp.vendor.example:587"}
DNS_RULE = {
    "to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}}}],
    "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}],
}


def _declare(tmp_path: Path, egress: dict[str, list[str]]) -> None:
    """`hello` with two mail fields beside its `base_url`, before it is installed."""
    path = tmp_path / "plugins" / "hello" / "1.0.0" / "servers" / "hello.yaml"
    doc = yaml.safe_load(path.read_text())
    doc["config_schema"]["properties"] |= {"imap": {"type": "string"}, "smtp": {"type": "string"}}
    doc["egress"] = egress
    path.write_text(yaml.safe_dump(doc, sort_keys=False))


@pytest.fixture
def mail_dns(dns: FakeResolver) -> FakeResolver:
    public = {name: ["93.184.216.34"] for name in ("imap.vendor.example", "smtp.vendor.example")}
    dns.table.update(public)
    dns.table.update(
        {
            "mail.lan.example": ["10.20.1.5"],
            "meta.mail.example": ["169.254.169.254"],
            "mapped.mail.example": ["::ffff:169.254.169.254"],
            "mapped-lan.mail.example": ["::ffff:10.0.0.1"],
            "linklocal.mail.example": ["fe80::1"],
            "several.mail.example": ["93.184.216.34", "10.0.0.7"],
        }
    )
    return dns


async def _type(client: AsyncClient, config: dict[str, str]) -> Any:
    return await client.patch(f"{ORG}/connectors/hello", json={"config": config})


def _egress(kube: FakeKubernetesApi, resource: str = "networkpolicies") -> list[dict[str, Any]]:
    return _only(kube, resource)["spec"]["egress"]


def _tcp(*ports: int) -> list[dict[str, Any]]:
    return [{"protocol": "TCP", "port": p} for p in ports]


def _public(*ports: int) -> dict[str, Any]:
    return {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": list(PRIVATE_RANGES)}}], "ports": _tcp(*ports)}


@pytest.mark.parametrize(
    ("field", "value", "said"),
    [
        ("base_url", "https://imap.vendor.example:993", "993 is a mail port"),
        ("base_url", "http://smtp.vendor.example:25", "25 is a mail port"),
        ("base_url", "https://smtp.vendor.example:465", "465 is a mail port"),
        ("base_url", "http://smtp.vendor.example:587", "587 is a mail port"),
        ("imap", "https://imap.vendor.example", "`smtp://host:587`"),
        ("imap", "imap.vendor.example", "`imaps://host[:993]`"),
        ("smtp", "smtp://smtp.vendor.example:25", "`smtps://host[:465]`"),
        ("imap", "imaps://someone:s3cr3t-pw@imap.vendor.example", "`smtp://host:587`"),
        ("smtp", "smtps://smtp.vendor.example/s3cr3t-pw", "`smtp://host:587`"),
    ],
)
async def test_a_mail_field_opens_nothing_else(
    client: AsyncClient,
    admin: str,
    kube: FakeKubernetesApi,
    mail_dns: FakeResolver,
    tmp_path: Path,
    field: str,
    value: str,
    said: str,
) -> None:
    _declare(tmp_path, {"from_fields": ["base_url"], "mail_fields": ["imap", "smtp"]})
    await _install(client)
    refused = await _type(client, {field: value})
    assert refused.status_code == 422, refused.text
    assert said in refused.text and field in refused.text, refused.text
    assert "s3cr3t" not in refused.text and "someone" not in refused.text
    assert _egress(kube) == [], "nothing was opened"


async def test_a_stored_address_that_is_not_plain_stops_the_server(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, mail_dns: FakeResolver, tmp_path: Path
) -> None:
    """A value stored before its field became a mail field is not typed again: the reconcile says it."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.plugin_servers import reconcile

    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    await _install(client)
    assert (await _type(client, MAILBOX)).status_code == 200
    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == "hello"))).scalar_one()
        row.config = {**MAILBOX, "imap": "imaps://someone:s3cr3t-pw@imap.vendor.example"}
        assert await reconcile(session, row) == "unconfigured"
        assert "imap: " in (row.last_error or "") and "s3cr3t" not in (row.last_error or "")
    assert _only(kube, "deployments")["spec"]["replicas"] == 0
    assert _egress(kube)[1] == _public(587), "the address that is not plain opens nothing"


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("imaps://mail.lan.example", "10.20.1.5"),
        ("imaps://meta.mail.example", "closed whatever"),
        ("imaps://mapped.mail.example", "closed whatever"),
        ("imaps://mapped-lan.mail.example", "private address"),
        ("imaps://linklocal.mail.example", "closed whatever"),
        ("imaps://several.mail.example", "10.0.0.7"),
        ("imaps://127.0.0.1", "closed whatever"),
        ("imaps://[::1]", "closed whatever"),
        ("imaps://[::ffff:169.254.169.254]", "closed whatever"),
        ("imaps://[fd00:ec2::254]", "closed whatever"),
        ("imaps://192.168.1.10", "private address"),
    ],
)
async def test_a_private_mail_host_is_refused(
    client: AsyncClient,
    admin: str,
    kube: FakeKubernetesApi,
    mail_dns: FakeResolver,
    tmp_path: Path,
    value: str,
    said: str,
) -> None:
    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    await _install(client)
    refused = await _type(client, {"imap": value})
    assert refused.status_code == 422, refused.text
    assert said in refused.text, refused.text
    assert _egress(kube) == []


@pytest.mark.parametrize("host", ["imap.vendor.example", "[2606:4700::1111]"])
async def test_the_organisations_bounds_apply_to_a_mail_host(
    client: AsyncClient,
    admin: str,
    kube: FakeKubernetesApi,
    mail_dns: FakeResolver,
    settings_env: pytest.MonkeyPatch,
    tmp_path: Path,
    host: str,
) -> None:
    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    await _install(client)
    _set(settings_env, TRANIBOR_NETWORK_INSTANCE_DENY=host.strip("[]"))
    refused = await _type(client, {"imap": f"imaps://{host}"})
    assert refused.status_code == 422, refused.text
    assert "network policy" in refused.text and host.strip("[]") in refused.text


async def test_the_two_policies_name_the_port(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, mail_dns: FakeResolver, tmp_path: Path
) -> None:
    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    await _install(client)
    assert (await _type(client, MAILBOX)).status_code == 200
    assert _egress(kube) == [DNS_RULE, _public(587, 993)], "the mail ports and nothing else"


async def test_cilium_names_the_mail_hosts_on_their_ports(
    client: AsyncClient,
    admin: str,
    kube: FakeKubernetesApi,
    mail_dns: FakeResolver,
    settings_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from tranibor_api.services.plugin_servers import use_plugin_runtime

    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    use_plugin_runtime(PluginServerRuntime(kube, "tranibor-plugins", cilium=True))
    _set(settings_env, TRANIBOR_PLUGIN_SERVERS_EGRESS="cilium")
    await _install(client)
    assert (await _type(client, MAILBOX)).status_code == 200
    hosts = [{"matchName": "imap.vendor.example"}, {"matchName": "smtp.vendor.example"}]
    assert _egress(kube) == []
    assert _egress(kube, "ciliumnetworkpolicies") == [
        {
            "toEndpoints": [
                {
                    "matchLabels": {
                        "k8s:io.kubernetes.pod.namespace": "kube-system",
                        "k8s-app": "kube-dns",
                    }
                }
            ],
            "toPorts": [{"ports": [{"port": "53", "protocol": "ANY"}], "rules": {"dns": hosts}}],
        },
        {
            "toFQDNs": hosts,
            "toPorts": [{"ports": [{"port": str(p), "protocol": "TCP"} for p in (587, 993)]}],
        },
    ]


async def test_a_listed_private_mail_server_is_opened_at_its_address_and_port(
    client: AsyncClient,
    admin: str,
    kube: FakeKubernetesApi,
    mail_dns: FakeResolver,
    settings_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _declare(tmp_path, {"mail_fields": ["imap", "smtp"]})
    await _install(client)
    _set(settings_env, TRANIBOR_PLUGIN_SERVERS_EGRESS_PRIVATE_CIDRS=json.dumps(["10.20.0.0/16"]))
    assert (await _type(client, {"smtp": "smtps://mail.lan.example"})).status_code == 200
    assert _egress(kube)[1:] == [{"to": [{"ipBlock": {"cidr": "10.20.1.5/32"}}], "ports": _tcp(465)}]


async def test_without_mail_fields_the_policy_is_the_one_it_was(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, mail_dns: FakeResolver
) -> None:
    await _install(client)
    assert (await _type(client, {"base_url": "https://api.vendor.example:8443"})).status_code == 200
    assert _egress(kube) == [DNS_RULE, _public(8443)]
