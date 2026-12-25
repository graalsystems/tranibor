# SPDX-License-Identifier: Apache-2.0
"""Who a model of the catalogue is open to (ADR 0384): the one rule, and what a context may be told of it.

Pure: no database, no HTTP. `admits` is read by the model policy (`tranibor_core.models`) for every run;
`access_of` by the list of usable models, for the state the Library shows.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum


class Availability(StrEnum):
    """The state of a model for a context, the contract's `ModelAvailability`."""

    USABLE = "usable"
    ON_REQUEST = "on_request"
    REFUSED_BY_DATA = "refused_by_data"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class Access:
    availability: Availability
    #: Why it is not usable, as a sentence; `None` when it is.
    reason: str | None = None
    requestable: bool = False
    #: Usable here through a grant, the entry not being enabled for the organisation.
    granted: bool = False


def admits(*, enabled: bool, granted_projects: Collection[str], project: str | None) -> bool:
    """Whether the organisation opens a model to `project` (its slug): enabled for everyone, or granted to
    this project. With no project (`None`) only the enabled models are."""
    return enabled or (project is not None and project in granted_projects)


def not_admitted(model: str, *, granted_projects: Collection[str], project: str | None) -> str:
    """The sentence of a refusal of a model that is not enabled and has grants, none of them for `project`."""
    which = "other projects" if project is not None else "some projects"
    return (
        f"the model `{model}` is enabled for {which} only in the organisation's model catalogue: ask for it "
        "in the Library, or an administrator grants it in /admin/models"
    )


def access_of(
    model: str,
    *,
    enabled: bool,
    granted_projects: Collection[str],
    project: str | None,
    grantable: bool = True,
    unusable: str | None = None,
    data_refusal: str | None = None,
    enforced: bool = False,
) -> Access:
    """The state of `model` for a context (decisions D1, D4 and D7 of ADR 0384).

    `project` is the context's slug, `None` outside any project; `grantable` is False for a context that is
    never granted a model (a member's space). `unusable` says why the model could not run even if granted
    (its provider, no price, missing), and wins over the rest. `data_refusal` is the data policy's sentence
    for this context: it decides the state only when the policy is `enforced`. A model is requestable when it
    is `on_request` in a project that can be granted it."""
    if unusable is not None:
        return Access(Availability.UNAVAILABLE, unusable)
    if enforced and data_refusal is not None:
        return Access(Availability.REFUSED_BY_DATA, data_refusal)
    if admits(enabled=enabled, granted_projects=granted_projects, project=project):
        return Access(Availability.USABLE, granted=not enabled)
    if project is None:
        reason = f"the model `{model}` is not enabled for the organisation: it is asked for within a project"
        return Access(Availability.ON_REQUEST, reason)
    if not grantable:
        reason = (
            f"the model `{model}` is not enabled for the organisation, and a member's space is granted none"
        )
        return Access(Availability.ON_REQUEST, reason)
    reason = f"the model `{model}` is not enabled for this project: it can be asked for"
    return Access(Availability.ON_REQUEST, reason, requestable=True)


__all__ = ["Access", "Availability", "access_of", "admits", "not_admitted"]
