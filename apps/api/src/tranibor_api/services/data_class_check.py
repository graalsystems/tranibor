# SPDX-License-Identifier: Apache-2.0
"""The check that binds a model to the data its agent can reach (ADR 0351 §8, S106-13).

One function, `data_class_refusal`, called right after `model_refusal` wherever a model is accepted for a run,
a session or a conversation, and before any key is minted. The mode is the organisation's:

- `off` (every organisation until it chooses): returns None and computes nothing else, so a deployment that
  never wrote a policy pays nothing and changes nothing;
- `report`: the sentence is computed and the event `tranibor.security.data_class_checked` is recorded with
  `would_refuse: true`, and the model is accepted;
- `enforce`: the sentence is returned for the caller to refuse as it refuses a `model_refusal`, and the same
  event is recorded with `refused: true`.

A model with no row in the organisation's catalogue (one the gateway lists in `open` mode and nobody
synced) has no facts: every fact is unknown, and an unknown fact satisfies no condition (ADR 0324). Only
agent usages are checked here; `embed`, `decide`, `distill`, `route` and `eval` are reported elsewhere
and never refused (ADR 0351 §10).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core import data_classes as rules_of
from tranibor_core.data_classes import ModelFacts

from ..db.models import ModelCatalogueRow, Organization, Project, Run
from . import data_policy
from .data_reach import Reach
from .events import persist_event
from .model_catalogue import load_policy, model_facts

#: A reach, or what computes it: the check asks only when the mode is not `off`.
ReachSource = Reach | Callable[[], Awaitable[Reach]]

#: What the caller says of the place that asks, kept in the event: `site` (which gate), `agent`, `session_id`,
#: `conversation_id`, `run_id`, and the `project` (slug) and `project_id` the event is filed under.
Where = Mapping[str, Any]
_FILED_UNDER = ("project", "project_id", "subject")


async def catalogue_row(
    session: AsyncSession, org_id: str, names: Sequence[str | None]
) -> ModelCatalogueRow | None:
    """The organisation's row for the first of `names` that has one: the name the run calls, then the model
    behind the alias. Its own function so that a test can prove `off` never reads the catalogue."""
    wanted = [n for n in dict.fromkeys(names) if n]
    if not wanted:
        return None
    rows = {
        row.model_name: row
        for row in (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name.in_(wanted)
                )
            )
        ).scalars()
    }
    return next((rows[n] for n in wanted if n in rows), None)


async def data_class_refusal(
    session: AsyncSession,
    organisation: Organization,
    *,
    model_name: str,
    reach: ReachSource,
    where: Where,
    provider_model: str | None = None,
    asked: bool = True,
) -> str | None:
    """The sentence that refuses `model_name` for what its caller can reach, or None.

    None in `off` and in `report` (which records the event), the sentence in `enforce`. `provider_model` is
    the model behind an alias, the catalogue row's second chance. `asked` false: nobody asked for the model,
    a screen wants to know whether to offer it, and no event is recorded."""
    policy = data_policy.load_policy(organisation)
    if policy["mode"] == "off":
        return None
    found = reach if isinstance(reach, Reach) else await reach()
    row = await catalogue_row(session, organisation.id, [model_name, provider_model])
    facts = model_facts(row) if row is not None else ModelFacts()
    # The sentence names the model the caller asked for, whichever row spoke for it.
    facts = replace(facts, model_name=model_name)
    sentence = rules_of.refusal(facts, found.data_class, found.raised_by, policy["rules"])
    if sentence is None:
        return None
    enforced = policy["mode"] == "enforce"
    if not asked:
        return sentence if enforced else None
    await _record(
        session,
        organisation,
        where,
        {
            "mode": policy["mode"],
            "model": model_name,
            "data_class": found.data_class,
            "raised_by": found.raised_by,
            "raised_by_kind": found.raised_by_kind,
            "would_refuse": not enforced,
            "refused": enforced,
            "sentence": sentence,
        },
    )
    return sentence if enforced else None


async def _record(
    session: AsyncSession, organisation: Organization, where: Where, payload: dict[str, Any]
) -> None:
    """The event, in a transaction of its own: a refusal rolls the caller's back, and the refusal is what the
    event is for. When the caller's transaction has written, it waits for that transaction's end (a second
    writer would wait for the lock its own caller holds, #2031)."""
    filed = {k: where[k] for k in _FILED_UNDER if k in where}
    body = {
        **{k: v for k, v in where.items() if k not in _FILED_UNDER},
        **payload,
        "org_id": organisation.id,
        "organisation": organisation.slug,
    }

    async def write() -> None:
        from ..db.session import session_scope

        async with session_scope(orgs="*") as own:
            await persist_event(
                own,
                EventType.SECURITY_DATA_CLASS_CHECKED,
                project_id=filed.get("project_id"),
                project_slug=filed.get("project"),
                subject=filed.get("subject"),
                **body,
            )

    from ..db.session import after_end, wrote_in_transaction

    if wrote_in_transaction(session):
        after_end(session, write)
    else:
        await write()


async def run_refusal(
    session: AsyncSession,
    project: Project,
    run: Run,
    *,
    model_name: str,
    provider_model: str | None,
    work_item: str,
    role: str,
) -> str | None:
    """The verdict on the model of a real run, for the orchestrator's `mint_run_key` (the orchestrator
    imports this one name). First the catalogue, read again before the key: a model no longer enabled for the
    organisation, nor granted to the run's project (ADR 0384). Then the class of what the run's agent version,
    or its trial's draft, can reach."""
    from .data_reach import run_reach

    catalogue = await load_policy(session, project.org_id, project=project.slug)
    if (closed := catalogue.admission_refusal(model_name, provider_model)) is not None:
        return closed

    organisation = await session.get(Organization, project.org_id)
    if organisation is None:
        return None
    return await data_class_refusal(
        session,
        organisation,
        model_name=model_name,
        provider_model=provider_model,
        reach=lambda: run_reach(session, organisation, project, run),
        where={
            "site": "mint_run_key",
            "project": project.slug,
            "project_id": project.id,
            "subject": work_item,
            "run_id": run.id,
            "work_item": work_item,
            "agent": run.agent_slug,
            "role": role,
        },
    )
