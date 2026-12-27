# SPDX-License-Identifier: Apache-2.0
"""`POST /orgs/{org}/mentionables` (S109-06, ADR 0362 §9): what `@` offers, each kind from its own module.
A read that comes as a POST: what is typed travels in the body, never in an address a proxy logs."""

from __future__ import annotations

from typing import Final

from fastapi import APIRouter

from ..deps import Db, Me
from ..errors import ApiError, forbidden, not_found
from ..schemas.mentionables import MentionChoice, MentionChoices, MentionGroup, MentionQuery
from ..services.agent_governance import is_member
from ..services.named_objects.base import Asker, Named
from ..services.named_objects.base import Query as Wanted
from ..services.named_objects.matching import clean_title
from ..services.named_objects.registry import KINDS
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["ui"])

#: What a bare `@` lists: what a person works on and names most, each cheap to sort by its last change.
#: The others are one `kind` away, and every kind is searched once a letter is typed.
UNASKED: Final = ("project", "work_item", "artifact", "knowledge_base", "discussion")


async def _resolve(who: Asker, kind: str, ref: str) -> Named | None:
    handler = KINDS.get(kind)
    if handler is None or not ref or not ref.isprintable():
        return None
    try:
        return await handler.resolve(who, ref)
    except ApiError:
        return None


async def _offered(who: Asker) -> list[str]:
    """The kinds the caller may ask for: a module says no with `offered`; without it, any member may."""
    found = []
    for name, handler in KINDS.items():
        offered = getattr(handler, "offered", None)
        if offered is None or await offered(who):
            found.append(name)
    return found


def _asked(offered: list[str], kind: str | None, words: str, within: Named | None) -> list[str]:
    if within is not None:
        offered = [name for name in offered if within.kind in KINDS[name].inside]
    if kind is not None:
        offered = [name for name in offered if name == kind]
    elif within is None and not words:
        offered = [name for name in offered if name in UNASKED]
    # A repository's files are read from the forge: only when asked for by name, inside a project.
    if kind != "file" or within is None:
        offered = [name for name in offered if name != "file"]
    return offered


def _choice(one: Named) -> MentionChoice:
    return MentionChoice.model_validate(
        {
            "kind": one.kind,
            "ref": one.ref,
            "title": clean_title(one.title),
            "detail": clean_title(one.detail) if one.detail else None,
            "codes": list(one.codes),
            "project": one.project,
            "layout": one.layout,
            "opens": one.opens,
        }
    )


@router.post("/orgs/{org}/mentionables", response_model=MentionChoices, operation_id="listMentionables")
async def list_mentionables(org: str, body: MentionQuery, session: Db, principal: Me) -> MentionChoices:
    """What the caller may name in a message: exactly what the message then accepts."""
    # Before the lookup: an organisation's existence is not told to a stranger. An embed's token reaches its
    # assistant alone (ADR 0139): through it, nothing is named.
    if principal.credential == "frame" or not is_member(principal, org):
        raise forbidden(f"naming the objects of {org} requires being a member of it")
    organisation = await organisation_by_slug(session, org)
    who = Asker(session, principal, organisation)
    about = await _resolve(who, "project", body.project) if body.project else None
    if about is not None:
        who = Asker(session, principal, organisation, about.row)
    inside = None
    if body.within:
        outer, _, ref = body.within.partition(":")
        inside = await _resolve(who, outer, ref)
        if inside is None:
            raise not_found("Object", "within")  # nothing of the body is repeated
    words = clean_title(body.q)
    offered = await _offered(who)
    groups = []
    for name in _asked(offered, body.kind, words, inside):
        found, more = await KINDS[name].find(who, Wanted(words, body.limit, inside))
        if found:
            items = [_choice(one) for one in found]
            groups.append(MentionGroup.model_validate({"kind": name, "items": items, "more": more}))
    return MentionChoices.model_validate({"q": body.q, "groups": groups, "kinds": offered})
