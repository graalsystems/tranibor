# SPDX-License-Identifier: Apache-2.0
"""The repository of a connector that names none: the one its project declares (ADR 0298).

A project says which repositories it works on once, in its configuration. A connector type that reaches a
GitHub repository marks, in its `config_schema`, where that repository is declared:

- `x-from-project`: the dotted path, in the project's configuration, of the URL the property takes when the
  connector leaves it blank;
- `x-covers`: the dotted path of the list of the project's other repositories the connector also reaches. They
  are tested with it; nothing is stored.

The value is computed each time the connector is read, never written in its row: changing the project's
repository changes what the connector reaches. A connector that names its own repository keeps it."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .registry import github_repository_key, spec_of

#: An https github.com URL: a repository elsewhere has no App.
_GITHUB_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?")

FROM_PROJECT = "x-from-project"
COVERS = "x-covers"


def github_repository(url: str) -> str | None:
    """`owner/name` of an https GitHub URL, `None` otherwise."""
    found = _GITHUB_URL.fullmatch(url.strip())
    return f"{found.group(1)}/{found.group(2)}" if found else None


def _property(kind: str, type_name: str) -> tuple[str, dict[str, Any]] | None:
    """The repository property of a type the GitHub App serves, when it may come from the project."""
    key = github_repository_key(kind, type_name)
    spec = spec_of(kind, type_name)
    if key is None or spec is None:
        return None
    declared = (spec.config_schema.get("properties") or {}).get(key) or {}
    return (key, declared) if declared.get(FROM_PROJECT) else None


def _at(document: Any, path: str) -> Any:
    for step in path.split("."):
        document = document.get(step) if isinstance(document, Mapping) else None
    return document


def with_project_repository(
    kind: str, type_name: str, config: Mapping[str, Any] | None, project_config: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The connector's configuration as it is used: its repository, else its project's.

    A connector on another host (`api_url`) keeps naming its own: the project's URL is read as a github.com
    one. Read leniently: a project without a GitHub repository leaves the configuration as it is."""
    used = dict(config or {})
    found = _property(kind, type_name)
    if found is None or used.get(found[0]) or used.get("api_url"):
        return used
    key, declared = found
    url = _at(project_config, declared[FROM_PROJECT])
    name = github_repository(url) if isinstance(url, str) else None
    return {**used, key: name} if name else used


def needs_a_repository(kind: str, type_name: str, config: Mapping[str, Any]) -> bool:
    """Whether the type takes its repository from the project and none was found, there or in `config`."""
    found = _property(kind, type_name)
    return found is not None and not config.get(found[0])


def covered_configurations(
    kind: str, type_name: str, used: Mapping[str, Any], project_config: Mapping[str, Any] | None
) -> dict[str, dict[str, Any]]:
    """`{owner/name: configuration}` of the project's other GitHub repositories this connector reaches."""
    found = _property(kind, type_name)
    if found is None or used.get("api_url") or not found[1].get(COVERS):
        return {}
    key, declared = found
    others = _at(project_config, declared[COVERS])
    covered: dict[str, dict[str, Any]] = {}
    for other in others if isinstance(others, list) else []:
        url = other.get("url") if isinstance(other, Mapping) else None
        name = github_repository(url) if isinstance(url, str) else None
        if name and name.lower() != str(used.get(key) or "").lower():
            covered[name] = {**used, key: name}
    return covered
