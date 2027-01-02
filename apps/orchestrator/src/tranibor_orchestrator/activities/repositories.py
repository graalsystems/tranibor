# SPDX-License-Identifier: Apache-2.0
"""The repositories an activity talks to: the work item's scope (ADR 0275) and its lead, the target
(ADR 0124), never `delivery.repo` as such.

`tranibor_core.repositories.scope` and `target` decide; this module turns their refusal into what the
workflow reads — a non-retryable `RepositoryRefused` the interpreter escalates like any configuration
refusal — and records the scope the first time git is touched, so a work item keeps its repositories.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from temporalio.exceptions import ApplicationError
from tranibor_contracts.delivery import (
    Commands,
    Repository,
    ScopeMember,
    StageDelivery,
    commands_of_repository,
    stage_section,
)
from tranibor_core.domain import REPOSITORY_FIELD
from tranibor_core.repositories import RepositoryRefusedError, Target, fixing_scope, scope, target

#: The error type of a target the project cannot serve: a name it does not hold, or another than the
#: one the work item is fixed to. A person sets the field right, then replays the stage.
REPOSITORY_REFUSED = "RepositoryRefused"


def repo_slug(url: str) -> str:
    """`https://github.com/acme/billing.git` → `acme/billing`."""
    trimmed = url.removesuffix(".git").rstrip("/")
    parts = trimmed.split("/")
    return "/".join(parts[-2:]) if len(parts) >= 2 else trimmed


def target_of(bundle: Any, item: Any) -> Target | None:
    """The work item's target, `None` for a project without a repository; refused, non-retryable,
    when the work item names a repository its project does not serve (ADR 0124 §4)."""
    try:
        return target(bundle.config, item.fields, item.documents)
    except RepositoryRefusedError as refused:
        raise ApplicationError(str(refused), type=REPOSITORY_REFUSED, non_retryable=True) from refused


def target_or_none(bundle: Any, item: Any) -> Target | None:
    """The target, or `None` when there is none to read: a guarantee then refuses for want of a diff."""
    try:
        return target(bundle.config, item.fields, item.documents)
    except RepositoryRefusedError:
        return None


def refuse_unclaimed_owners(owners: Iterable[str]) -> None:
    """Refuse, non-retryable and before any budget, a scope that holds a repository of a GitHub owner its
    organisation did not claim (ADR 0275 §8): `owners` is what `tranibor_api.services.unclaimed_owners`
    found. No token would be minted for it, so the run could clone or push none of that owner's
    repositories; claiming the installation, then replaying the stage, is the way out."""
    missing = list(owners)
    if missing:
        raise ApplicationError(
            "the work item's scope holds repositories of "
            + ", ".join(f"`{owner}`" for owner in missing)
            + ", on which the organisation did not claim the GitHub App's installation (ADR 0073): "
            "claim it in Settings, Connections, then replay the stage",
            type=REPOSITORY_REFUSED,
            non_retryable=True,
        )


def scope_of(bundle: Any, item: Any) -> list[Target]:
    """The work item's scope, its lead first (ADR 0275 §1), empty for a project without a repository;
    refused, non-retryable, when the work item names a repository its project does not serve, leaves
    out a member of its fixed scope, or names more than a scope holds."""
    try:
        return scope(bundle.config, item.fields, item.documents)
    except RepositoryRefusedError as refused:
        raise ApplicationError(str(refused), type=REPOSITORY_REFUSED, non_retryable=True) from refused


def scope_or_none(bundle: Any, item: Any) -> list[Target] | None:
    """The scope, or `None` when there is none to read: a guarantee then refuses for want of a diff."""
    try:
        return scope(bundle.config, item.fields, item.documents)
    except RepositoryRefusedError:
        return None


def scope_urls(members: Sequence[Target]) -> list[str]:
    """The URLs of a scope of SEVERAL repositories, the lead's first; empty for a scope of one, which
    keeps its one repository's way (ADR 0275 §8: one host, one token, as before)."""
    return [m.repo.url for m in members] if len(members) > 1 else []


def _cloned(config: Any, key: str, member: Target, base_branch: str | None = None) -> Repository:
    """One member as a stage input's `repo` writes it: its URL, its base (`base_branch`, an eval cell's,
    when given), the work branch its own prefix names (ADR 0124), its clone depth and the LFS objects it
    fetches (#3254)."""
    repo = member.repo
    return Repository(
        url=repo.url,
        base_branch=repo.default_branch if base_branch is None else base_branch,
        work_branch=config.delivery_section.branch_for(key, repo=repo),
        clone_depth=repo.clone_depth,
        lfs_fetch=repo.lfs_fetch,
    )


def stage_delivery(
    config: Any, key: str, members: Sequence[Target], *, clones: bool, base_branch: str | None = None
) -> StageDelivery | None:
    """A stage input's `delivery` section for the work item `key` whose scope is `members`, its lead first.

    A scope of one is what a stage input carried before ADR 0275, byte for byte: the lead in `repo` (when
    the step `clones`) and its commands. A scope of several adds `repositories`: every member, each cloned
    into the directory of its name, on its own work branch, with its access; `repo` stays the lead, and the
    commands the lead's, which the runner runs in each `write` member (ADR 0275 §3). `base_branch` (an eval
    cell's) is the lead's alone: a cell measures one repository. Nothing for a project without
    software.

    Each member also carries its own commands when its repository declares some (`test_command`, ...; ADR
    0275 §3, #2915): the runner reads each of them first in the member's directory, then the stage's."""
    lead = members[0] if members else None
    repo = _cloned(config, key, lead, base_branch) if clones and lead is not None else None
    section = stage_section(repo, lead.repo if lead is not None else config.delivery_section.repo)
    if repo is None or section is None or len(members) < 2:
        return section
    return StageDelivery(
        repo=repo,
        repositories=[
            ScopeMember(
                **(repo if m is lead else _cloned(config, key, m)).model_dump(),
                name=m.name,
                access=m.access,
                path=m.name,
                commands=_declared_commands(m),
            )
            for m in members
        ],
        commands=section.commands,
    )


def _declared_commands(member: Target) -> Commands | None:
    """The commands a member's repository declares, `None` when it declares none (left out of the input)."""
    commands = commands_of_repository(member.repo)
    return commands if commands.model_dump(exclude_none=True) else None


def fix(bundle: Any, item: Any, found: Target, declared: Iterable[str] = ()) -> None:
    """Record the work item's whole scope at its first git activity (ADR 0124 §3, ADR 0275 §2): a
    string for one repository, a list for several; a no-op afterwards (unless its field widened it) and
    on a project with one repository. `found` is the target the caller works on, the scope's lead.

    A no-op too for a step that declares `repository` among its outputs, the optional ones included
    (`declared`): it names the target itself. It reads the current one without fixing it, or the one it
    names would be refused at the next step."""
    if REPOSITORY_FIELD in set(declared):
        return
    members = scope_of(bundle, item) or [found]
    documents = fixing_scope(bundle.config, item.documents, members)
    if documents is not None:
        item.documents = documents


def adopted(outputs: Mapping[str, Any], declared: Iterable[str]) -> str | list[str] | None:
    """The repository a successful step names in an output its step declares (`outputs: [repository]`,
    or a decision question named `repository`), copied into `fields.repository` and checked at its
    first use (ADR 0124 §2): one name, or a list of names, the scope it names (ADR 0275 §1). `None` when
    the step does not declare it or answered nothing usable."""
    if REPOSITORY_FIELD not in set(declared):
        return None
    value = outputs.get(REPOSITORY_FIELD)
    if isinstance(value, list) and value and all(isinstance(n, str) and n.strip() for n in value):
        return list(dict.fromkeys(n.strip() for n in value))
    return value.strip() if isinstance(value, str) and value.strip() else None


def adopt(item: Any, outputs: Mapping[str, Any], declared: Iterable[str]) -> None:
    """Copy a declared `repository` output into the work item's fields."""
    name = adopted(outputs, declared)
    if name is not None:
        item.fields = {**(item.fields or {}), REPOSITORY_FIELD: name}


__all__ = [
    "REPOSITORY_REFUSED",
    "adopt",
    "adopted",
    "fix",
    "refuse_unclaimed_owners",
    "repo_slug",
    "scope_of",
    "scope_or_none",
    "scope_urls",
    "stage_delivery",
    "target_of",
    "target_or_none",
]
