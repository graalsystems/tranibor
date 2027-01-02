# SPDX-License-Identifier: Apache-2.0
"""What a run that has its slot but no pod says of its wait (`WAITING_CAPACITY`), for the executors that
read it on a cluster: the sandbox's condition (`agent_sandbox`), the Job's events (`k8s_job`)."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

#: How long a pod may be missing before the run says why: a controller that has just started is not late.
CAPACITY_GRACE = timedelta(seconds=60)
CAPACITY_PREFIX = "waiting for capacity: "

#: The Job controller names a new pod at each try: left in, the same cause would never read the same twice.
_POD_NAME = re.compile(r'pods? "[^"]*"')
#: The API server's opening words for a refused pod, which `pod_refusal` already says.
_FORBIDDEN = re.compile(r'^pods? "[^"]*" is forbidden: ')


def quota_refusal(message: str, refused: str) -> str:
    """The quota refusal in a controller's message, said briefly: "exceeded quota limits.cpu (requested
    3, used 94, limited 96)". The apiserver lists only the resources that went over. `refused` names what
    was refused when the message lists none. Empty when the message is not a quota's."""
    if "exceeded quota" not in message:
        return ""
    parts: dict[str, dict[str, str]] = {}
    for field in ("requested", "used", "limited"):
        marker = f"{field}: "
        start = message.find(marker)
        if start < 0:
            continue
        rest = message[start + len(marker) :]
        stop = min(
            (rest.find(f", {other}: ") for other in ("used", "limited") if f", {other}: " in rest), default=-1
        )
        values = rest[:stop] if stop >= 0 else rest
        parts[field] = dict(
            item.split("=", 1) for item in values.strip().rstrip(".").split(",") if "=" in item
        )
    resources = list(parts.get("requested", {}))
    if not resources:
        return f"{CAPACITY_PREFIX}the namespace's quota refused the {refused}"
    said = ", ".join(
        f"{name} (requested {parts.get('requested', {}).get(name, '?')}, used "
        f"{parts.get('used', {}).get(name, '?')}, limited {parts.get('limited', {}).get(name, '?')})"
        for name in resources
    )
    return f"{CAPACITY_PREFIX}exceeded quota {said}"[:300]


def pod_refusal(events: list[dict[str, Any]]) -> str:
    """Why a Job has no pod, from its latest `FailedCreate` event: the quota's refusal, said briefly, or
    the API server's own sentence (a LimitRange, an admission policy). Empty without such an event."""
    refusals = [event for event in events if event.get("reason") == "FailedCreate" and event.get("message")]
    if not refusals:
        return ""
    latest = max(
        refusals,
        key=lambda event: str(
            (event.get("series") or {}).get("lastObservedTime")
            or event.get("lastTimestamp")
            or event.get("eventTime")
            or ""
        ),
    )
    message = str(latest["message"])
    said = quota_refusal(message, "pod")
    if said:
        return said
    said = _POD_NAME.sub("the pod", _FORBIDDEN.sub("", message.removeprefix("Error creating: ")))
    return f"{CAPACITY_PREFIX}the pod was refused: {said}"[:300]
