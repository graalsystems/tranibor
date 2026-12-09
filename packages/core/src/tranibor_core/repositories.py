# SPDX-License-Identifier: Apache-2.0
"""The repositories a work item changes (ADR 0124, ADR 0275): its scope, and its lead, the target.

A project holds a primary repository (`delivery.repo`) and may hold others (`delivery.repositories`,
the software-delivery plugin's section, ADR 0181 C2). A work item changes a **set** of them, its scope
(ADR 0275 §1): its reserved field `fields.repository` names one (a string, exactly as before ADR 0275)
or several (a list of names); absent, the project's `delivery.work_item_scope` says: `all` of its
repositories (the default) or its `primary` alone. A scope holds at most `MAX_SCOPE` repositories.

The scope is fixed at the first activity that touches git (`documents.repository_fixed`: a string for
one repository, a list for several, ADR 0275 §2). A fixed scope may widen (`fields.repository` names
every fixed member and more); it never loses a member here: narrowing is a person's gesture, which the
API checks (`narrowing_removes`). Everything that talks to git asks `scope` (or `target`, its lead),
never `config.delivery.repo`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tranibor_contracts import ProjectConfig
from tranibor_contracts.delivery import MAX_SCOPE, Access, NamedRepository, RepoConfig

from .domain import REPOSITORY_FIELD

#: The `documents` key that records the repositories a work item is fixed to (ADR 0124 §3, ADR 0275 §2).
FIXED_KEY = "repository_fixed"
#: The tracker label that names a work item's repository when its fields do not: `repository:diamctl`.
LABEL_PREFIX = "repository:"


class RepositoryRefusedError(ValueError):
    """The work item names a repository its project does not hold, more repositories than a scope holds,
    or leaves out a repository of the scope it is fixed to."""


@dataclass(frozen=True, slots=True)
class Target:
    """One repository a work item works on: its name in the project, its configuration and its access
    (`read`: cloned for the agent to read, never pushed, ADR 0275 §4; the primary is always `write`)."""

    name: str
    repo: RepoConfig
    access: Access = "write"


def _names(value: Any) -> list[str] | None:
    """The names a `fields.repository` or a `repository_fixed` value gives, each once, in their order;
    `None` when it says nothing (absent, empty, an empty list) or is neither a string nor a list."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list | tuple):
        return None
    names = list(dict.fromkeys(str(n) for n in value if n is not None and n != ""))
    return names or None


def asked_scope(fields: Mapping[str, Any] | None) -> list[str] | None:
    """The repositories `fields.repository` names, each once, `None` when it says nothing."""
    return _names((fields or {}).get(REPOSITORY_FIELD))


def asked(fields: Mapping[str, Any] | None) -> str | None:
    """What `fields.repository` names, `None` when it says nothing; the first name of a list."""
    names = asked_scope(fields)
    return names[0] if names else None


def fixed_scope(documents: Mapping[str, Any] | None) -> list[str] | None:
    """The repositories the work item was fixed to at its first git activity, if it was."""
    return _names((documents or {}).get(FIXED_KEY))


def fixed(documents: Mapping[str, Any] | None) -> str | None:
    """The repository the work item was fixed to at its first git activity, if it was; the lead of a
    fixed scope of several (`fixing_scope` writes it first)."""
    names = fixed_scope(documents)
    return names[0] if names else None


def _quoted(names: Sequence[str]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def _holds(config: ProjectConfig) -> str:
    names = config.delivery_section.repository_names()
    return _quoted(names) if names else "none"


def _not_held(config: ProjectConfig, names: Sequence[str]) -> str | None:
    """Why `names` are refused, `None` when the project holds each of them."""
    missing = [n for n in names if config.delivery_section.repository_named(n) is None]
    if not missing:
        return None
    verb = "is not a repository" if len(missing) == 1 else "are not repositories"
    return f"{_quoted(missing)} {verb} of the project {config.slug}: it holds {_holds(config)}"


def unknown(config: ProjectConfig, value: Any) -> str | None:
    """Why a `fields.repository` a caller gives is refused, `None` when it names a repository of the
    project, a list of them (at most `MAX_SCOPE`, a name written twice counted once), or says nothing."""
    if value is None or value == "":
        return None
    if isinstance(value, list | tuple):
        if not value or not all(isinstance(n, str) and n for n in value):
            return (
                "`fields.repository` is the name of one of the project's repositories, or a list of "
                f"1 to {MAX_SCOPE} of their names"
            )
    elif not isinstance(value, str):
        return (
            "`fields.repository` is the name of one of the project's repositories, a string, or a list "
            "of their names"
        )
    names = _names(value) or []
    if config.delivery_section.repo is None:
        return (
            f"`fields.repository` names {_quoted(names)}, and the project {config.slug} holds no repository"
        )
    if len(names) > MAX_SCOPE:
        return (
            f"`fields.repository` names {len(names)} repositories, and a work item changes at most "
            f"{MAX_SCOPE} (ADR 0275 §1)"
        )
    return _not_held(config, names)


def _lead_first(config: ProjectConfig, names: list[str]) -> list[str]:
    """`names` with its lead first: the primary when it is one of them, else the first the work item may
    change. The lead of a scope of several is the member a reader of a single repository pushes to, so
    never a read-only one (`access: read`); a scope of several read-only members alone is refused."""
    primary = str(config.delivery_section.primary_name)
    if primary in names:
        return [primary, *(n for n in names if n != primary)]
    if len(names) < 2:
        return names
    lead = next((n for n in names if _member(config, n).access == "write"), None)
    if lead is None:
        raise RepositoryRefusedError(
            f"the work item names only read-only repositories ({_quoted(names)}) of the project "
            f"{config.slug}: it changes at least one, name it in `fields.repository`"
        )
    return [lead, *(n for n in names if n != lead)]


def _chosen(
    config: ProjectConfig, fields: Mapping[str, Any] | None, documents: Mapping[str, Any] | None
) -> list[str]:
    """The names of the work item's scope, lead first, each a repository of the project. The cap is the
    caller's to check: `scope` does, `target` does not (the lead does not depend on it)."""
    wanted, kept = asked_scope(fields), fixed_scope(documents)
    repos = config.delivery_section
    if repos.repo is None:
        if wanted is None and kept is None:
            return []
        raise RepositoryRefusedError(
            f"the work item names the repository {_quoted(wanted or kept or [])}, and the project "
            f"{config.slug} holds none"
        )
    if kept is not None and wanted is not None and not set(kept) <= set(wanted):
        raise RepositoryRefusedError(
            f"the work item works on {_quoted(kept)} since its first step on a repository, and its "
            f"`fields.repository` now says {_quoted(wanted)}: a fixed scope may widen, it never loses a "
            "repository on its own; set it back so that it names every one of them, or open another work "
            "item for the others"
        )
    if kept is not None:
        # Widened by its field (ADR 0275 §2): the fixed members first, then the new ones.
        names = [*kept, *(n for n in (wanted or []) if n not in kept)]
    elif wanted is not None:
        names = wanted
    elif repos.effective_work_item_scope == "all":
        names = repos.repository_names()
    else:
        names = [str(repos.primary_name)]
    if (why := _not_held(config, names)) is not None:
        raise RepositoryRefusedError(f"{why}. Set the work item's repository to one of them")
    return _lead_first(config, names)


def _member(config: ProjectConfig, name: str) -> Target:
    repo = config.delivery_section.repository_named(name)
    if repo is None:  # `_chosen` refused any name the project does not hold
        raise RepositoryRefusedError(f"`{name}` is not a repository of the project {config.slug}")
    access: Access = repo.access if isinstance(repo, NamedRepository) else "write"
    return Target(name=name, repo=repo, access=access)


def scope(
    config: ProjectConfig, fields: Mapping[str, Any] | None, documents: Mapping[str, Any] | None
) -> list[Target]:
    """The repositories the work item changes (ADR 0275 §1), its lead first (the primary when it is one
    of them, else the first named), each once: the scope it is fixed to (widened when its field names
    more), else what `fields.repository` names, else the project's `delivery.work_item_scope` (`all`:
    the primary, then the others in declaration order; `primary`: the primary alone). Empty for a
    project without a repository whose work item names none. A project with one repository always gives
    that one, as before ADR 0275; read-only members (`access: read`) are part of the scope.

    Raises `RepositoryRefusedError` for a name the project does not hold, a field that leaves out a
    member of the fixed scope, or a scope of more than `MAX_SCOPE` repositories."""
    names = _chosen(config, fields, documents)
    if len(names) > MAX_SCOPE:
        raise RepositoryRefusedError(
            f"the work item's scope holds {len(names)} repositories of the project {config.slug}, and a "
            f"work item changes at most {MAX_SCOPE} (ADR 0275 §1): name the ones it changes in "
            "`fields.repository`, or set the project's `delivery.work_item_scope` to `primary`"
        )
    return [_member(config, name) for name in names]


def target(
    config: ProjectConfig, fields: Mapping[str, Any] | None, documents: Mapping[str, Any] | None
) -> Target | None:
    """The work item's lead repository, the first of its `scope`: the one it is fixed to, else the one
    `fields.repository` names, else the primary — ADR 0124's target, unchanged for a work item that
    names one repository, and for every work item of a project that holds one. `None` for a project
    without a repository whose work item names none.

    Raises `RepositoryRefusedError` as `scope` does, the cap aside: the lead does not depend on it."""
    names = _chosen(config, fields, documents)
    return _member(config, names[0]) if names else None


def fixing(
    config: ProjectConfig, documents: Mapping[str, Any] | None, found: Target
) -> dict[str, Any] | None:
    """The work item's documents with `found` alone fixed, or `None` when there is nothing to record: a
    project with one repository has nothing to choose, and a fixed work item stays as it is.

    A scope of one repository; `fixing_scope` fixes a whole scope."""
    if not config.delivery_section.repositories or fixed(documents) is not None:
        return None
    return {**(documents or {}), FIXED_KEY: found.name}


def fixing_scope(
    config: ProjectConfig, documents: Mapping[str, Any] | None, members: Sequence[Target]
) -> dict[str, Any] | None:
    """The work item's documents with its scope fixed (ADR 0275 §2): a string for one member, as before,
    a list for several, the lead first. `None` when there is nothing to record: a project with one
    repository has nothing to choose, a scope already fixed to these members stays as it is, and fixing
    never loses a member (narrowing is a person's gesture, `narrowing_removes`). A fixed scope that
    `members` widen is rewritten."""
    if not config.delivery_section.repositories or not members:
        return None
    names = list(dict.fromkeys(m.name for m in members))
    kept = fixed_scope(documents)
    if kept is not None and (set(names) == set(kept) or not set(kept) <= set(names)):
        return None
    return {**(documents or {}), FIXED_KEY: names[0] if len(names) == 1 else names}


def narrowing_removes(fixed: Any, new: Any) -> list[str]:
    """The members of a fixed scope (`repository_fixed`, a string or a list) that a new
    `fields.repository` (a string or a list) leaves out, in the fixed order. Empty when nothing is
    fixed, or when the new value says nothing: the fixed scope then stays as it is. The API refuses the
    change (409) when one of them has a pushed branch or a pull request (ADR 0275 §2)."""
    kept, wanted = _names(fixed), _names(new)
    if kept is None or wanted is None:
        return []
    return [n for n in kept if n not in wanted]


def fixed_name(
    config: ProjectConfig,
    fields: Mapping[str, Any] | None,
    documents: Mapping[str, Any] | None,
    *,
    has_pull_request: bool,
    cloned: bool,
) -> str | None:
    """The repository a work item can no longer leave (the lead of a fixed scope), `None` while its
    target may still change.

    Recorded at its first git activity; a work item with a pull request, or a run that cloned a
    repository, is fixed too, on its current target: it ran before its project held a second one."""
    kept = fixed(documents)
    if kept is not None:
        return kept
    repos = config.delivery_section
    if repos.repo is None or not (has_pull_request or cloned):
        return None
    return asked(fields) or repos.primary_name


def in_every_member(patterns: Sequence[str], members: Sequence[str]) -> list[str]:
    """`patterns` (the policy's denied paths, written from a repository's root: `.github/workflows/**`)
    as they read in a scope of several repositories, whose paths are prefixed with each member's directory
    (ADR 0275 §3, §6): each pattern as it was, then once under every member. A pattern that already names
    a member's directory is kept as it is. A scope of one gets `patterns` unchanged."""
    if len(members) < 2:
        return list(patterns)
    found = list(patterns)
    for pattern in patterns:
        if pattern.split("/", 1)[0] in members:
            continue
        found += [f"{member}/{pattern}" for member in members if f"{member}/{pattern}" not in found]
    return found


def from_labels(labels: Any) -> str | None:
    """The repository a `repository:<name>` label names, the first one; `None` without such a label."""
    for label in labels or ():
        text = str(label)
        if text.startswith(LABEL_PREFIX) and text[len(LABEL_PREFIX) :].strip():
            return text[len(LABEL_PREFIX) :].strip()
    return None


__all__ = [
    "FIXED_KEY",
    "LABEL_PREFIX",
    "RepositoryRefusedError",
    "Target",
    "asked",
    "asked_scope",
    "fixed",
    "fixed_name",
    "fixed_scope",
    "fixing",
    "fixing_scope",
    "from_labels",
    "in_every_member",
    "narrowing_removes",
    "scope",
    "target",
    "unknown",
]
