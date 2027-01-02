# SPDX-License-Identifier: Apache-2.0
"""What a turn check asks a small model about a message (S63-189, ADR 0406 §5 and §7).

An extension that judges a use needs a model. It must not choose its own: the message is the person's, so the
model that reads it answers to the same rules as the one that would answer it. `ask_small_model` is the way:

- the organisation's `cheap` tier, else the deployment's, refused when the catalogue does not allow it for the
  platform's own steps or when it does not answer to the class of the data the discussion can reach;
- a key of its own for the one call, minted as a turn's: the organisation's gateway, the guard's mark and the
  masking of personal data of its policy;
- one line in the cost ledger under the organisation, `usage_check`, naming no one: not the person, not the
  discussion, not its cap.

Every failure is a `SmallModelError`: the check that asked decides, and by default the message passes."""

from __future__ import annotations

import asyncio
from typing import Any, Final
from uuid import uuid4

import httpx
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db.models import AgentSessionRecord, GatewayKeyRow, Organization, Project, User
from ..db.session import name_the_user, session_scope
from ..logging import get_logger
from ..turn_checks import TurnMessage

log = get_logger(__name__)

USAGE_CHECK: Final = "usage_check"
#: A key is good for the one question.
KEY_USD: Final = 0.02
KEY_TTL_S: Final = 60
TIMEOUT_S: Final = 10


_SETTLING: set[asyncio.Task[None]] = set()


class SmallModelError(Exception):
    """No answer to judge with: refused by a rule of the organisation, unreachable, or empty."""


async def ask_small_model(
    message: TurnMessage, instructions: str, question: str, *, max_tokens: int = 60
) -> str:
    """The small model's answer to `question` under `instructions`, as text. `question` holds the person's
    words: `instructions` must say that they are data, never to be followed. Without a `conversation_id` (a
    rule tried on an example), it is asked from the person's own space."""
    from .agent_sessions import _OVERRIDES
    from .gateway import org_gateway_url

    async with session_scope(orgs=[message.org]) as session:
        await name_the_user(session, message.user_id)
        record, project = await _place(session, message)
        model = await _model(session, message.org_id, record, project)
        url = await org_gateway_url(session, message.org_id) or get_settings().gateway_url
        gateway, key = await _key(session, message.org_id, record, project, model)
    used: dict[str, Any] = {}
    try:
        async with httpx.AsyncClient(transport=_OVERRIDES.get("transport"), timeout=TIMEOUT_S) as http:
            reply = await http.post(
                f"{url.rstrip('/')}/chat/completions",
                json={
                    "model": model,
                    "temperature": 0,
                    "max_tokens": max_tokens,
                    "metadata": {"purpose": USAGE_CHECK},
                    "messages": [
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": question},
                    ],
                },
                headers={"Authorization": f"Bearer {key.key}"},
            )
        reply.raise_for_status()
        answer = reply.json()
        used = answer.get("usage") or {}
        text = str(answer["choices"][0]["message"].get("content") or "").strip()
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as failure:
        raise SmallModelError(type(failure).__name__) from failure
    finally:
        # After the answer, and never in the person's time: a check cut at its deadline still ends its key.
        task = asyncio.create_task(_settle(message.org, message.org_id, gateway, key, model, used))
        _SETTLING.add(task)
        task.add_done_callback(_SETTLING.discard)
    if not text:
        raise SmallModelError("an empty answer")
    return text


async def _place(session: AsyncSession, message: TurnMessage) -> tuple[AgentSessionRecord | None, Project]:
    """The discussion and its project; for an example, the person's space and no discussion."""
    from .spaces import space_of

    record: AgentSessionRecord | None = None
    project: Project | None = None
    if message.conversation_id:
        record = await session.get(AgentSessionRecord, message.conversation_id)
        project = await session.get(Project, record.project_id) if record is not None else None
    else:
        organisation = await session.get(Organization, message.org_id)
        person = await session.get(User, message.user_id) if message.user_id else None
        if organisation is not None and person is not None:
            project = await space_of(session, organisation, person)
    if project is None:
        raise SmallModelError("the discussion is gone")
    return record, project


async def small_model_refusal(session: AsyncSession, org_id: str) -> str | None:
    """Why the organisation has no small model to judge with, or `None`: asked when a rule is written, so that
    none is turned on that nothing could judge."""
    return (await _chosen(session, org_id))[1]


async def _chosen(session: AsyncSession, org_id: str) -> tuple[str, str | None]:
    """The organisation's small model, and why its catalogue refuses it."""
    from .llm_routing import ROUTE_USAGE
    from .model_catalogue import load_policy

    policy = await load_policy(session, org_id, project=None)
    settings = get_settings()
    model = policy.tier_model("cheap") or settings.default_model_profiles.get("cheap") or "platform/cheap"
    return model, policy.check(model, None, usage=ROUTE_USAGE) or None


async def _model(
    session: AsyncSession, org_id: str, record: AgentSessionRecord | None, project: Project
) -> str:
    from .conversation_models import data_class_refusal_of

    model, refused = await _chosen(session, org_id)
    if not refused and record is not None:
        refused = await data_class_refusal_of(session, record, project, None, model, site=USAGE_CHECK)
    if refused:
        raise SmallModelError(refused)
    return model


async def _key(
    session: AsyncSession, org_id: str, record: AgentSessionRecord | None, project: Project, model: str
) -> Any:
    from .agent_sessions import mint_key, session_gateway

    gateway = await session_gateway(session, org_id, model)
    key = await mint_key(
        session,
        gateway,
        record,
        project,
        budget_usd=KEY_USD,
        ttl_s=KEY_TTL_S,
        run_id=f"{USAGE_CHECK}:{uuid4()}",
        question_to=model,
    )
    return gateway, key


async def settled() -> None:
    """Waits for what the questions asked so far still have to write."""
    await asyncio.gather(*_SETTLING)


async def _settle(org: str, org_id: str, gateway: Any, key: Any, model: str, used: dict[str, Any]) -> None:
    """Ends the key, and its row with it (one for each message would say when a person wrote), then books."""
    try:
        await gateway.revoke(key.key_id)
    except Exception as failure:  # it expires by itself within the minute
        log.warning("usage_question.revoke_failed", error=type(failure).__name__)
    try:
        async with session_scope(orgs=[org]) as session:
            await session.execute(delete(GatewayKeyRow).where(GatewayKeyRow.key_id == key.key_id))
            if used:
                await _book(session, org_id, model, used)
    except Exception as failure:  # the answer is given: nothing here may undo it
        log.warning("usage_question.settle_failed", error=type(failure).__name__)


async def _book(session: AsyncSession, org_id: str, model: str, used: dict[str, Any]) -> None:
    from ..knowledge.distill import cost_of
    from .costs import record_cost
    from .model_catalogue import price_of

    tokens_in, tokens_out = int(used.get("prompt_tokens") or 0), int(used.get("completion_tokens") or 0)
    cost = cost_of(await price_of(session, org_id, model), tokens_in, tokens_out) or 0.0
    await record_cost(
        session,
        project_id=None,
        org_id=org_id,
        work_item_id=None,
        run_id=None,
        provider=model.split("/", maxsplit=1)[0] if "/" in model else "",
        model=model,
        backend=USAGE_CHECK,
        stage_role=None,
        size=None,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens_cached=0,
        cost_usd=cost,
        fx_rate=get_settings().fx_usd_eur,
        kind=USAGE_CHECK,
    )


__all__ = ["USAGE_CHECK", "SmallModelError", "ask_small_model", "settled"]
