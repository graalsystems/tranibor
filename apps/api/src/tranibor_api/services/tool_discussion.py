# SPDX-License-Identifier: Apache-2.0
"""A tool's page leads back to its discussion (ADR 0341 §4, S102-19).

Every make writes the next version of the head of its output's name **in its own discussion** (`make_jobs`,
`person_artifacts.write_revision`), and running a tool again runs in that discussion too (`make_again`): the
discussion a head names (`origin`) is the one that wrote its current revision. A copy taken from an offer
(ADR 0338 §1) names the discussion its take opened, its own. So the page's "Discuss this tool" opens
`/ask/<origin>` while that is still a discussion of the tool's owner (`origin_exists`, as the listing says).

When it is not (the discussion was erased, which only a kept artifact outlives, or it is no longer the
owner's, after their account was handed over), `start` opens a new discussion of the assistant that made
the tool, carries the tool to it (`person_artifacts.move_to_discussion`) and seeds it with what the assistant
needs to explain and change it: its title, the file it writes, its current version, request and script. A make
there writes `out/<that file>`, which is the head's next version (`recipe_proposals.revises` keeps a changed
recipe a new version even when what it made is the same). A copy's new discussion stays one that starts no
make (`tool_offers.refuse_in_a_taken_discussion`): its script is its offer owner's.

Refused: 404 for anyone but the owner; 409 `no_recipe` for an artifact no make wrote, `discussion_open` (with
`discussion_id`) while its discussion is still the owner's, `assistant_gone`; 403 `not_in_audience` when the
owner no longer uses the assistant. Their session only.
"""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentSessionRecord, AssistantInstallation, Organization
from ..decision_session import require_person_session
from ..errors import ApiError
from ..rbac import Permission, Principal
from ..schemas.tool_offers import ToolDiscussion
from . import make_jobs, person_artifacts
from .assistant_access import holds

#: The refusals, each with its `code`.
DISCUSSION_OPEN: Final = "discussion_open"
ASSISTANT_GONE: Final = "assistant_gone"
NOT_IN_AUDIENCE: Final = "not_in_audience"
#: What the new discussion of a tool says first: the platform's words, then its recipe as data.
SEEDED: Final = (
    "This discussion continues the tool {title}: the discussion that wrote it is no longer yours to open. "
    "Its current version is {version}; it writes `out/{output}`. Ask me to explain a figure or to change it: "
    "a change made here is its next version, as long as it still writes `out/{output}`, and I call its reads "
    "here again before I propose it.\n\nWhat it was asked for:\n\n{question}\n\nIts script:\n\n"
    "~~~~python\n{script}\n~~~~"
)
SEEDED_COPY: Final = (
    "This discussion holds the tool {title}, which you took from an offer: the discussion of your copy is "
    "no longer yours to open. Its script is its owner's: set its values, its schedule and run it from its "
    "page; no other make is started here."
)


def _refused(status: int, code: str, sentence: str, **extra: Any) -> ApiError:
    title = {403: "Forbidden", 409: "Conflict"}[status]
    return ApiError(status, title, sentence, extra={"code": code, **extra})


async def _is_the_owners(session: AsyncSession, origin: str, owner: str, org_id: str) -> bool:
    """Whether `origin` is still a discussion of the head's owner, in its organisation."""
    record = await session.get(AgentSessionRecord, origin)
    return (
        record is not None
        and record.kind == "conversation"
        and record.user_id == owner
        and record.org_id == org_id
    )


async def start(session: AsyncSession, principal: Principal, artifact_id: str) -> ToolDiscussion:
    """A new discussion for the owner's tool whose discussion is gone or is no longer theirs (the module's
    docstring): the tool moves to it, and it is seeded with the tool's recipe."""
    from .assistant_conversations import open_assistant_conversation
    from .make_again import NO_RECIPE

    require_person_session(principal, "starting a discussion of a tool")
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    made = await person_artifacts.made_revision(session, head)
    recipe = make_jobs.recipe_of(made) if made is not None else None
    if made is None or recipe is None:
        raise ApiError(
            409,
            "Conflict",
            "this artifact was not made by a script: it is no tool to discuss",
            extra={"code": NO_RECIPE},
        )
    if await _is_the_owners(session, head.origin, head.owner_user_id, head.org_id):
        raise _refused(
            409,
            DISCUSSION_OPEN,
            "the discussion that wrote this tool is still yours: open it to discuss the tool",
            discussion_id=head.origin,
        )
    organisation = await session.get(Organization, head.org_id)
    installation = (
        await session.get(AssistantInstallation, head.installation_id) if head.installation_id else None
    )
    if organisation is None or installation is None:
        raise _refused(409, ASSISTANT_GONE, "the assistant that made this tool is no longer installed")
    if not holds(principal, Permission.ASSISTANT_USE, organisation.slug, installation):
        raise _refused(
            403,
            NOT_IN_AUDIENCE,
            "this tool was made with an assistant you no longer use: ask its owners for it",
        )
    record = await open_assistant_conversation(session, principal, organisation.slug, installation.slug, None)
    title = head.title or head.name
    record.title = title[:200]
    await person_artifacts.move_to_discussion(session, head, principal, record)
    taken = person_artifacts.taken_offer_of(head) is not None
    said = (
        SEEDED_COPY.format(title=title)
        if taken
        else SEEDED.format(
            title=title,
            version=made.version,
            output=head.name,
            question=recipe.question,
            script=recipe.script,
        )
    )
    record.messages = [*(record.messages or []), {"role": "assistant", "content": said}]
    await session.flush()
    return ToolDiscussion(artifact_id=head.id, discussion_id=record.id, version=made.version, taken=taken)


__all__ = ["ASSISTANT_GONE", "DISCUSSION_OPEN", "NOT_IN_AUDIENCE", "start"]
