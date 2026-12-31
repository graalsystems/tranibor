# SPDX-License-Identifier: Apache-2.0
"""Who reads a person's artifact: the one function every door goes through (S95-02, ADR 0295 §8).

A person's output (`ArtifactHead`) is its owner's, and, once shared (S95-06, §7 and §9), its readers': the
people a grant names, in person, through one of their groups, through a project they are a member of, or
as members of the organisation. Not another member's, and not an administrator's, whatever their role (§3).
Every route and every listing that serves a head, its revisions or their bytes asks `readable` first,
through `services.person_artifacts`; `tests/architecture/
test_person_artifacts_are_read_through_one_function.py` fails for a module that reads them another way.

`readable` answers WHO the caller is to the artifact, because a reader sees less than the owner: the
published version (its content, its exports, its digest, its provenance), the owner's name, and nothing else
(§9). It says no (`None`) to everyone else, and a door answers 404 then, never 403: nothing tells an
artifact that exists from one that does not.

A reader is a person (not a machine account), a member of the artifact's organisation now, named by a grant
now, of an artifact that has a published version, in an organisation whose setting still lets that version
be shared (`artifact_policy.may_share`: an administrator who turns sharing off, or restricted sharing off,
stops the reads, not only the next share), that is not a copy of a work item's output marked since
(S95-11), and whose owner holds a role in that organisation or lost it less
than `person_artifacts.HELD_FOR_DAYS` ago (ADR 0295 §7, amended): a membership that ends by mistake, and
comes back within that time, takes nothing from the readers. Past it the retention pass hands the artifact to
one of its readers or stops its sharing (`artifact_grants.settle_departures`); should that pass not run, the
readers stop reading a day later, since nobody could unshare the artifact. Nothing is cached between the grant
and the read.

Who holds a grant is the rule of knowledge grants (`knowledge.access.subjects_of`, ADR 0081 and 0160), with
two differences: a person is named by their id only (an artifact is never shared with an address), and the
organisation is a subject (`org`, named by its id).

`owns` is the other question (S95-04, §6): who keeps an artifact, erases it, shares it and publishes it. Its
owner, and a grant never widens it: a reader reads, and decides nothing.

`edits` is the third (S97-09c, ADR 0314 §3, which amends §7): who writes an artifact's SHARED records. Its
owner, and a reader one of whose grants holds the role `editor`. It widens nothing else.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from tranibor_core.artifact_sharing import ArtifactSharing

from ..db.models import ArtifactGrant, ArtifactHead, ArtifactRecord
from ..db.models.artifact_sharing import EDITOR
from ..knowledge.access import subjects_of
from ..rbac import Principal
from . import artifact_policy


class Access(StrEnum):
    """What the caller is to the artifact."""

    OWNER = "owner"
    READER = "reader"


@dataclass(frozen=True, slots=True)
class Shared:
    """What `readable` is told of a head that is not the caller's own, read now, in the request."""

    #: The slug of the head's organisation, as the principal's roles are keyed.
    org: str
    #: The organisation's setting `artifacts.sharing`.
    sharing: ArtifactSharing
    #: The head's grants; those that name the caller are enough.
    grants: Sequence[ArtifactGrant] = ()
    #: The revision `published_version` names, or `None` when there is none.
    published: ArtifactRecord | None = None
    #: Whether the head's owner still holds a role in the head's organisation, or lost it too recently for
    #: the artifact to be settled (`person_artifacts.owner_stands`): `False` unless the door read so.
    owner_stands: bool = False
    #: For a copy of a work item's output (S95-11): whether that work item is marked by a restricted base
    #: NOW (ADR 0114); `None` when the door did not read it, or the work item is gone. Nobody reads then.
    source_marked: bool | None = None


def _a_member(principal: Principal, org: str) -> bool:
    return org in principal.org_roles or any(key.startswith(f"{org}/") for key in principal.project_roles)


def subjects(principal: Principal, org: str, org_id: str) -> frozenset[tuple[str, str]]:
    """Every (subject type, subject) a grant on an artifact of the organisation `org` may name that
    `principal` holds: none for anyone who is not a person, or not a member of it."""
    if not principal.user_id or principal.kind != "user" or not _a_member(principal, org):
        return frozenset()
    held = {(kind, subject) for kind, subject in subjects_of(principal, org) if kind != "user"}
    return frozenset(held | {("user", principal.user_id), ("org", org_id)})


def subject_keys(principal: Principal, organisations: Mapping[str, str]) -> list[str]:
    """`subjects` for each organisation (`{slug: id}`), as the database reads them (`app.current_subjects`,
    `db.session.name_the_subjects`): `<org id>:<type>:<subject>`."""
    return sorted(
        f"{org_id}:{kind}:{subject}"
        for org, org_id in organisations.items()
        for kind, subject in subjects(principal, org, org_id)
    )


def readable(principal: Principal, head: ArtifactHead, shared: Shared | None = None) -> Access | None:
    """What `principal` is to `head`: its owner, a reader of its published version, or nobody (`None`).

    `shared` is what the door read for a head that is not the caller's own; without it only the owner
    reads."""
    if owns(principal, head):
        return Access.OWNER
    if shared is None or not read_by_its_readers(head, shared):
        return None
    held = subjects(principal, shared.org, head.org_id)
    named = any(
        grant.head_id == head.id and (grant.subject_type, grant.subject) in held for grant in shared.grants
    )
    return Access.READER if named else None


def read_by_its_readers(head: ArtifactHead, shared: Shared) -> bool:
    """Whether `head` is read by the people its grants name at all: everything `readable` asks of a reader
    that does not depend on who they are. It has a published version, which `shared` holds; the
    organisation's setting lets that version be shared; its owner stands; and a copy of a work item's output
    says what its work item says now.

    `readable` asks it for each caller, so the two cannot disagree. A caller that would ask `readable` of
    many people about one head (the hand-over of what a leaver shared, `person_artifacts`) asks it once
    first: when it says no, `readable` answers a reader to nobody (#4018). It says nothing of the owner, who
    reads their own whatever it answers, and yes names no reader: `readable` still decides for each."""
    if head.published_version is None or shared.published is None:
        return False
    if shared.published.head_id != head.id or shared.published.version != head.published_version:
        return False
    if not artifact_policy.may_share(shared.sharing, shared.published):
        return False
    if not shared.owner_stands:
        return False
    return head.source_work_item_id is None or _as_the_work_item_is_now(shared)


def _as_the_work_item_is_now(shared: Shared) -> bool:
    """Whether the published copy of a work item's output says what its work item says now (ADR 0295 §14). A
    mark covers everything under the work item, what was written before it included (ADR 0114 §1), and is
    read as it is now (§2): a copy published while the work item was not marked is read by nobody once it
    is, until its owner confirms it, which publishes a restricted revision (`person_artifacts.restated`)."""
    if shared.source_marked is None or shared.published is None:
        return False
    return not shared.source_marked or bool(shared.published.restricted)


def owns(principal: Principal, head: ArtifactHead) -> bool:
    """Whether the artifact is `principal`'s own: the only person who keeps it, erases it, shares it and
    publishes it."""
    return bool(principal.user_id) and head.owner_user_id == principal.user_id


def edits(principal: Principal, head: ArtifactHead, shared: Shared | None = None) -> bool:
    """Whether `principal` writes the shared records of `head` (ADR 0314 §3): its owner, or a reader whom a
    grant of role `editor` names. Whoever `readable` does not let read writes nothing, whatever its grants."""
    if owns(principal, head):
        return True
    if shared is None or readable(principal, head, shared) is not Access.READER:
        return False
    held = subjects(principal, shared.org, head.org_id)
    return any(
        grant.head_id == head.id and grant.role == EDITOR and (grant.subject_type, grant.subject) in held
        for grant in shared.grants
    )
