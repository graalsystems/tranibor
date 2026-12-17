# SPDX-License-Identifier: Apache-2.0
"""A plugin's MCP server, as the platform runs it in Kubernetes (ADR 0096, plan S43 Decision 2).

`server_manifests` turns one server into the objects that run it in the plugins namespace, and
`PluginServerRuntime` applies them through the same `KubernetesClient` the executors use (fake:
`FakeKubernetesApi`). Applying is idempotent: an absent object is created, a present one replaced, so
replaying an install, an upgrade or a configuration change converges on the same objects.

What runs:

- a **Secret** with the server's configuration as environment variables and the platform's bearer
  token (`TRANIBOR_SERVER_TOKEN`), the server refusing any call without it. During ADR 0176's R4 window
  every `TRANIBOR_*` variable of the Secret is also given under its former `CHOREGOS_*` name
  (`with_legacy`): a server image is third-party code on its own release cycle, and one published before
  the rename reads only the former name (#2191);
- a **Deployment** of one replica (none while the configuration is incomplete), the image pinned by
  digest, non-root, read-only root filesystem, no ServiceAccount token, capabilities dropped,
  resource limits, the RuntimeClass the deployment names (gVisor), the pull secrets the deployment
  names. The digest of the Secret's data is an annotation of the pod template: changing the
  configuration rolls the pods;
- a **Service** in front of it, which only the platform's own processes call;
- a **NetworkPolicy**: ingress, on the server's port, from the pods of the platform's processes that call
  a server (`CALLERS`): the API, and the orchestrator's workers, which build a project's adapters (a
  `tracker/plugin` reads and writes through the server, #2192) and play a governed action's
  `connector.call` effect; never a runner. Egress to DNS (the cluster's resolver, the chart's
  `networkPolicies.dns` as `TRANIBOR_DNS_POLICY`, #2277) and, by default, to public addresses on the
  ports of the hosts its configuration names. Kubernetes cannot name a host: with `egress="cilium"` a
  `CiliumNetworkPolicy` narrows egress to those exact names (`toFQDNs`) and DNS to the lookups of those
  names (an L7 `dns` rule), and the NetworkPolicy opens no egress at all: Cilium unions policies, and a
  plain DNS allow beside the L7 rule would let the server resolve any name (a channel out, ADR 0096 §8
  as amended by S80-20b).
  Amended by ADR 0224 §6a: a host that resolves into a private range the deployment lists for the
  organisation (`private_egress`) is opened by its exact address and port (an `ipBlock` /32 rule, or
  `toCIDR` with Cilium), and leaves the public rule; the default exception list is unchanged.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from tranibor_contracts.env import with_legacy
from tranibor_core.dns_policy import UPSTREAM, DnsPolicy, cilium_rules, network_policy_rule

from .executor.tekton import CORE_API, KubernetesClient
from .mcp.client import McpClient
from .oci.registry import check_mirrors, parse_ref

APPS_API = "/apis/apps/v1"
NETWORKING_API = "/apis/networking.k8s.io/v1"
CILIUM_API = "/apis/cilium.io/v2"
#: The variable the server reads its bearer token from; it refuses `/mcp` without it (docs/plugins.md).
#: The Secret also carries it under its former name until ADR 0176's R4 window closes (`_secret`).
TOKEN_ENV = "TRANIBOR_SERVER_TOKEN"  # noqa: S105 - a variable name, not a secret
#: The instance a pod is (ADR 0224 §3): the connector's name; the default instance reads the server's name.
#: Reserved like the token: no configuration reaches the server under a `TRANIBOR_*` name.
INSTANCE_ENV = "TRANIBOR_INSTANCE_NAME"
CONFIG_DIGEST = "choregos.dev/config-digest"
APP_NAME = "choregos-plugin-server"
#: The `app.kubernetes.io/name` of every pod that calls a plugin server (`PluginServerClient`): the API
#: (the broker, discovery, the connector test, the webhook) and the orchestrator's workers of every queue
#: (each activity builds the project's adapters, a `tracker/plugin` among them, and the `orchestrator`
#: queue plays a governed action's `connector.call`). A runner (`*-runner`) is never one (#2192). Both values
#: of each for the window of ADR 0226 (R9b): the chart's pods carry the former by default and the new under
#: `global.labelValues: tranibor`, and a server's policy must admit its callers either way.
CALLERS = ("tranibor-api", "choregos-api", "tranibor-orchestrator", "choregos-orchestrator")
#: Addresses a server never reaches by the default NetworkPolicy: the cluster's, the node's, the
#: cloud's metadata endpoint. Its egress is the internet, on the ports its configuration names.
#: The longest a plugin server's operation may declare it waits for one call (`timeout_s` of
#: `plugin-server.schema.json`, #2501); the schema refuses more, and a stored declaration is held to it.
OPERATION_TIMEOUT_MAX_S = 300.0
PRIVATE_RANGES = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10")

EgressMode = Literal["networkpolicy", "cilium"]


@dataclass(frozen=True)
class ServerDeployment:
    """One server of one organisation, everything its objects need."""

    name: str
    namespace: str
    image: str
    port: int
    health_path: str
    #: the Secret's data: the token and the configuration, as environment variables
    env: dict[str, str]
    labels: dict[str, str]
    replicas: int = 1
    runtime_class: str | None = None
    cpu: str = "500m"
    memory: str = "512Mi"
    #: the namespace of the platform's pods, the only ones admitted (`kubernetes.io/metadata.name`)
    api_namespace: str = ""
    #: the `app.kubernetes.io/name` of the pods admitted there
    callers: tuple[str, ...] = CALLERS
    #: (host, port) the server may reach, derived from its configuration
    egress: tuple[tuple[str, int], ...] = ()
    #: (host, address, port): the addresses of `egress` hosts inside a private range the deployment lists
    #: for the organisation (ADR 0224 §6a), resolved when the server was provisioned. Opened exactly, one
    #: address and one port each, beside the public internet; their hosts leave the public rule.
    private_egress: tuple[tuple[str, str, int], ...] = ()
    egress_mode: EgressMode = "networkpolicy"
    #: Secrets of the namespace the kubelet pulls the image with (a private mirror)
    image_pull_secrets: tuple[str, ...] = ()
    #: The cluster's resolver, the chart's `networkPolicies.dns` (`TRANIBOR_DNS_POLICY`, #2277)
    dns: DnsPolicy = UPSTREAM

    @property
    def config_digest(self) -> str:
        canonical = json.dumps(self.env, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


def _meta(d: ServerDeployment) -> dict[str, Any]:
    return {"name": d.name, "namespace": d.namespace, "labels": dict(d.labels)}


def _secret(d: ServerDeployment) -> dict[str, Any]:
    # Both names of each platform variable (ADR 0176 R4): the core renamed what it writes, a server
    # image published before the rename still reads the former name, and it is not the core's to move.
    env = with_legacy(d.env)
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": _meta(d),
        "type": "Opaque",
        "data": {k: base64.b64encode(v.encode()).decode() for k, v in sorted(env.items())},
    }


def _deployment(d: ServerDeployment) -> dict[str, Any]:
    selector = {"app.kubernetes.io/instance": d.name}
    pod: dict[str, Any] = {
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "securityContext": {
            "runAsNonRoot": True,
            "runAsUser": 65532,
            "runAsGroup": 65532,
            "fsGroup": 65532,
            "seccompProfile": {"type": "RuntimeDefault"},
        },
        "containers": [
            {
                "name": "server",
                "image": d.image,
                "imagePullPolicy": "IfNotPresent",
                "ports": [{"name": "mcp", "containerPort": d.port, "protocol": "TCP"}],
                "envFrom": [{"secretRef": {"name": d.name}}],
                "resources": {
                    "requests": {"cpu": "50m", "memory": "64Mi"},
                    "limits": {"cpu": d.cpu, "memory": d.memory},
                },
                "securityContext": {
                    "allowPrivilegeEscalation": False,
                    "readOnlyRootFilesystem": True,
                    "runAsNonRoot": True,
                    "capabilities": {"drop": ["ALL"]},
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "readinessProbe": {"httpGet": {"path": d.health_path, "port": "mcp"}, "periodSeconds": 10},
                "livenessProbe": {
                    "httpGet": {"path": d.health_path, "port": "mcp"},
                    "periodSeconds": 30,
                    "failureThreshold": 4,
                },
                "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],  # noqa: S108 - an emptyDir
            }
        ],
        "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "64Mi"}}],
    }
    if d.runtime_class:
        pod["runtimeClassName"] = d.runtime_class
    if d.image_pull_secrets:
        pod["imagePullSecrets"] = [{"name": name} for name in d.image_pull_secrets]
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": _meta(d),
        "spec": {
            "replicas": d.replicas,
            "selector": {"matchLabels": selector},
            "template": {
                "metadata": {
                    "labels": {**d.labels, **selector},
                    "annotations": {CONFIG_DIGEST: d.config_digest},
                },
                "spec": pod,
            },
        },
    }


def _service(d: ServerDeployment) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": _meta(d),
        "spec": {
            "selector": {"app.kubernetes.io/instance": d.name},
            "ports": [{"name": "mcp", "port": d.port, "targetPort": "mcp", "protocol": "TCP"}],
        },
    }


def _ports(egress: Iterable[tuple[str, int]]) -> list[dict[str, Any]]:
    return [{"protocol": "TCP", "port": p} for p in sorted({port for _, port in egress})]


def _host_cidr(address: str) -> str:
    return f"{address}/{128 if ':' in address else 32}"


def _public(d: ServerDeployment) -> tuple[tuple[str, int], ...]:
    """The hosts that stay on the public rule: a host admitted at a private address is not one (its port
    would otherwise open to the internet too)."""
    private_hosts = {host for host, _, _ in d.private_egress}
    return tuple((h, p) for h, p in d.egress if h not in private_hosts)


def _private_targets(d: ServerDeployment) -> dict[str, list[int]]:
    """address -> its ports, sorted: one rule per address."""
    found: dict[str, set[int]] = {}
    for _, address, port in d.private_egress:
        found.setdefault(address, set()).add(port)
    return {a: sorted(found[a]) for a in sorted(found)}


def _network_policy(d: ServerDeployment) -> dict[str, Any]:
    names = {"key": "app.kubernetes.io/name", "operator": "In", "values": list(d.callers)}
    source: dict[str, Any] = {"podSelector": {"matchExpressions": [names]}}
    source["namespaceSelector"] = (
        {"matchLabels": {"kubernetes.io/metadata.name": d.api_namespace}} if d.api_namespace else {}
    )
    egress: list[dict[str, Any]] = []
    if d.egress and d.egress_mode == "networkpolicy":
        egress.append(network_policy_rule(d.dns, tcp=True))
        public = _public(d)
        if public:
            egress.append(
                {
                    "to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": list(PRIVATE_RANGES)}}],
                    "ports": _ports(public),
                }
            )
        for address, ports in _private_targets(d).items():
            egress.append(
                {
                    "to": [{"ipBlock": {"cidr": _host_cidr(address)}}],
                    "ports": [{"protocol": "TCP", "port": p} for p in ports],
                }
            )
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": _meta(d),
        "spec": {
            "podSelector": {"matchLabels": {"app.kubernetes.io/instance": d.name}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [{"from": [source], "ports": [{"protocol": "TCP", "port": d.port}]}],
            "egress": egress,
        },
    }


def _dns_names(d: ServerDeployment) -> list[str]:
    """The names the pod may look up: the configured hosts, but not an address literal that is admitted
    privately (it is opened as a CIDR and needs no lookup)."""
    from .private_egress import is_literal

    private_hosts = {host for host, _, _ in d.private_egress}
    return sorted({h for h, _ in d.egress if not (h in private_hosts and is_literal(h))})


def _cilium_policy(d: ServerDeployment) -> dict[str, Any]:
    names = _dns_names(d)
    rules: list[dict[str, Any]] = cilium_rules(d.dns, names) if names else []
    public = _public(d)
    if public:
        rules.append(
            {
                "toFQDNs": [{"matchName": host} for host in sorted({h for h, _ in public})],
                "toPorts": [{"ports": [{"port": str(p["port"]), "protocol": "TCP"} for p in _ports(public)]}],
            }
        )
    # A name admitted at a private address is opened by its address: the exact CIDR and port, not a name.
    for address, ports in _private_targets(d).items():
        rules.append(
            {
                "toCIDR": [_host_cidr(address)],
                "toPorts": [{"ports": [{"port": str(p), "protocol": "TCP"} for p in ports]}],
            }
        )
    return {
        "apiVersion": "cilium.io/v2",
        "kind": "CiliumNetworkPolicy",
        "metadata": _meta(d),
        "spec": {
            "endpointSelector": {"matchLabels": {"app.kubernetes.io/instance": d.name}},
            "egress": rules,
        },
    }


def mirrored(image: str, mirrors: dict[str, str]) -> str:
    """The reference the pod pulls for the declared `image`: the longest prefix of `mirrors` it sits
    under (matched by path segment, as `under_prefix` does) replaced by its mirror, the rest of the
    reference (repository, digest) unchanged; without a matching prefix, `image` itself.

    Only the pull goes through the mirror. The checks (allowlist, digest, signature) are made on the
    declared reference, and the digest pins the content the mirror serves to the one that was signed:
    a mirror that served anything else would fail the pull, not run another image. A reference that
    does not name its registry (`python@sha256:…`) is never mirrored."""
    name = parse_ref(image).name
    bare = {k.strip().rstrip("/"): v.strip().rstrip("/") for k, v in mirrors.items()}
    for prefix in sorted(bare, key=len, reverse=True):
        if prefix and (name == prefix or name.startswith(prefix + "/")) and image.startswith(name):
            pulled = bare[prefix] + name[len(prefix) :] + image[len(name) :]
            parse_ref(pulled)  # a mirror that does not make a reference is refused, not written
            return pulled
    return image


def server_manifests(d: ServerDeployment) -> list[dict[str, Any]]:
    """The objects that run `d`, in the order they are applied (the Secret before its pods)."""
    objects = [_secret(d), _service(d), _network_policy(d), _deployment(d)]
    if d.egress_mode == "cilium":
        objects.insert(3, _cilium_policy(d))
    return objects


_PATHS = {
    "Secret": (CORE_API, "secrets"),
    "Service": (CORE_API, "services"),
    "Deployment": (APPS_API, "deployments"),
    "NetworkPolicy": (NETWORKING_API, "networkpolicies"),
    "CiliumNetworkPolicy": (CILIUM_API, "ciliumnetworkpolicies"),
}


def _collection(kind: str, namespace: str) -> str:
    api, resource = _PATHS[kind]
    return f"{api}/namespaces/{namespace}/{resource}"


def _covers(existing: Any, desired: Any) -> bool:
    """`existing` already holds everything `desired` says (the API server adds defaults and status)."""
    if isinstance(desired, dict):
        return isinstance(existing, dict) and all(_covers(existing.get(k), v) for k, v in desired.items())
    if isinstance(desired, list):
        return (
            isinstance(existing, list)
            and len(existing) == len(desired)
            and all(_covers(e, d) for e, d in zip(existing, desired, strict=True))
        )
    return bool(existing == desired)


class PluginServerRuntime:
    """Applies and deletes the objects of plugin servers in one namespace."""

    def __init__(self, client: KubernetesClient | Any, namespace: str, *, cilium: bool = False) -> None:
        self.client = client
        self.namespace = namespace
        self.cilium = cilium

    async def apply(self, d: ServerDeployment) -> None:
        """Creates what is absent, replaces what differs, leaves what already matches: replayed, nothing
        is written."""
        for obj in server_manifests(d):
            path = f"{_collection(obj['kind'], d.namespace)}/{d.name}"
            existing = await self.client.request("GET", path)
            if existing is None:
                await self.client.request("POST", _collection(obj["kind"], d.namespace), json=obj)
            elif _covers(existing, obj):
                continue  # replayed: nothing to write
            elif obj["kind"] == "Service":
                # A Service's `clusterIP` is immutable and a PUT without it is refused: merge instead.
                await self.client.request(
                    "PATCH", path, json=obj, headers={"Content-Type": "application/merge-patch+json"}
                )
            else:
                version = (existing.get("metadata") or {}).get("resourceVersion")
                if version:
                    obj["metadata"]["resourceVersion"] = version
                await self.client.request("PUT", path, json=obj)

    async def delete(self, name: str) -> None:
        """Deletes the server's objects; an absent one is already deleted."""
        kinds = ["Deployment", "Service", "NetworkPolicy", "Secret"]
        if self.cilium:
            kinds.insert(3, "CiliumNetworkPolicy")
        for kind in kinds:
            await self.client.request("DELETE", f"{_collection(kind, self.namespace)}/{name}")


class PluginServerClient(McpClient):
    """The MCP client of a plugin server: the platform's call to a Service of its own cluster.

    It posts to one URL only, the Service's, which the platform wrote (never an administrator, never
    a plugin), and follows no redirect: it is not an egress of the organisation, so it does not pass
    the organisation's egress allowlist the way a call to the internet does (ADR 0066). The bearer
    token is the server's own (`TRANIBOR_SERVER_TOKEN`), presented on every call.

    `operation_timeouts` (#2501): the `timeout_s` each operation of the server declares
    (`plugin-server.schema.json`), read by `call_tool` for that operation's calls only, held within
    `[1, OPERATION_TIMEOUT_MAX_S]` whatever a stored declaration says. An operation that declares none,
    `initialize` and `tools/list` keep the client's own timeout (30 s)."""

    def __init__(
        self, url: str, *, operation_timeouts: Mapping[str, float] | None = None, **options: Any
    ) -> None:
        super().__init__(url, **options)
        self._operation_timeouts = {
            str(name): min(max(float(seconds), 1.0), OPERATION_TIMEOUT_MAX_S)
            for name, seconds in (operation_timeouts or {}).items()
        }

    def call_timeout(self, name: str) -> float:
        return self._operation_timeouts.get(name, self._timeout)

    def _http(self, timeout_s: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=timeout_s or self._timeout,
            transport=self._transport or httpx.AsyncHTTPTransport(),
            follow_redirects=False,
        )


def operation_timeouts(declared: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    """The `timeout_s` of each declared operation that states one (`plugin-server.schema.json`, #2501)."""
    return {
        str(name): float(op["timeout_s"])
        for name, op in declared.items()
        if isinstance(op.get("timeout_s"), int | float) and not isinstance(op.get("timeout_s"), bool)
    }


__all__ = [
    "CALLERS",
    "CONFIG_DIGEST",
    "INSTANCE_ENV",
    "OPERATION_TIMEOUT_MAX_S",
    "PRIVATE_RANGES",
    "TOKEN_ENV",
    "PluginServerClient",
    "PluginServerRuntime",
    "ServerDeployment",
    "check_mirrors",
    "mirrored",
    "operation_timeouts",
    "server_manifests",
]
