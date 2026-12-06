# SPDX-License-Identifier: Apache-2.0
"""What a project works on, as its `delivery` section declares it (ADR 0124), for the readers.

Kept out of the MCP door (`mcp/tools.py`), a frozen surface that names no software-delivery concept
(ADR 0181): the door shows these entries under the neutral name `sources`."""

from __future__ import annotations

from typing import Any

from ..db.models import Project


def sources_of(project: Project) -> list[dict[str, Any]]:
    """The project's repositories, as its `delivery` section declares them: the primary first (`primary`),
    then the others by name. Read leniently from the stored configuration: a reader never fails on it."""
    from tranibor_contracts.delivery import name_of_url

    delivery = (project.config or {}).get("delivery")
    if not isinstance(delivery, dict):
        return []
    found: list[dict[str, Any]] = []
    repo = delivery.get("repo")
    if isinstance(repo, dict) and isinstance(repo.get("url"), str):
        found.append(
            {"name": repo.get("name") or name_of_url(repo["url"]), "url": repo["url"], "primary": True}
        )
    for other in delivery.get("repositories") or []:
        if isinstance(other, dict) and isinstance(other.get("url"), str):
            found.append(
                {
                    "name": other.get("name") or name_of_url(other["url"]),
                    "url": other["url"],
                    "primary": False,
                }
            )
    return found
