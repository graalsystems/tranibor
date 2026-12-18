# SPDX-License-Identifier: Apache-2.0
"""Rendering of a project's Kubernetes manifests, written to `choregos-infra/projects/<slug>/`.

Nobody applies a manifest by hand: the orchestrator writes to Git, Argo CD applies. That is what
makes provisioning auditable and reversible (`prune`).
"""

from __future__ import annotations

from typing import Any

import yaml
from tranibor_contracts import Policy, ProjectConfig, wire
from tranibor_core.dns_policy import UPSTREAM, DnsPolicy, network_policy_rule
from tranibor_core.quotas import DEFAULT, Quota
from tranibor_core.runtime_class import GVISOR_CLASSES

#: Kyverno's OR of every gVisor RuntimeClass (`gvisor | runsc`), which a `gvisor` project's pods must name.
GVISOR_PATTERN = " | ".join(sorted(GVISOR_CLASSES))


def _dump(documents: list[dict[str, Any]]) -> str:
    return yaml.safe_dump_all(documents, sort_keys=False, allow_unicode=True)


#: A project's egress proxy: what a runner goes out through, and nothing else. Squid, run without
#: root, without capabilities, on a read-only filesystem, verified as is in a container
#: (allowlist: 200 on `api.github.com`, 403 elsewhere).
EGRESS_IMAGE = "docker.io/ubuntu/squid:6.6-24.04_beta"
EGRESS_PORT = 3128
#: The proxy's Deployment, ConfigMap and Service (ADR 0226, R9b). The former Service name is rendered too,
#: on the same pods, for the window: a project namespace provisioned before 0.30.0 has only that one, so
#: the chart's default `runner.egressProxy` keeps naming it, and it must answer in every namespace.
EGRESS_NAME = "tranibor-egress"
FORMER_EGRESS_NAME = "choregos-egress"
#: Both values of the proxy pods' `app.kubernetes.io/name` the runners may reach: the pods carry the former
#: one for the window, and the new one from 0.32.0 on.
EGRESS_PODS = (EGRESS_NAME, FORMER_EGRESS_NAME)
#: The runners' service account: the new one, and the former one the executors fall back to in a namespace
#: provisioned before 0.30.0 (`executor.tekton.RunnerServiceAccount`). Both are rendered for the window.
RUNNER_ACCOUNTS = ("tranibor-runner", "choregos-runner")
#: The orchestrator's service account, in the platform's namespace, which the executor Role is bound to.
#: The chart's workers still run as the former one: a namespace provisioned before 0.30.0 binds only that
#: one (`docs/deployment.md`, R9b). The new one is bound beside it from now on, so that once every project
#: has been provisioned again the workers can move to it without losing a namespace.
ORCHESTRATOR_ACCOUNTS = ("tranibor-orchestrator", "choregos-orchestrator")
#: The platform's namespace when the deployment does not say (`TRANIBOR_PLATFORM_NAMESPACE`, which the
#: chart sets to its release namespace): the one `infra/platform` installs into.
PLATFORM_NAMESPACE = "choregos-system"
KUBE_NS = "kubernetes.io/metadata.name"
#: What the proxy NEVER reaches: the cluster itself and the link-local range (cloud metadata).
PRIVATE_RANGES = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"]


def squid_config(allowed_domains: list[str]) -> str:
    """The proxy's configuration: an allowlist by domain, everything else refused.

    `dstdomain .github.com` covers `github.com` and its subdomains. `CONNECT` is only accepted to
    443: a tunnel to another port would be a disguised exit. No cache (a runner has nothing to
    share with the next), no `Via` and no `X-Forwarded-For` (the provider has no need to know the
    pod's address), access log on standard output: that is where `kubectl logs` reads it.
    """
    domains = " ".join(sorted({f".{d.lstrip('.')}" for d in allowed_domains}))
    return "\n".join(
        [
            f"http_port {EGRESS_PORT}",
            f"acl allowed dstdomain {domains}",
            "acl SSL_ports port 443",
            "acl Safe_ports port 80 443",
            "acl CONNECT method CONNECT",
            "http_access deny !Safe_ports",
            "http_access deny CONNECT !SSL_ports",
            "http_access allow allowed",
            "http_access deny all",
            "cache deny all",
            # Without a cache, Squid still reserves 256 MB of `cache_mem` by default: under a
            # 256 Mi limit the pod was killed (OOM) before listening.
            "cache_mem 8 MB",
            "memory_pools off",
            # Squid sizes its tables on `ulimit -n`: under containerd, over a billion, so the pod was
            # killed (OOM) within the second, whatever its memory limit. Reproduced in a container
            # with that ulimit, cured by this line.
            "max_filedescriptors 4096",
            "access_log stdio:/dev/stdout",
            "cache_log /dev/stderr",
            "pid_filename none",
            "logfile_rotate 0",
            "pinger_enable off",
            "via off",
            "forwarded_for delete",
            "",
        ]
    )


def render_egress_proxy(
    namespace: str,
    slug: str,
    allowed_domains: list[str],
    image: str = EGRESS_IMAGE,
    *,
    dns: DnsPolicy = UPSTREAM,
) -> str:
    """The egress proxy of the runners' namespace: ConfigMap, Deployment, Service, and the
    NetworkPolicy that opens the Internet to IT ALONE. The namespace's `default-deny-egress` also
    applies to the proxy; this policy lifts it only for its pod, to the public web ports, never to
    the cluster's private ranges, and to the cluster's resolver (`dns`, #2277).
    """
    # The pods keep the former value of `app.kubernetes.io/name` for the window, as the chart's own do by
    # default (`global.labelValues`, ADR 0226 R9b): a label has one value, and an operator's policy in the
    # runners' namespace may select it. The runners' policy below admits either value.
    labels = wire.labels_with_former(
        {"app.kubernetes.io/name": FORMER_EGRESS_NAME, wire.label("project", domain=False): slug}
    )
    # The only directories Squid writes; emptyDirs, the rest of the filesystem read-only.
    volumes = (("log", "/var/log/squid"), ("spool", "/var/spool/squid"), ("run", "/run"), ("tmp", "/tmp"))  # noqa: S108
    return _dump(
        [
            {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": EGRESS_NAME, "namespace": namespace, "labels": labels},
                "data": {"squid.conf": squid_config(allowed_domains)},
            },
            {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {"name": EGRESS_NAME, "namespace": namespace, "labels": labels},
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": labels},
                    "template": {
                        "metadata": {"labels": labels},
                        "spec": {
                            "automountServiceAccountToken": False,
                            "securityContext": {
                                "runAsNonRoot": True,
                                # `proxy`, the image's user; Squid needs nothing else.
                                "runAsUser": 13,
                                "runAsGroup": 13,
                                "seccompProfile": {"type": "RuntimeDefault"},
                            },
                            "containers": [
                                {
                                    "name": "squid",
                                    "image": image,
                                    # Without the image's entrypoint: it wants to create a
                                    # certificate and cache directories, as root.
                                    "command": ["squid", "-N", "-f", "/etc/squid/tranibor.conf"],
                                    "ports": [{"name": "proxy", "containerPort": EGRESS_PORT}],
                                    "readinessProbe": {"tcpSocket": {"port": "proxy"}, "periodSeconds": 5},
                                    "resources": {
                                        "requests": {"cpu": "50m", "memory": "64Mi"},
                                        "limits": {"cpu": "500m", "memory": "256Mi"},
                                    },
                                    "securityContext": {
                                        "allowPrivilegeEscalation": False,
                                        "readOnlyRootFilesystem": True,
                                        "capabilities": {"drop": ["ALL"]},
                                    },
                                    "volumeMounts": [
                                        {
                                            "name": "config",
                                            "mountPath": "/etc/squid/tranibor.conf",
                                            "subPath": "squid.conf",
                                            "readOnly": True,
                                        },
                                        *({"name": name, "mountPath": path} for name, path in volumes),
                                    ],
                                }
                            ],
                            "volumes": [
                                {"name": "config", "configMap": {"name": EGRESS_NAME}},
                                *({"name": name, "emptyDir": {}} for name, _ in volumes),
                            ],
                        },
                    },
                },
            },
            *(
                {
                    "apiVersion": "v1",
                    "kind": "Service",
                    "metadata": {"name": name, "namespace": namespace, "labels": labels},
                    "spec": {
                        "selector": labels,
                        "ports": [{"name": "proxy", "port": EGRESS_PORT, "targetPort": "proxy"}],
                    },
                }
                for name in EGRESS_PODS
            ),
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {"name": f"{EGRESS_NAME}-out", "namespace": namespace},
                "spec": {
                    # The proxy's pods under either value of their name, as the runners' policy reaches
                    # them: they carry the former one for ADR 0226's window, and selecting only the new one
                    # left the namespace's `default-deny-egress` on the proxy (no web, no DNS).
                    "podSelector": {
                        "matchExpressions": [
                            {"key": "app.kubernetes.io/name", "operator": "In", "values": list(EGRESS_PODS)}
                        ]
                    },
                    "policyTypes": ["Egress"],
                    "egress": [
                        {
                            "to": [
                                {
                                    "ipBlock": {
                                        "cidr": "0.0.0.0/0",
                                        "except": PRIVATE_RANGES,
                                    }
                                }
                            ],
                            "ports": [{"protocol": "TCP", "port": 443}, {"protocol": "TCP", "port": 80}],
                        },
                        network_policy_rule(dns, tcp=False),
                    ],
                },
            },
        ]
    )


def render_project_manifests(  # noqa: PLR0913 - the deployment's facts, keyword-only
    slug: str,
    config: ProjectConfig,
    policy: Policy,
    *,
    egress_image: str = EGRESS_IMAGE,
    quota: Quota = DEFAULT,
    org_allow_domains: list[str] | None = None,
    platform_namespace: str = PLATFORM_NAMESPACE,
    dns: DnsPolicy = UPSTREAM,
    image_pull_secrets: list[str] | None = None,
) -> dict[str, str]:
    """Render a project's files: namespaces, quotas, netpol, RBAC, egress, Tekton, Argo.

    `org_allow_domains`: the hosts the organisation opened for its runners (S39-22d), joined to the
    policy's own allowlist in the proxy and in the network policy's annotation.

    `platform_namespace`: where the API and the orchestrator run, which the runners reach and whose
    orchestrator service account the executor Role is bound to. It was written `choregos-system` here
    whatever the deployment's namespace; the chart now says it (`TRANIBOR_PLATFORM_NAMESPACE`).

    `dns`: the cluster's resolver, which the runners and the proxy reach: the chart's `networkPolicies.dns`
    (`TRANIBOR_DNS_POLICY`, #2277). It was written `kube-system:53` here whatever the cluster.

    `quota` comes from `tranibor_core.quotas`: an extension sets it per organisation; it used to be fixed.

    `image_pull_secrets`: the deployment's pull secrets (`TRANIBOR_RUNNER_IMAGE_PULL_SECRETS`, the chart's
    `global.imagePullSecrets`), named on the runners' service accounts so that a Tekton run or a runner pod of
    the project pulls a private image (#1173). Named only: each secret must exist in the runners namespace,
    which the tenant's base layer provides; no secret value is ever written to Git.
    """
    runners = f"proj-{slug}-runners"
    ci = f"proj-{slug}-ci"
    quota_cpu = quota.cpu
    quota_memory = quota.memory
    gvisor = policy.sandbox.runtime == "gvisor"
    pull_secrets = list(dict.fromkeys(name.strip() for name in image_pull_secrets or [] if name.strip()))

    namespaces = _dump(
        [
            {
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {
                    "name": ns,
                    "labels": wire.labels_with_former(
                        {
                            wire.label("project", domain=False): slug,
                            "pod-security.kubernetes.io/enforce": "restricted",
                            "pod-security.kubernetes.io/audit": "restricted",
                        }
                    ),
                },
            }
            for ns in (runners, ci)
        ]
    )

    quotas = _dump(
        [
            {
                "apiVersion": "v1",
                "kind": "ResourceQuota",
                "metadata": {
                    "name": "choregos-quota",
                    "namespace": ns,
                    "labels": wire.labels_with_former({wire.label("project", domain=False): slug}),
                },
                "spec": {
                    "hard": {
                        "requests.cpu": quota_cpu,
                        "requests.memory": quota_memory,
                        "limits.cpu": quota_cpu,
                        "limits.memory": quota_memory,
                        "count/pods": str(quota.pods),
                    }
                },
            }
            for ns in (runners, ci)
        ]
        + [
            {
                "apiVersion": "v1",
                "kind": "LimitRange",
                "metadata": {"name": "choregos-limits", "namespace": runners},
                "spec": {
                    "limits": [
                        {
                            "type": "Container",
                            "default": {"cpu": "2", "memory": "6Gi"},
                            "defaultRequest": {"cpu": "1", "memory": "2Gi"},
                        }
                    ]
                },
            }
        ]
    )

    allowed_domains = sorted({*policy.sandbox.network.allow_domains, *(org_allow_domains or [])})
    # The Internet, for a runner, is the namespace's proxy, and only if there are domains to
    # allow. Before: the policy opened a `choregos-egress` namespace that no chart delivered; the
    # allowlist was only an annotation (state of play of 2026-09-24). With no domain, no proxy:
    # the door does not exist.
    proxy_egress = (
        [
            {
                "to": [
                    {
                        "podSelector": {
                            "matchExpressions": [
                                {
                                    "key": "app.kubernetes.io/name",
                                    "operator": "In",
                                    "values": list(EGRESS_PODS),
                                }
                            ]
                        }
                    }
                ],
                "ports": [{"protocol": "TCP", "port": EGRESS_PORT}],
            }
        ]
        if allowed_domains
        else []
    )
    netpol = _dump(
        [
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {"name": "default-deny-egress", "namespace": runners},
                "spec": {"podSelector": {}, "policyTypes": ["Egress"]},
            },
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {
                    "name": "allow-platform-egress",
                    "namespace": runners,
                    "annotations": wire.labels_with_former(
                        {wire.label("allow-domains", domain=False): ",".join(allowed_domains)}
                    ),
                },
                "spec": {
                    "podSelector": {},
                    "policyTypes": ["Egress"],
                    "egress": [
                        {
                            "to": [
                                {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": ns}}}
                            ],
                            "ports": [{"protocol": "TCP", "port": port}],
                        }
                        for ns, port in (
                            (platform_namespace, 8000),
                            ("choregos-gateway", 4000),
                            ("choregos-memory", 8432),
                            ("monitoring", 4318),
                        )
                    ]
                    + proxy_egress
                    + [network_policy_rule(dns, tcp=False)],
                },
            },
        ]
    )

    rbac = _dump(
        [
            *(
                {
                    "apiVersion": "v1",
                    "kind": "ServiceAccount",
                    "metadata": {"name": account, "namespace": runners},
                    "automountServiceAccountToken": False,
                    **(
                        {"imagePullSecrets": [{"name": name} for name in pull_secrets]}
                        if pull_secrets
                        else {}
                    ),
                }
                for account in RUNNER_ACCOUNTS
            ),
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "Role",
                "metadata": {"name": "choregos-executor", "namespace": runners},
                "rules": [
                    {
                        "apiGroups": ["tekton.dev"],
                        "resources": ["pipelineruns", "taskruns"],
                        "verbs": ["create", "get", "list", "watch", "delete"],
                    },
                    # The SAME verbs as the chart's Role (`rbac-jobs.yaml`): this Role is a real
                    # project namespace's, and it had neither `patch` on Jobs (waking a queued
                    # run) nor `update`/`patch` on Secrets (replacing, then re-attaching the
                    # token). The bench runs in the chart's namespace and never saw it; a
                    # provisioned project would have paid for it in runs frozen in the queue:
                    # the failed admission is silent, by choice.
                    {
                        "apiGroups": [""],
                        "resources": ["secrets", "configmaps"],
                        "verbs": ["create", "get", "update", "patch", "delete"],
                    },
                    {
                        "apiGroups": ["batch"],
                        "resources": ["jobs"],
                        "verbs": ["create", "get", "list", "watch", "patch", "delete"],
                    },
                    {"apiGroups": [""], "resources": ["pods", "pods/log"], "verbs": ["get", "list", "watch"]},
                    # Which runner account the namespace has (ADR 0226, R9b): the executor names the new
                    # one when it is there, the former otherwise. Read only, and only service accounts.
                    {"apiGroups": [""], "resources": ["serviceaccounts"], "verbs": ["get"]},
                ],
            },
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "RoleBinding",
                "metadata": {"name": "choregos-executor", "namespace": runners},
                "roleRef": {
                    "apiGroup": "rbac.authorization.k8s.io",
                    "kind": "Role",
                    "name": "choregos-executor",
                },
                "subjects": [
                    {"kind": "ServiceAccount", "name": account, "namespace": platform_namespace}
                    for account in ORCHESTRATOR_ACCOUNTS
                ],
            },
        ]
    )

    gitops = config.delivery_section.gitops
    apps = gitops.apps if gitops else [slug]
    repo_url = gitops.repo_url if gitops else ""
    path_prefix = gitops.path_prefix if gitops else "apps"
    argocd = _dump(
        [
            {
                "apiVersion": "argoproj.io/v1alpha1",
                "kind": "Application",
                "metadata": {
                    "name": f"{app}-{env}",
                    "namespace": "argocd",
                    "labels": wire.labels_with_former(
                        {wire.label("project", domain=False): slug, wire.label("env", domain=False): env}
                    ),
                    "finalizers": ["resources-finalizer.argocd.argoproj.io"],
                },
                "spec": {
                    "project": "default",
                    "source": {
                        "repoURL": repo_url,
                        "path": f"{path_prefix}/{app}/overlays/{env}",
                        "targetRevision": "HEAD",
                    },
                    "destination": {"server": "https://kubernetes.default.svc", "namespace": f"{slug}-{env}"},
                    "syncPolicy": {
                        "automated": {"prune": True, "selfHeal": env != "prod"},
                        "syncOptions": ["CreateNamespace=true"],
                    },
                },
            }
            for app in apps
            for env in config.envs
        ]
    )

    tekton = _dump(
        [
            {
                "apiVersion": "triggers.tekton.dev/v1beta1",
                "kind": "EventListener",
                "metadata": {"name": f"{slug}-github", "namespace": ci},
                "spec": {
                    "serviceAccountName": "tekton-triggers",
                    "triggers": [
                        {
                            "name": "pull-request",
                            "interceptors": [
                                {
                                    "ref": {"name": "github"},
                                    "params": [
                                        {
                                            "name": "secretRef",
                                            "value": {"secretName": f"{slug}-webhook", "secretKey": "secret"},
                                        },
                                        {"name": "eventTypes", "value": ["pull_request", "push"]},
                                    ],
                                }
                            ],
                            "bindings": [{"ref": f"{slug}-binding"}],
                            "template": {"ref": f"{slug}-ci-template"},
                        }
                    ],
                },
            }
        ]
    )

    kustomization = _dump(
        [
            {
                "apiVersion": "kustomize.config.k8s.io/v1beta1",
                "kind": "Kustomization",
                "commonLabels": wire.labels_with_former({wire.label("project", domain=False): slug}),
                "resources": [
                    "namespaces.yaml",
                    "quotas.yaml",
                    "netpol.yaml",
                    "rbac.yaml",
                    *(["egress.yaml"] if allowed_domains else []),
                    "tekton.yaml",
                    "argocd.yaml",
                    # Argo CD applies what this lists, nothing else of the directory (S41-17).
                    *(["runtimeclass.yaml"] if gvisor else []),
                ],
            }
        ]
    )

    files = {
        "namespaces.yaml": namespaces,
        "quotas.yaml": quotas,
        "netpol.yaml": netpol,
        "rbac.yaml": rbac,
        "argocd.yaml": argocd,
        "tekton.yaml": tekton,
        "kustomization.yaml": kustomization,
    }
    if allowed_domains:
        files["egress.yaml"] = render_egress_proxy(
            runners, slug, allowed_domains, image=egress_image, dns=dns
        )
    if gvisor:
        files["runtimeclass.yaml"] = _dump(
            [
                {
                    "apiVersion": "kyverno.io/v1",
                    "kind": "Policy",
                    "metadata": {"name": "require-gvisor", "namespace": runners},
                    "spec": {
                        "validationFailureAction": "Enforce",
                        "rules": [
                            {
                                "name": "runtimeclass-gvisor",
                                "match": {"any": [{"resources": {"kinds": ["Pod"]}}]},
                                "validate": {
                                    "message": "this project's runners must use gVisor",
                                    # Every gVisor class (`tranibor_core.runtime_class`): a deployment
                                    # whose class is `runsc` names it on the pods (#2349).
                                    "pattern": {"spec": {"runtimeClassName": GVISOR_PATTERN}},
                                },
                            }
                        ],
                    },
                }
            ]
        )
    return files
