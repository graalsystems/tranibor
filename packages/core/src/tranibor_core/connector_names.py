# SPDX-License-Identifier: Apache-2.0
"""What a project calls the organisation's connector instances (ADR 0393): the naming rule that the API's
broker and the orchestrator's gates read."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol


class Instance(Protocol):
    name: Any
    serves_as: Any
    exclusive_project_id: Any
    plugin_server: Any


def _implements(instance: Instance, profile: str) -> bool:
    return profile in ((instance.plugin_server or {}).get("implements") or [])


def profile_implementers(instances: Iterable[Instance], project_id: str) -> dict[str, list[str]]:
    """Per profile, what the project calls each instance that implements it: never one reserved to another
    project, nor the organisation's instance whose name a reserved one answers to."""
    served = [i for i in instances if i.exclusive_project_id in (None, project_id)]
    meant: dict[str, Instance] = {}
    # The later entries win: the organisation's instance, a reserved one's own name, then its `serves_as`.
    for instance in served:
        if instance.exclusive_project_id is None:
            meant[str(instance.name)] = instance
    reserved = [i for i in served if i.exclusive_project_id is not None]
    meant.update({str(i.name): i for i in reserved})
    meant.update({str(i.serves_as): i for i in reserved if i.serves_as})
    found: dict[str, list[str]] = {}
    for instance in served:
        name = str((instance.exclusive_project_id is not None and instance.serves_as) or instance.name)
        for profile in (instance.plugin_server or {}).get("implements") or []:
            names = found.setdefault(str(profile), [])
            if name not in names and _implements(meant[name], str(profile)):
                names.append(name)
    return found
