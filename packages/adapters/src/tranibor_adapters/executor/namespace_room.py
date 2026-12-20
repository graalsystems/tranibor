# SPDX-License-Identifier: Apache-2.0
"""What the runs' namespace allows and what its runs' pods use now (ADR 0340, round 2).

Read by an executor when it describes its capacity: the namespace's ResourceQuotas (what is allowed and what
is taken, which bounds the runs below any cap the platform sets) and, from the cluster's metrics API, what the
runs' pods (`app.kubernetes.io/component=runner`) use. Both need a read right in the namespace only (the
chart's Role); nothing here reads a node or another namespace. What cannot be read is said, never guessed: a
cluster without a metrics API reports no usage and says so.
"""

from __future__ import annotations

from typing import Any

from tranibor_core.runner_capacity import (
    NamespaceQuota,
    RunnerUsage,
    cpu_cores,
    format_cpu,
    format_memory,
    memory_bytes,
)

CORE_API = "/api/v1"
METRICS_API = "/apis/metrics.k8s.io/v1beta1"
#: The label every run's pod carries, under either executor.
RUNNER_PODS = "app.kubernetes.io/component=runner"


def _strings(values: Any) -> dict[str, str]:
    return {str(k): str(v) for k, v in (values or {}).items()}


async def namespace_room(
    client: Any, namespace: str
) -> tuple[list[NamespaceQuota], RunnerUsage | None, list[str]]:
    """(the namespace's quotas, its runs' pods' usage, what could not be read). A namespace pattern with
    `{slug}` (one namespace per project) is not one namespace: nothing is read, and that is said."""
    if "{" in namespace:
        return [], None, [f"one namespace per project ({namespace}): its quotas and usage are not read"]
    gaps: list[str] = []
    quotas: list[NamespaceQuota] = []
    try:
        listed = await client.request("GET", f"{CORE_API}/namespaces/{namespace}/resourcequotas")
        for item in (listed or {}).get("items", []):
            status = item.get("status") or {}
            quotas.append(
                NamespaceQuota(
                    name=str((item.get("metadata") or {}).get("name", "")),
                    hard=_strings(status.get("hard") or (item.get("spec") or {}).get("hard")),
                    used=_strings(status.get("used")),
                )
            )
    except Exception as exc:  # a missing right: said, not raised
        gaps.append(f"quotas of {namespace}: {exc}"[:300])
    usage: RunnerUsage | None = None
    try:
        measured = await client.request(
            "GET", f"{METRICS_API}/namespaces/{namespace}/pods", params={"labelSelector": RUNNER_PODS}
        )
        if measured is None:
            gaps.append("the cluster serves no metrics API (metrics.k8s.io): no usage")
        else:
            pods = (measured or {}).get("items", [])
            cpu = sum(
                cpu_cores(c["usage"]["cpu"])
                for p in pods
                for c in p.get("containers", [])
                if (c.get("usage") or {}).get("cpu")
            )
            memory = sum(
                memory_bytes(c["usage"]["memory"])
                for p in pods
                for c in p.get("containers", [])
                if (c.get("usage") or {}).get("memory")
            )
            usage = RunnerUsage(pods=len(pods), cpu=format_cpu(cpu), memory=format_memory(memory))
    except Exception as exc:
        gaps.append(f"usage of the runs' pods in {namespace}: {exc}"[:300])
    return quotas, usage, gaps
