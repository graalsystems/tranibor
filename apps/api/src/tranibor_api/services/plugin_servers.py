# SPDX-License-Identifier: Apache-2.0
"""A plugin's servers: run by the platform, governed as organisation connectors (ADR 0096, S43-06).

A plugin brings code only as an MCP server image. When the plugin is installed (after the second
approval, ADR 0050), each of its servers becomes:

- an **organisation `mcp` connector named after the server** (`servicenow`), so the agent's tools are
  `<server>__<operation>`. A connector of that name the plugin does not own is a 409 before anything
  is written;
- one **`ConnectorOperation` per declared operation**, at the floor of its declaration: a read is
  allowed, a write needs an approval, and `human_approval` is never lowered (`connecteurs.human_floor`
  reads the declaration kept on the connector, not the row). A tool the server serves that its
  `operations` do not declare is refused: discovery does not add it, the broker does not offer it, a
  governed action does not play it;
- **objects in the plugins namespace** (`tranibor_adapters.plugin_servers`): the Deployment, its
  Service, its NetworkPolicy, and a Secret with the server's configuration and the bearer token the
  platform generated for it, sealed in the organisation's store (ADR 0058) under the connector's
  `_server_token` field and presented on every broker call (`TRANIBOR_SERVER_TOKEN` in the pod).

**Named instances (ADR 0224 §3).** That connector is the server's *default instance*. An administrator may
add others (`POST …/servers/{server}/instances`), each its own organisation connector with its own
configuration, sealed secrets, `_server_token`, operations and objects (`object_name(org_id, instance)`);
the default keeps the server's name, so what was installed before keeps its names. An upgrade re-applies
every instance, an uninstall removes them all, and only a named instance can be deleted alone.

The server's `config_schema` and `secret_fields` are the connector's configuration: an administrator
types them with the connector routes (secrets sealed); every change reconciles the objects, and the
digest of the Secret on the pod template rolls the Deployment. Until the configuration satisfies its
schema the Deployment has no replica and the connector says `unconfigured`.

The image follows the hosted-agent rules (ADR 0080 §8): pinned by digest (the contract), under
`TRANIBOR_PLUGIN_SERVERS_REGISTRIES`, and signed per `TRANIBOR_HOSTED_COSIGN`. Those checks read the
declared reference; the pod pulls it through `TRANIBOR_PLUGIN_SERVERS_IMAGE_MIRRORS` (S80-20), same
digest, with `TRANIBOR_PLUGIN_SERVERS_IMAGE_PULL_SECRETS`.

**The eval instance (#1372).** A server that declares its `fake` (the variables that switch it to its
seeded fake, the scenes that fake serves) is also run, where the deployment serves eval fakes
(`TRANIBOR_EVAL_FAKE_SCENES`) and only there, as a second set of objects (`fake_object`): the same image,
the fake's variables and the platform's token, no configuration, no egress at all, one replica. It is
deleted at the next reconcile once the switch is off. A connector reaches it only when the live eval
matrix's seeding bound it (`fake_scene: <scene>` in its configuration, which every API write path
refuses); without the switch that field is ignored, and the connector is the server's own instance. So
the server an organisation configured keeps serving its projects: the matrix binds only a server's
connector that nobody configured, turned on for its eval projects alone.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections.abc import Mapping
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import ConnectorTypeSpec
from tranibor_adapters.oci import RegistryError, parse_ref, under_prefix
from tranibor_adapters.plugin_servers import (
    INSTANCE_ENV,
    TOKEN_ENV,
    PluginServerClient,
    PluginServerRuntime,
    ServerDeployment,
    mirrored,
    operation_timeouts,
)
from tranibor_adapters.registry import FAKE_SCENE_FIELD, fakes_enabled
from tranibor_contracts import wire
from tranibor_contracts.wire import header
from tranibor_core.egress import MAIL_PORTS, host_port_of, mail_host_port_of
from tranibor_core.plugins import Plugin, configuration_variables
from tranibor_core.redaction import remember_secret

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import ConnectorOperation, OrgConnector, Project
from ..errors import conflict, unprocessable, upstream
from ..logging import get_logger
from ..rbac import Principal
from ..schemas.projects import MemberSecretFieldSpec, OrgConnectorServer
from ..secret_store import resolved_configuration, store_names, store_ref
from . import member_secrets
from .catalogue_rights import SELECTED_PROJECTS
from .connector_secrets import drop_replaced_store_values, put_values, require_store
from .spaces import is_space

log = get_logger(__name__)

#: The connector's secret field that holds the platform's token for the server. A leading `_` is
#: outside the field pattern of the secret routes: nobody sets or clears it but the platform.
SERVER_TOKEN_FIELD = "_server_token"  # noqa: S105 - a field name, not a secret
KIND, TYPE = "mcp", "mcp"
UNCONFIGURED, DEPLOYED, ERROR = "unconfigured", "deployed", "error"
#: The connector's status after a check that reached the server (Discover, the connector test): the
#: status column is shared by the deployment (`deployed`, `unconfigured`) and the last check (`ok`,
#: `error`), and a server that answered a check is running (#2193).
CHECKED = "ok"
#: The statuses of a server that runs: deployed with its whole configuration, or answering since.
RUNNING = frozenset({DEPLOYED, CHECKED})
_ENV = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_OVERRIDES: dict[str, Any] = {}


# -- the runtime and the transport (tests and fakes) -------------------------------------------------------


def use_plugin_runtime(runtime: PluginServerRuntime | None) -> None:
    """For tests: the runtime the servers are applied through (`None`: back to the default)."""
    _OVERRIDES.pop("runtime", None)
    if runtime is not None:
        _OVERRIDES["runtime"] = runtime


def use_plugin_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """For tests: the transport the broker's calls to a server go through (a scripted server)."""
    _OVERRIDES.pop("transport", None)
    if transport is not None:
        _OVERRIDES["transport"] = transport


def transport() -> httpx.AsyncBaseTransport | None:
    """The transport of the platform's calls to a server: a test's, else under `TRANIBOR_FAKES` the
    in-memory server of the tracker profile (`FakePluginTrackerServer`, one per process), else the
    network."""
    if "transport" in _OVERRIDES:
        found: httpx.AsyncBaseTransport = _OVERRIDES["transport"]
        return found
    if not fakes_enabled():
        return None
    fake: httpx.AsyncBaseTransport = fake_tracker_server().transport()
    if "in_process" in _OVERRIDES:
        # Servers run in-process (ADR 0218) answer on their own host; the others on the tracker's fake.
        fake = _OVERRIDES["in_process"].transport(fake)
    return fake


def in_process_servers(settings: Settings | None = None) -> Any:
    """The servers run in the API's process (ADR 0218): the operator's file read once, the process's one
    `InProcessPluginServers`. Refused outside development under the fakes (`load_registry`)."""
    if "in_process" not in _OVERRIDES:
        from tranibor_adapters.fakes.in_process_plugin_servers import InProcessPluginServers, load_registry

        settings = settings or get_settings()
        _OVERRIDES["in_process"] = InProcessPluginServers(load_registry(settings.demo_plugin_servers))
    return _OVERRIDES["in_process"]


async def stop_in_process_servers() -> None:
    """Ends the in-process servers' applications (the API's shutdown, a test's teardown) and forgets them."""
    found = _OVERRIDES.pop("in_process", None)
    if found is not None:
        await found.stop()


def fake_tracker_server() -> Any:
    """The process's `FakePluginTrackerServer` (fakes only): what a fake plugin tracker answers."""
    if "fake_tracker" not in _OVERRIDES:
        from tranibor_adapters.fakes.plugin_tracker import FakePluginTrackerServer

        _OVERRIDES["fake_tracker"] = FakePluginTrackerServer()
    return _OVERRIDES["fake_tracker"]


def runtime(settings: Settings | None = None) -> PluginServerRuntime | None:
    """Where servers run: the Kubernetes API of `plugin_servers_namespace`; in memory under
    `TRANIBOR_FAKES`; `None` when the deployment runs none (`plugin_servers: off`)."""
    if "runtime" in _OVERRIDES:
        found: PluginServerRuntime = _OVERRIDES["runtime"]
        return found
    settings = settings or get_settings()
    cilium = settings.plugin_servers_egress == "cilium"
    if fakes_enabled():
        from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi

        if "fake" not in _OVERRIDES:
            _OVERRIDES["fake"] = PluginServerRuntime(
                FakeKubernetesApi(), settings.plugin_servers_namespace, cilium=cilium
            )
        fake: PluginServerRuntime = _OVERRIDES["fake"]
        return fake
    if settings.plugin_servers != "kubernetes":
        return None
    from tranibor_adapters.executor import KubernetesClient

    return PluginServerRuntime(KubernetesClient(), settings.plugin_servers_namespace, cilium=cilium)


# -- names -------------------------------------------------------------------------------------------------


def object_name(org_id: str, instance: str) -> str:
    """One name per organisation and instance in the shared namespace, a DNS label. The default instance
    of a server is named after the server, so what was installed before named instances (ADR 0224 §3)
    keeps its objects; a named instance is named by its connector, unique among the organisation's."""
    return f"{instance[:54]}-{hashlib.sha256(org_id.encode()).hexdigest()[:8]}"


def fake_object_name(org_id: str, instance: str) -> str:
    """The name of an instance's eval instance (#1372), a DNS label beside `object_name`'s. Its digest is
    not `object_name`'s, so an instance named `<other>-fake` of the same organisation never holds the name."""
    return f"{instance[:49]}-fake-{hashlib.sha256(f'{org_id}:fake'.encode()).hexdigest()[:8]}"


def service_url(settings: Settings, name: str, port: int, path: str) -> str:
    return f"http://{name}.{settings.plugin_servers_namespace}.svc:{port}{path}"


def _operations(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(op["name"]): dict(op) for op in doc.get("operations") or []}


def _env_names(doc: dict[str, Any]) -> dict[str, str]:
    """field -> the environment variable it reaches the server as: `x-env`, else the upper-cased name."""
    return configuration_variables(doc)


def declaration(
    plugin: Plugin, doc: dict[str, Any], org_id: str, settings: Settings, instance: str | None = None
) -> dict[str, Any]:
    """What the connector keeps of a server: the floor the broker reads, and what runs it.
    `instance`: the name of the connector it declares (ADR 0224 §3); the server's own by default."""
    return declare(plugin.name, plugin.version, doc, org_id, settings, instance)


def declare(
    plugin: str, version: str, doc: dict[str, Any], org_id: str, settings: Settings, instance: str | None
) -> dict[str, Any]:
    paths = {"mcp": "/mcp", "health": "/healthz", **(doc.get("paths") or {})}
    instance = instance or str(doc["name"])
    name = object_name(org_id, instance)
    return {
        "plugin": plugin,
        "version": version,
        "server": doc["name"],
        "image": doc["image"],
        "port": int(doc["port"]),
        "paths": paths,
        "config_schema": doc.get("config_schema") or {"type": "object"},
        "secret_fields": list(doc.get("secret_fields") or []),
        # What each member types for themself (ADR 0278): never delivered to the pod, sent per call.
        "member_secret_fields": [dict(field) for field in doc.get("member_secret_fields") or []],
        # The address of the person a call is made for, to a server that asks for it (ADR 0339).
        "member_email": doc.get("member_email") is True,
        "egress": doc.get("egress") or {},
        "operations": _operations(doc),
        # The class the descriptor declares for the whole server: it wins over a `_meta` hint at discovery.
        "data_class": doc.get("data_class"),
        # The operations the platform reads a mailbox through (ADR 0395), for a server that declares them.
        **({"messages": dict(doc["messages"])} if doc.get("messages") else {}),
        # What the server is besides its operations (S43-07): a tracker, and its webhook.
        "implements": list(doc.get("implements") or []),
        "webhook": doc.get("webhook"),
        "object": name,
        **(
            _in_process_declaration(doc, name, paths["mcp"])
            if settings.demo_plugin_servers
            else {
                "url": service_url(settings, name, int(doc["port"]), paths["mcp"]),
                # How it runs on its fake for the live eval matrix (#1372), and where that instance answers.
                **_fake_declaration(doc, instance, org_id, settings, paths["mcp"]),
            }
        ),
    }


def _in_process_declaration(doc: dict[str, Any], name: str, path: str) -> dict[str, Any]:
    """A server run in the API's process (ADR 0218): answering on its own name, with the fake it declares
    (check refused a server without one) and no Deployment, no eval instance."""
    from tranibor_adapters.fakes.in_process_plugin_servers import url_of

    fake = doc.get("fake") or {}
    return {
        "in_process": True,
        "url": url_of(name, path),
        "fake": {"env": dict(fake.get("env") or {}), "scenes": list(fake.get("scenes") or ["default"])},
    }


def _fake_declaration(
    doc: dict[str, Any], instance: str, org_id: str, settings: Settings, path: str
) -> dict[str, Any]:
    fake = doc.get("fake")
    if not isinstance(fake, dict):
        return {}
    name = fake_object_name(org_id, instance)
    return {
        "fake": {"env": dict(fake.get("env") or {}), "scenes": list(fake.get("scenes") or ["default"])},
        "fake_object": name,
        "fake_url": service_url(settings, name, int(doc["port"]), path),
    }


def spec_of_connector(instance: OrgConnector) -> ConnectorTypeSpec | None:
    """A plugin server's connector is configured by the server's own schema and secret fields."""
    server = instance.plugin_server
    if server is None:
        return None
    return ConnectorTypeSpec(
        f"plugin server {server.get('plugin')}/{server.get('server')}",
        (KIND,),
        dict(server.get("config_schema") or {"type": "object"}),
        tuple(server.get("secret_fields") or ()),
    )


def console_view(instance: OrgConnector) -> OrgConnectorServer | None:
    """The server's plugin and the schema its configuration follows, as the connector routes answer it
    (S43-08): the console configures a server with its own form, not the `mcp` type's."""
    server = instance.plugin_server
    if server is None:
        return None
    return OrgConnectorServer(
        plugin=str(server.get("plugin") or ""),
        version=str(server.get("version") or ""),
        server=str(server.get("server") or instance.name),
        config_schema=dict(server.get("config_schema") or {"type": "object"}),
        secret_fields=[str(field) for field in server.get("secret_fields") or ()],
        member_secret_fields=[
            MemberSecretFieldSpec(
                name=field.name, title=field.title, description=field.description, required=field.required
            )
            for field in member_secrets.declared(instance)
        ],
    )


# -- checks before anything is written ---------------------------------------------------------------------


async def _check_image(image: str, settings: Settings) -> None:
    from .hosted_images import image_verifier

    loc = [{"loc": ["servers", "image"], "msg": image}]
    try:
        ref = parse_ref(image)
    except RegistryError as exc:
        raise unprocessable(f"the server image `{image}` cannot be used: {exc}", loc) from exc
    if not ref.digest:
        raise unprocessable(f"the server image `{image}` is not pinned by digest", loc)
    allowed = settings.plugin_servers_registries
    if not under_prefix(ref, allowed):
        known = ", ".join(allowed) or "none"
        raise unprocessable(
            f"the server image `{ref.name}` is not from a registry the operator allows for plugin servers "
            f"(TRANIBOR_PLUGIN_SERVERS_REGISTRIES: {known})",
            loc,
        )
    if settings.hosted_cosign == "off":
        return
    verdict = await image_verifier().verify(image)
    if verdict.verified:
        return
    if settings.hosted_cosign == "enforce":
        raise unprocessable(f"the server image `{image}` carries no trusted signature: {verdict.detail}", loc)
    log.warning("plugin.server.signature_unverified", image=image, detail=verdict.detail)


def _check_in_process(plugin: Plugin, settings: Settings) -> None:
    """In-process (ADR 0218): refused outside development under the fakes; each server must declare its
    `fake` and be listed in the operator's file. The image is never pulled, so it is not checked."""
    from tranibor_core.production import DemoPluginServersRefusedError, refuse_demo_plugin_servers

    try:
        refuse_demo_plugin_servers(environment=settings.env, fakes=settings.fakes)
    except DemoPluginServersRefusedError as exc:
        raise unprocessable(str(exc)) from exc
    servers = in_process_servers(settings)
    for name, doc in sorted(plugin.servers.items()):
        if not isinstance(doc.get("fake"), dict):
            raise unprocessable(
                f"the server `{name}` of `{plugin.name}` declares no `fake`: in-process, a server runs only "
                "on the fake it declares (ADR 0218)",
                [{"loc": ["servers", name, "fake"], "msg": "missing"}],
            )
        if servers.entry(plugin.name, name) is None:
            raise unprocessable(
                f"the server `{plugin.name}/{name}` is not in the TRANIBOR_DEMO_PLUGIN_SERVERS file: "
                "it names the package that serves each one (ADR 0218)"
            )


async def check(
    session: AsyncSession, org_id: str, plugin: Plugin, settings: Settings, *, replacing: str | None
) -> None:
    """Everything a plugin's servers must pass in this organisation, nothing written: the deployment
    runs servers, each image is allowed (and signed if required), each environment variable is a
    name the server may receive, and no connector the plugin does not own holds a server's name.
    `replacing`: the name of the installed plugin an upgrade replaces."""
    if not plugin.servers:
        return
    if settings.demo_plugin_servers:
        _check_in_process(plugin, settings)
    elif runtime(settings) is None:
        raise unprocessable(
            f"`{plugin.name}` brings a server and this deployment runs none "
            "(`global.plugins.servers.enabled`, TRANIBOR_PLUGIN_SERVERS)"
        )
    require_store({SERVER_TOKEN_FIELD: "-"})
    for name, doc in sorted(plugin.servers.items()):
        if not settings.demo_plugin_servers:
            await _check_image(str(doc["image"]), settings)
        for field, env in _env_names(doc).items():
            if not _ENV.match(env) or env.startswith(("TRANIBOR_", "CHOREGOS_")):  # compat-ok
                raise unprocessable(
                    f"server `{name}`: `{field}` reaches the server as `{env}`, which is not a variable it "
                    "may receive (upper case, not `TRANIBOR_*`)"
                )
        found = await _connector(session, org_id, name)
        owners = {plugin.name, *([replacing] if replacing else [])}
        declared = (found.plugin_server or {}) if found is not None else {}
        if found is not None and (
            declared.get("plugin") not in owners or (declared.get("server") or name) != name
        ):
            raise conflict(
                f"the organisation already has a connector `{name}`: the server `{name}` of `{plugin.name}` "
                "would take its name (an agent's tools are `<server>__<operation>`). "
                "Rename or delete it first"
            )


# -- install, upgrade, uninstall ---------------------------------------------------------------------------


async def _connector(session: AsyncSession, org_id: str, name: str) -> OrgConnector | None:
    found = await session.execute(
        select(OrgConnector).where(OrgConnector.org_id == org_id, OrgConnector.name == name)
    )
    return found.scalar_one_or_none()


async def connectors_of(session: AsyncSession, org_id: str, plugin: str) -> list[OrgConnector]:
    rows = await session.execute(
        select(OrgConnector).where(OrgConnector.org_id == org_id, OrgConnector.plugin_server.is_not(None))
    )
    return [c for c in rows.scalars() if (c.plugin_server or {}).get("plugin") == plugin]


def floor_policy(op: dict[str, Any]) -> str:
    """A read is allowed, a write needs an approval (ADR 0034); `human_approval` never goes lower."""
    return "allowed" if op.get("access") == "read" and not op.get("human_approval") else "approval"


async def _sync_operations(session: AsyncSession, instance: OrgConnector) -> None:
    """One row per declared operation: a new one at its floor; a kept one keeps the organisation's
    policy, groups and price, its declared access and schema follow the server; a row the server no
    longer declares goes."""
    declared = (instance.plugin_server or {}).get("operations") or {}
    rows = {
        op.name: op
        for op in (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.connector_id == instance.id)
            )
        ).scalars()
    }
    for name, op in sorted(declared.items()):
        row = rows.pop(name, None)
        if row is None:
            session.add(
                ConnectorOperation(
                    org_id=instance.org_id,
                    connector_id=instance.id,
                    name=name,
                    access=str(op["access"]),
                    policy=floor_policy(op),
                    groups=[],
                    input_schema=op.get("input_schema"),
                    description=op.get("description") or None,
                    effects=sorted(op.get("effects") or []),
                    data_class_declared=op.get("data_class"),
                )
            )
            continue
        if row.access != op["access"]:
            row.access, row.policy = str(op["access"]), floor_policy(op)
        # The declared effects are a floor (ADR 0253 §2): an upgrade adds what it declares, and keeps what
        # the organisation added.
        row.effects = sorted(set(row.effects or []) | set(op.get("effects") or []))
        row.description = op.get("description") or row.description
        # What the server declares follows its upgrade; the administrator's `data_class` is never touched.
        row.data_class_declared = op.get("data_class")
        if op.get("input_schema") is not None:
            row.input_schema = op["input_schema"]
    for row in rows.values():
        await session.delete(row)
    await session.flush()


def instance_of(row: OrgConnector) -> str | None:
    """The server a plugin's connector is an instance of (ADR 0224 §3): the declaration's `server`; a
    connector of a server's own name is its default instance. `None` for any other connector."""
    declared = row.plugin_server
    if declared is None:
        return None
    return str(declared.get("server") or row.name)


def is_default(row: OrgConnector) -> bool:
    """The instance named after its server: the one the install creates and only an uninstall removes."""
    return instance_of(row) == row.name


async def provision(
    session: AsyncSession, org_id: str, plugin: Plugin, principal: Principal, settings: Settings
) -> list[str]:
    """Each server of `plugin` as connectors of the organisation, running: the default instance created,
    or every instance (the default and the named ones, ADR 0224 §3) brought to the plugin's new
    declaration on an upgrade; a server the plugin no longer brings is removed with its instances.
    Replayed, the same rows and objects. Returns the servers' names."""
    existing = await connectors_of(session, org_id, plugin.name)
    for gone in existing:
        if instance_of(gone) not in plugin.servers:
            await remove_connector(session, gone, principal, settings)
    for name, doc in sorted(plugin.servers.items()):
        await provision_instance(session, org_id, plugin.name, plugin.version, doc, name, principal, settings)
        for named in sorted(c.name for c in existing if instance_of(c) == name and c.name != name):
            await provision_instance(
                session, org_id, plugin.name, plugin.version, doc, named, principal, settings
            )
    return sorted(plugin.servers)


async def provision_instance(  # noqa: PLR0913 - the instance, and who it is created for
    session: AsyncSession,
    org_id: str,
    plugin: str,
    version: str,
    doc: dict[str, Any],
    name: str,
    principal: Principal,
    settings: Settings,
    *,
    availability: str | None = None,
    exclusive_project: str | None = None,
    serves_as: str | None = None,
) -> OrgConnector:
    """One instance of a server (its connector `name`): created if the organisation has none of that name
    (it starts `unconfigured`), else brought to the declaration. Idempotent. The last three say who it is
    created for and are read at its creation only (ADR 0393): an upgrade never touches them. The default
    instance is open to every project, as before; a named one is born closed (`selected_projects`)."""
    decl = declare(plugin, version, doc, org_id, settings, name)
    instance = await _connector(session, org_id, name)
    if instance is None:
        store = require_store({SERVER_TOKEN_FIELD: "-"})
        prefix = f"connector/{name}"
        instance = OrgConnector(
            org_id=org_id,
            name=name,
            kind=KIND,
            type=TYPE,
            config={},
            secret_refs={SERVER_TOKEN_FIELD: store_ref(f"{prefix}/{SERVER_TOKEN_FIELD}")},
            created_by=f"plugin:{plugin}",
            catalogue_entry=f"plugin:{plugin}/{doc['name']}@{version}"[:128],
            status=UNCONFIGURED,
            plugin_server=decl,
            availability=availability or ("all_projects" if name == doc["name"] else SELECTED_PROJECTS),
            exclusive_project_id=exclusive_project,
            serves_as=serves_as,
        )
        session.add(instance)
        await session.flush()
        await put_values(
            session, store, org_id, prefix, {SERVER_TOKEN_FIELD: secrets.token_urlsafe(32)}, None
        )
        await record(
            session, principal, "org.connector.create", org_id=org_id, target_type="org_connector",
            target_id=instance.id, name=name, type=TYPE, plugin=plugin, availability=instance.availability,
            exclusive_project=exclusive_project, serves_as=serves_as,
        )  # fmt: skip
    else:
        await _drop_fake(instance, decl, settings)
        instance.plugin_server = decl
        instance.catalogue_entry = f"plugin:{plugin}/{doc['name']}@{version}"[:128]
    instance.data_class_declared = doc.get("data_class")
    await _sync_operations(session, instance)
    await reconcile(session, instance, settings)
    return instance


#: A named instance: a connector name (the connector routes' own pattern is two characters at least).
INSTANCE_NAME = re.compile(r"^[a-z][a-z0-9-]{1,47}$")

#: What the console shows of an instance, derived from the connector's status (ADR 0224 §5).
STATES = ("unconfigured", "starting", "ready", "failing")


def state_of(row: OrgConnector) -> str:
    """`unconfigured` until the configuration satisfies the schema; `starting` once deployed and not yet
    answering a check; `ready` after a check that reached the server; `failing` after one that did not."""
    if row.status == CHECKED:
        return "ready"
    if row.status == ERROR:
        return "failing"
    return "starting" if row.status == DEPLOYED else "unconfigured"


async def instances_of(session: AsyncSession, org_id: str, plugin: str, server: str) -> list[OrgConnector]:
    """The connectors that are instances of `plugin`'s `server`, the default first."""
    found = [c for c in await connectors_of(session, org_id, plugin) if instance_of(c) == server]
    return sorted(found, key=lambda c: (c.name != server, c.name))


async def add_instance(  # noqa: PLR0913 - the instance, and who it is created for
    session: AsyncSession,
    org_id: str,
    plugin: str,
    version: str,
    doc: dict[str, Any],
    name: str,
    principal: Principal,
    settings: Settings,
    *,
    availability: str | None = None,
    exclusive_project: str | None = None,
    serves_as: str | None = None,
) -> OrgConnector:
    """A named instance of an installed plugin's server (ADR 0224 §3): its own connector, `unconfigured`,
    with its own token, operations and objects. A name the organisation's connectors hold is a 409."""
    server = str(doc["name"])
    if (await _connector(session, org_id, name)) is not None:
        raise conflict(f"the organisation already has a connector `{name}`")
    if (await _connector(session, org_id, server)) is None:
        raise conflict(f"the server `{server}` of `{plugin}` has no default instance: it cannot be added to")
    await _check_reservation(session, org_id, name, availability, exclusive_project, serves_as)
    return await provision_instance(
        session,
        org_id,
        plugin,
        version,
        doc,
        name,
        principal,
        settings,
        availability=availability,
        exclusive_project=exclusive_project,
        serves_as=serves_as,
    )


async def _check_reservation(
    session: AsyncSession,
    org_id: str,
    name: str,
    availability: str | None,
    exclusive_project: str | None,
    serves_as: str | None,
) -> None:
    """What a new instance may ask (ADR 0393): a reservation to a team's project of the organisation, closed
    to every other, under a name that no other instance of that project answers to."""
    if exclusive_project is None:
        if serves_as is not None:
            raise unprocessable("`serves_as` is the name a reserved instance answers to: it needs "
                                "`exclusive_project`")  # fmt: skip
        return
    if availability == "all_projects":
        raise unprocessable("a reserved instance is never available to every project")
    project = await session.get(Project, exclusive_project)
    if project is None or project.org_id != org_id:
        raise unprocessable(f"`exclusive_project`: no such project `{exclusive_project}`")
    if is_space(project):
        raise unprocessable("`exclusive_project`: a connector is not reserved to a member's space")
    taken = {name, serves_as} - {None}
    rows = await session.execute(select(OrgConnector).where(OrgConnector.exclusive_project_id == project.id))
    for other in rows.scalars():
        if taken & {other.name, other.serves_as}:
            raise conflict(
                f"`{other.name}` is already reserved to this project and answers to that name",
                extra={"code": "connector_exclusive"},
            )


async def remove_instance(
    session: AsyncSession, instance: OrgConnector, principal: Principal, settings: Settings
) -> None:
    """A named instance: its objects, its connector, its operations and sealed values. The default
    instance goes only with the plugin (409)."""
    if is_default(instance):
        raise conflict(
            f"`{instance.name}` is the default instance of the server `{instance_of(instance)}` of "
            f"`{(instance.plugin_server or {}).get('plugin')}`: uninstall the plugin to remove it"
        )
    await remove_connector(session, instance, principal, settings)


async def _drop_fake(instance: OrgConnector, decl: dict[str, Any], settings: Settings) -> None:
    """An upgrade whose server no longer declares its `fake` deletes the eval instance the former
    declaration ran (#2195): the next reconcile only knows the new declaration, which names none."""
    found = runtime(settings)
    before = (instance.plugin_server or {}).get("fake_object")
    if found is not None and before and before != decl.get("fake_object"):
        await _apply(found.delete(str(before)), instance)


async def remove_connector(
    session: AsyncSession, instance: OrgConnector, principal: Principal, settings: Settings
) -> None:
    """Any connector for good: a plugin server's workload first, then its sealed values, then the row with its
    operations and policies. The caller checked the right."""
    found = runtime(settings)
    server = instance.plugin_server or {}
    if server.get("in_process"):
        running = _OVERRIDES.get("in_process")  # absent when the mode was switched off since
        if running is not None:
            await running.stop(str(server["object"]))
        found = None
    # The server's own objects and its eval instance's (#1372), whether or not the deployment serves
    # eval fakes today: the switch may have been on when it was created (#2195).
    for key in ("object", "fake_object"):
        if found is not None and server.get(key):
            await _apply(found.delete(str(server[key])), instance)
    await drop_replaced_store_values(session, require_store(None), instance.org_id, instance.secret_refs, {})
    await session.delete(instance)
    await session.flush()
    await record(
        session, principal, "org.connector.delete", org_id=instance.org_id, target_type="org_connector",
        target_id=instance.id, name=instance.name, plugin=server.get("plugin"),
    )  # fmt: skip


async def deprovision(
    session: AsyncSession, org_id: str, plugin: str, principal: Principal, settings: Settings
) -> list[str]:
    """Uninstall: each server's objects (its eval instance's too) deleted, its connector with its
    operations and sealed values."""
    removed = []
    for instance in await connectors_of(session, org_id, plugin):
        removed.append(instance.name)
        await remove_connector(session, instance, principal, settings)
    return sorted(removed)


# -- the objects -------------------------------------------------------------------------------------------


def _env_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
        return ",".join(str(v) for v in value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value)


def _egress_read(
    server: dict[str, Any], config: dict[str, Any]
) -> tuple[tuple[tuple[str, int], ...], list[tuple[str, str]]]:
    """What the configuration opens, and what it asks that stays closed: `(field, why)`, never the value,
    which may hold a password."""
    egress = server.get("egress") or {}
    found: set[tuple[str, int]] = {(str(h).lower(), 443) for h in egress.get("hosts") or []}
    refused: list[tuple[str, str]] = []
    for field in egress.get("from_fields") or []:
        hp = host_port_of(config.get(field))
        if hp is None:
            continue
        if hp[1] in MAIL_PORTS:
            refused.append(
                (str(field), f"port {hp[1]} is a mail port, which this field does not open (ADR 0395)")
            )
        else:
            found.add(hp)
    for field in egress.get("mail_fields") or []:
        if config.get(field) in (None, ""):
            continue
        try:
            found.add(mail_host_port_of(config[field]))
        except ValueError as bad:
            refused.append((str(field), str(bad)))
    return tuple(sorted(found)), refused


def egress_of(server: dict[str, Any], config: dict[str, Any]) -> tuple[tuple[str, int], ...]:
    """The (host, port) the server may reach: the hosts of its `from_fields` (never on a mail port) and of
    its `mail_fields` (on a mail port only), or its fixed `hosts`."""
    return _egress_read(server, config)[0]


def _where(path: Any) -> str:
    return "/".join(str(p) for p in path)


def _rule_of(error: Any) -> str:
    """What an error says of its rule, from the rule alone: never the value, which may be a secret."""
    rule, wanted = error.validator, error.validator_value
    if rule == "enum" and isinstance(wanted, list):
        return "must be one of " + ", ".join(str(v) for v in wanted)
    if rule == "type":
        kinds = wanted if isinstance(wanted, list) else [wanted]
        return "must be of type " + " or ".join(str(k) for k in kinds)
    if rule == "const":
        return "has a fixed value that this one is not"
    if rule == "minItems":
        return f"at least {wanted} item{'' if wanted == 1 else 's'}"
    if rule == "maxItems":
        return f"at most {wanted} item{'' if wanted == 1 else 's'}"
    if rule == "minLength":
        return f"at least {wanted} character{'' if wanted == 1 else 's'}"
    if rule == "maxLength":
        return f"at most {wanted} character{'' if wanted == 1 else 's'}"
    if rule == "pattern":
        return "does not match the expected pattern"
    if rule == "format":
        return f"is not a valid {wanted}"
    if rule in {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}:
        return f"breaks its {rule} of {wanted}"
    if rule == "uniqueItems":
        return "has duplicate items"
    return f"breaks the rule `{rule}`"


def configuration_problems(server: dict[str, Any], config: dict[str, Any], *, partial: bool) -> list[str]:
    """What the configuration breaks of the server's schema, in words that name the field; `partial`:
    required fields not asked.

    The configuration an install reconciles is the resolved one, secrets included, so a message never
    carries a value (`e.message` would quote it): the field and the rule only. A missing secret is
    named apart from the settings, because it is sealed, not typed in the form."""
    import jsonschema

    schema = dict(server.get("config_schema") or {"type": "object"})
    if partial:
        schema.pop("required", None)
    secrets = {str(f) for f in server.get("secret_fields") or ()}
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    missing: dict[str, tuple[list[str], list[str]]] = {}
    found: list[tuple[str, str]] = []
    for e in validator.iter_errors(config):
        path = _where(e.absolute_path)
        if e.validator == "required" and isinstance(e.instance, dict):
            fields, sealed = missing.setdefault(path, ([], []))
            for name in e.validator_value:
                if name not in e.instance:
                    bucket = sealed if (not path and name in secrets) else fields
                    if name not in bucket:
                        bucket.append(str(name))
        elif e.validator == "additionalProperties" and isinstance(e.instance, dict):
            props = set((e.schema.get("properties") or {}).keys())
            unknown = sorted(str(k) for k in e.instance if k not in props)
            found.append((path, "unknown field(s) " + ", ".join(unknown)))
        else:
            found.append((path, _rule_of(e)))
    lines: list[tuple[str, str]] = []
    for path, (fields, sealed) in missing.items():
        parts = []
        if fields:
            parts.append("missing " + ", ".join(fields))
        if sealed:
            parts.append("secrets not set: " + ", ".join(sealed))
        if parts:
            lines.append((path, "; ".join(parts)))
    lines.extend(found)
    lines.sort(key=lambda pair: (pair[0], pair[1]))
    return [f"{path}: {text}" if path else text for path, text in lines]


async def check_egress(session: AsyncSession, instance: OrgConnector, config: dict[str, Any]) -> None:
    """At configuration: every address is one the server's rule can open (422 otherwise); every host passes
    the organisation's network bounds (ADR 0070): a deny wins, an allowed set bounds it; and none resolves
    to an address that is closed (ADR 0096 §8) unless the deployment lists its range for the organisation
    (ADR 0224 §6a)."""
    from .platform_network import check_platform_host
    from .private_egress import check_hosts

    server = instance.plugin_server or {}
    hosts, refused = _egress_read(server, config)
    if refused:
        raise unprocessable(
            f"server `{instance.name}`: " + "; ".join(f"{field}: {why}" for field, why in refused),
            [{"loc": ["body", "config"], "msg": f"{field}: {why}"} for field, why in refused],
        )
    for host, port in hosts:
        # A mail host is judged like an HTTPS one; an IPv6 literal needs its brackets to be read as one.
        address = f"[{host}]" if ":" in host else host
        await check_platform_host(
            session, instance.org_id, f"https://{address}:{port}", f"server `{instance.name}`"
        )
    # What a host resolves to: a private range the deployment lists for the organisation is admitted
    # (ADR 0224 §6a); any other private, link-local or metadata address is refused.
    await check_hosts(session, instance.org_id, hosts, f"server `{instance.name}`")


async def _server_token(session: AsyncSession, instance: OrgConnector, *, mint_missing: bool) -> str:
    """The platform's bearer token for a plugin's server, read from the organisation's store.

    `mint_missing`: a token the store no longer holds while the connector still names it is minted again
    and stored under the same name, as the first configuration does (#2396), instead of a refusal nobody
    can clear (a leading `_` is outside the secret routes). It happens when the store forgets and the
    database does not: in a demonstration the store is the process's memory, and an API restart empties
    it. Nobody but the platform holds the token, so a new one is only handed to the server by whoever
    asks for it (a reconcile, an in-process start); any other caller passes `False`."""
    from tranibor_core.secrets import SecretNotFound

    ref = (instance.secret_refs or {})[SERVER_TOKEN_FIELD]
    refs = {SERVER_TOKEN_FIELD: ref}
    try:
        resolved = await resolved_configuration(session, instance.org_id, KIND, TYPE, {}, refs)
        return str(resolved[SERVER_TOKEN_FIELD])
    except SecretNotFound:
        name = store_names(refs).get(SERVER_TOKEN_FIELD)
        if not mint_missing or name is None or not name.endswith(f"/{SERVER_TOKEN_FIELD}"):
            raise
    token = secrets.token_urlsafe(32)
    store = require_store({SERVER_TOKEN_FIELD: token})
    await put_values(
        session, store, instance.org_id, name.removesuffix(f"/{SERVER_TOKEN_FIELD}"),
        {SERVER_TOKEN_FIELD: token}, None,
    )  # fmt: skip
    remember_secret(token)
    log.warning(
        "plugin.server.token_minted_again", org_id=instance.org_id, connector=instance.name,
        reason="the store holds no value for the connector's token (an API restart in a demonstration)",
    )  # fmt: skip
    return token


async def _apply(awaitable: Any, instance: OrgConnector) -> None:
    from tranibor_adapters.errors import UpstreamError

    try:
        await awaitable
    except (UpstreamError, httpx.HTTPError) as exc:
        raise upstream("kubernetes", f"the server `{instance.name}` cannot be applied: {exc}") from exc


async def _configuration(session: AsyncSession, instance: OrgConnector) -> dict[str, Any]:
    """The server's settings and secrets, resolved; `SecretNotFound` when one it names is not there."""
    refs = {f: r for f, r in (instance.secret_refs or {}).items() if f != SERVER_TOKEN_FIELD}
    return await resolved_configuration(session, instance.org_id, KIND, TYPE, instance.config, refs)


def _problems(server: dict[str, Any], resolved: dict[str, Any]) -> list[str]:
    names = _env_names(server)
    return configuration_problems(server, {k: v for k, v in resolved.items() if k in names}, partial=False)


async def what_it_lacks(session: AsyncSession, instance: OrgConnector) -> list[str]:
    """What keeps the server from running: a setting or a secret that is missing or breaks its schema."""
    from tranibor_core.secrets import SecretNotFound

    try:
        resolved = await _configuration(session, instance)
    except SecretNotFound as missing:
        return [str(missing)]
    return _problems(instance.plugin_server or {}, resolved)


def incomplete(problems: list[str]) -> str:
    """The words of an `unconfigured` connector."""
    return ("configuration incomplete: " + "; ".join(problems))[:1000]


async def reconcile(session: AsyncSession, instance: OrgConnector, settings: Settings | None = None) -> str:
    """The server's objects as its declaration and configuration say: idempotent. Returns the status
    (`deployed`, or `unconfigured` while the configuration does not satisfy the schema: no replica)."""
    settings = settings or get_settings()
    server = instance.plugin_server
    found = runtime(settings)
    if server is None or (found is None and not server.get("in_process")):
        return instance.status
    from tranibor_core.secrets import SecretNotFound

    try:
        # Reconciling hands the token to the server, so a lost one is minted again here (#2396).
        token = await _server_token(session, instance, mint_missing=True)
        resolved = await _configuration(session, instance)
    except SecretNotFound as missing:
        raise unprocessable(
            f"the server `{instance.name}` cannot read its configuration: {missing}"
        ) from missing
    if server.get("in_process"):
        # No Deployment: the application starts now, so that a package that cannot be imported fails the
        # install. Its fake needs no configuration, which is not read (ADR 0218).
        await _start_in_process(server, token, settings, instance.name)
        instance.status, instance.last_error = DEPLOYED, None
        await session.flush()
        return instance.status
    assert found is not None
    names = _env_names(server)
    env = {names[f]: _env_value(v) for f, v in resolved.items() if f in names and v is not None}
    env[TOKEN_ENV] = token
    env[INSTANCE_ENV] = instance.name
    problems = _problems(server, resolved)
    from .private_egress import admitted_targets

    hosts, refused = _egress_read(server, resolved)
    # A value stored before its field was held to this form (an upgrade): the server waits for a new one.
    problems += [f"{field}: {why}" for field, why in refused]
    d = ServerDeployment(
        name=str(server["object"]),
        namespace=settings.plugin_servers_namespace,
        image=mirrored(str(server["image"]), settings.plugin_servers_image_mirrors),
        port=int(server["port"]),
        health_path=str(server["paths"]["health"]),
        env=env,
        # `tranibor.dev/*` only since 0.34.0 (ADR 0226, R7): the server's pods roll once on the upgrade.
        labels={
            "app.kubernetes.io/name": "choregos-plugin-server",
            "app.kubernetes.io/managed-by": "choregos-api",
            wire.label("plugin"): str(server["plugin"]),
            wire.label("server"): str(server["server"]),
            wire.label("org"): instance.org_id,
            **({} if is_default(instance) else {wire.label("instance"): instance.name}),
        },
        replicas=0 if problems else 1,
        runtime_class=settings.plugin_servers_runtime_class or None,
        cpu=settings.plugin_servers_cpu,
        memory=settings.plugin_servers_memory,
        api_namespace=settings.plugin_servers_api_namespace,
        egress=hosts,
        private_egress=await admitted_targets(session, instance.org_id, hosts, settings),
        egress_mode=settings.plugin_servers_egress,
        image_pull_secrets=tuple(settings.plugin_servers_image_pull_secrets),
        dns=settings.dns_policy,
    )
    await _apply(found.apply(d), instance)
    await _reconcile_fake(found, instance, server, token, settings)
    instance.status = UNCONFIGURED if problems else DEPLOYED
    instance.last_error = incomplete(problems) if problems else None
    await session.flush()
    return instance.status


def fake_deployment(
    server: dict[str, Any], org_id: str, token: str, settings: Settings, instance: str | None = None
) -> ServerDeployment:
    """A server's eval instance (#1372): its image with its fake's variables and the platform's token,
    nothing of the configuration, no egress, one replica."""
    fake = server.get("fake") or {}
    env = {str(k): str(v) for k, v in (fake.get("env") or {}).items()}
    env[TOKEN_ENV] = token
    env[INSTANCE_ENV] = instance or str(server["server"])
    return ServerDeployment(
        name=str(server["fake_object"]),
        namespace=settings.plugin_servers_namespace,
        image=mirrored(str(server["image"]), settings.plugin_servers_image_mirrors),
        port=int(server["port"]),
        health_path=str(server["paths"]["health"]),
        env=env,
        labels={
            "app.kubernetes.io/name": "choregos-plugin-server",
            "app.kubernetes.io/managed-by": "choregos-api",
            wire.label("plugin"): str(server["plugin"]),
            wire.label("server"): str(server["server"]),
            wire.label("org"): org_id,
            wire.label("fake"): "true",
        },
        replicas=1,
        runtime_class=settings.plugin_servers_runtime_class or None,
        cpu=settings.plugin_servers_cpu,
        memory=settings.plugin_servers_memory,
        api_namespace=settings.plugin_servers_api_namespace,
        egress=(),
        egress_mode=settings.plugin_servers_egress,
        image_pull_secrets=tuple(settings.plugin_servers_image_pull_secrets),
        dns=settings.dns_policy,
    )


async def _reconcile_fake(
    found: PluginServerRuntime, instance: OrgConnector, server: dict[str, Any], token: str, settings: Settings
) -> None:
    """The eval instance of a server that declares its fake: running where the deployment serves eval
    fakes, deleted everywhere else (an absent one is already deleted)."""
    from tranibor_adapters.fakes.scenes import eval_fake_scenes_allowed

    if not server.get("fake_object"):
        return
    if eval_fake_scenes_allowed():
        await _apply(
            found.apply(fake_deployment(server, instance.org_id, token, settings, instance.name)), instance
        )
    else:
        await _apply(found.delete(str(server["fake_object"])), instance)


# -- the broker's client -----------------------------------------------------------------------------------


def bound_fake(instance: OrgConnector) -> str | None:
    """The scene a plugin server's connector is bound to on its eval instance (#1372): `fake_scene` in
    its configuration, written by the live eval matrix's seeding only, honoured where the deployment
    serves eval fakes and the server declares that scene; `None` otherwise — the connector is then the
    server's own instance."""
    from tranibor_adapters.fakes.plugin_servers import bound_plugin_fake

    server = instance.plugin_server
    if server is None or not server.get("fake_url"):
        return None
    return bound_plugin_fake(server, instance.config)


def refuse_fake_binding(config: dict[str, Any]) -> None:
    """No declaration or edit binds a plugin server's connector to its eval instance (#1372): only the
    live eval matrix's seeding writes `fake_scene`, as for a connector on a scene (S57-11a)."""
    if FAKE_SCENE_FIELD in config:
        raise unprocessable(
            f"`{FAKE_SCENE_FIELD}` binds a server's connector to its eval instance for the live eval matrix "
            "(#1372): only the matrix's seeding writes it, never a declaration or an edit",
            [{"loc": ["body", "config", FAKE_SCENE_FIELD], "msg": "refused"}],
        )


async def server_endpoint(session: AsyncSession, instance: OrgConnector) -> tuple[str, str] | None:
    """`(url, bearer token)` of a plugin's server — of its eval instance for a connector the live eval
    matrix bound to it (`bound_fake`); `None` for any other connector."""
    server = instance.plugin_server
    if server is None:
        return None
    url = str(server["fake_url"]) if bound_fake(instance) is not None else str(server["url"])
    # An in-process server is started below with the token read here, so a lost one may be minted again;
    # a Deployment holds the token it was applied with, and only a reconcile hands it a new one.
    token = await _server_token(session, instance, mint_missing=bool(server.get("in_process")))
    if server.get("in_process"):
        # Started again after a restart of the process, which forgot it (a replay with the same token: no-op).
        await _start_in_process(server, token, get_settings(), instance.name)
    return url, token


async def _start_in_process(
    server: dict[str, Any], token: str, settings: Settings, instance: str | None = None
) -> None:
    from tranibor_adapters.errors import ConfigurationError

    servers = in_process_servers(settings)
    entry = servers.entry(str(server["plugin"]), str(server["server"]))
    if entry is None:
        raise unprocessable(
            f"the server `{server['plugin']}/{server['server']}` is not in the "
            "TRANIBOR_DEMO_PLUGIN_SERVERS file"
        )
    try:
        env = {**server["fake"]["env"], INSTANCE_ENV: instance or str(server["server"])}
        await servers.ensure(str(server["object"]), entry, env, token)
    except ConfigurationError as exc:
        raise unprocessable(str(exc)) from exc


#: The header of the person's `user_consent` token: the new name only since 0.34.0 (ADR 0226, R7).
USER_TOKEN_HEADER = header("User-Token")


async def plugin_client(
    session: AsyncSession,
    instance: OrgConnector,
    *,
    bearer: str | None = None,
    user_token: str | None = None,
    member_headers: Mapping[str, str] | None = None,
) -> PluginServerClient | None:
    """The client of a plugin's server, with its bearer token; `None` for any other connector.

    `bearer`: the person's exchanged token for one call (ADR 0135), which replaces the server's own.
    `user_token`: the person's `user_consent` token for one call, sent in `X-Tranibor-User-Token` NEXT TO
    the platform's token, which still authenticates Tranibor to the server.

    `member_headers` (ADR 0278): the member's own secrets for this call, already built by
    `member_secrets.headers_for`, sent next to whichever token authenticates the platform."""
    carried = {**(member_headers or {})}
    # What each operation declares it may take (#2501): its calls wait that long, the others 30 s.
    timeouts = operation_timeouts((instance.plugin_server or {}).get("operations") or {})
    if bearer is not None and instance.plugin_server is not None:
        url = str(
            instance.plugin_server["fake_url"] if bound_fake(instance) else instance.plugin_server["url"]
        )
        return PluginServerClient(
            url, token=bearer, transport=transport(), headers=carried or None, operation_timeouts=timeouts
        )
    endpoint = await server_endpoint(session, instance)
    if endpoint is None:
        return None
    if user_token:
        carried[USER_TOKEN_HEADER] = user_token
    return PluginServerClient(
        endpoint[0],
        token=endpoint[1],
        transport=transport(),
        headers=carried or None,
        operation_timeouts=timeouts,
    )


async def connector_client(
    session: AsyncSession,
    instance: OrgConnector,
    *,
    bearer: str | None = None,
    user_token: str | None = None,
    member_headers: Mapping[str, str] | None = None,
) -> Any:
    """The client the platform calls an organisation connector with: a plugin's server through its
    Service and bearer token; any other through its type's adapter, its secrets resolved here.

    A connector the live eval matrix declared on a fake's scene (`fake_scene`, S57-11a) is served by
    that scene, built anew, when the deployment serves eval fakes (`TRANIBOR_EVAL_FAKE_SCENES`); the API
    refuses the field on every declaration and edit, so no other connector carries it.

    `bearer` (ADR 0135): the person's exchanged token, for this call only. It is the connector's bearer in
    place of its own token, which is not even resolved."""
    client = await plugin_client(
        session, instance, bearer=bearer, user_token=user_token, member_headers=member_headers
    )
    if client is not None:
        return client
    if user_token is not None:  # a source that is not a plugin's server takes the person's token as bearer
        bearer = user_token
    from tranibor_adapters import build
    from tranibor_adapters.fakes.scenes import bound_scene

    if (bound := bound_scene(instance.kind, instance.config)) is not None:
        return bound.connector

    from .platform_network import with_identity

    refs = instance.secret_refs
    if bearer is not None:
        refs = {name: ref for name, ref in (refs or {}).items() if name != "token"}
    config = await resolved_configuration(
        session, instance.org_id, instance.kind, instance.type, instance.config, refs
    )
    if bearer is not None:
        config = {**config, "token": bearer, "auth_scheme": "bearer", "auth_header": "Authorization"}
    return build(instance.kind, instance.type, await with_identity(session, instance.org_id, config))


__all__ = [
    "CHECKED",
    "DEPLOYED",
    "INSTANCE_ENV",
    "INSTANCE_NAME",
    "RUNNING",
    "SERVER_TOKEN_FIELD",
    "STATES",
    "UNCONFIGURED",
    "add_instance",
    "bound_fake",
    "check",
    "check_egress",
    "configuration_problems",
    "connector_client",
    "connectors_of",
    "declaration",
    "deprovision",
    "egress_of",
    "fake_deployment",
    "fake_object_name",
    "fake_tracker_server",
    "floor_policy",
    "in_process_servers",
    "instance_of",
    "instances_of",
    "is_default",
    "object_name",
    "plugin_client",
    "provision",
    "reconcile",
    "refuse_fake_binding",
    "remove_instance",
    "runtime",
    "server_endpoint",
    "spec_of_connector",
    "state_of",
    "stop_in_process_servers",
    "transport",
    "use_plugin_runtime",
    "use_plugin_transport",
]
