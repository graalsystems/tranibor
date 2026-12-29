# SPDX-License-Identifier: Apache-2.0
"""A dictated note becomes text, through the project's gateway (S112-33, ADR 0391).

The model is the organisation's `apps_transcription_model` and never a guess. The recording is read into
memory, sent once and dropped: it is written to no disk, no store and no log, and its words are returned,
not kept. The call is bounded like any other: the catalogue and its grants, the permission rules, the
data class, what is left of the project's day, a virtual key capped at that and revoked after.

**Behind the wall by project.** Everything here reads and writes the customer's project. One figure does
not: the organisation's monthly cap sums every project. It is read as one number by
`organisation_spend.spent_and_reserved`, which lifts the wall for those two sums only.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass, replace
from typing import Final
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request
from tranibor_adapters.base import (
    TRANSCRIPTION_METADATA_KEY,
    GatewayAdapter,
    Transcriber,
    Transcription,
)
from tranibor_adapters.errors import UpstreamError
from tranibor_contracts.policy import Policy
from tranibor_core.app_settings import apps_transcription_model_of
from tranibor_core.domain import Spend
from tranibor_core.permissions import model_refusal
from tranibor_core.policy import PolicyEngine

from ... import audit
from ...app_sessions import AppContext
from ...config import get_settings
from ...db.models import GatewayKeyRow, ModelCatalogueRow, Organization, Project
from ...db.models.gateway import ModelCatalogueGrantRow
from ...db.session import release_connection
from ...errors import ApiError, unprocessable
from ...logging import get_logger
from ...rate_limit import RateLimiter
from ..agent_sessions import project_team
from ..budget_alerts import check_project_day
from ..budgets import (
    DEFAULT_FLOOR_USD,
    lock_budget_scopes,
    open_reservations,
    project_spent_since,
    reserve,
    start_of_day,
    start_of_month,
)
from ..costs import record_cost
from ..data_class_check import data_class_refusal
from ..data_reach import project_reach
from ..definitions import ceiling_of, effective_policy
from ..gateway import project_gateway
from ..model_catalogue import load_policy, price_of, priced_spend, provider_model_of
from ..permission_rules import levels_for
from ..usage_activity import APP, record_activity
from .organisation_spend import spent_and_reserved

log = get_logger("tranibor.app_speech")

#: The largest recording. Five minutes of what a phone records are under it; the length in seconds is not
#: read, for a `MediaRecorder` file often has none in its header.
MAX_BYTES: Final = 10 * 1024 * 1024
#: What the multipart envelope adds to the file.
ENVELOPE: Final = 64 * 1024
#: The most one note reserves of the project's day, and the cap of its key.
CALL_CAP_USD: Final = 0.50
KEY_TTL_S: Final = 300
#: Ten a minute per person, per replica (as `rate_limit.py`: there is no shared store).
LIMITER: Final = RateLimiter(10)
#: In `cost_ledger.backend`: the line of a dictation in an app.
_USAGE: Final = "transcribe"
#: The first bytes of an `ftyp` box that are pictures, not sound.
_PICTURES: Final = (b"heic", b"heix", b"mif1", b"msf1", b"avif", b"avis")


def _off(why: str) -> ApiError:
    """One answer for "no model" and "not this model": the person of the app is told it is off, and
    nothing of the organisation's catalogue or data policy."""
    log.info("app_speech.off", reason=why)
    return ApiError(409, "Conflict", "dictation is not available here", extra={"code": "transcription_off"})


def _refused(code: str, detail: str) -> ApiError:
    error = unprocessable(detail, [{"loc": ["body", "file"], "msg": detail}])
    error.extra["code"] = code
    return error


def admit(user_id: str) -> None:
    admitted, wait = LIMITER.admits(user_id)
    if not admitted:
        raise ApiError(
            429, "Too many requests", f"more than {LIMITER.per_minute} notes a minute", retry_after=wait
        )


# ───────────────────────────── the recording ─────────────────────────────


class _InMemory(MultiPartParser):
    """Starlette writes a file of a form to disk past 1 MiB; a recording never goes there."""

    spool_max_size = MAX_BYTES + ENVELOPE + 1


def _too_large() -> ApiError:
    return _refused("too_large", f"a recording holds {MAX_BYTES} bytes at most")


async def read_recording(request: Request) -> bytes:
    """The multipart field `file`, in memory, refused as soon as it passes the limit."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES + ENVELOPE:
        raise _too_large()

    async def _bounded() -> AsyncGenerator[bytes, None]:
        read = 0
        async for chunk in request.stream():
            read += len(chunk)
            if read > MAX_BYTES + ENVELOPE:
                raise _too_large()
            yield chunk

    if not request.headers.get("content-type", "").startswith("multipart/form-data"):
        raise _refused("not_audio", "expected a multipart body with a `file`")
    try:
        form = await _InMemory(request.headers, _bounded(), max_files=1, max_fields=1).parse()
    except MultiPartException as exc:
        raise _refused("not_audio", exc.message) from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise _refused("not_audio", "expected a `file` in the multipart body")
        data = await upload.read(MAX_BYTES + 1)
    finally:
        await form.close()
    if len(data) > MAX_BYTES:
        raise _too_large()
    return data


def media_type_of(data: bytes) -> str:
    """What the first bytes say the recording is; what the client declares is not believed."""
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if data[4:8] == b"ftyp" and data[8:12] not in _PICTURES:
        return "audio/mp4"
    # MP3: an ID3 tag, or a frame sync of layer III (the same sync with layer 0 is ADTS AAC).
    if data.startswith(b"ID3") or (
        len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0 and data[1] & 0x06 == 0x02
    ):
        return "audio/mpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    raise _refused("not_audio", "the file is no webm, mp4, mpeg, wav or ogg audio")


# ───────────────────────────── the model ─────────────────────────────


async def _catalogue_refusal(
    session: AsyncSession, organisation: Organization, project: Project, model: str
) -> str | None:
    """The organisation's catalogue on `model` in this project: enabled, or granted to it (ADR 0384), and
    priced. The catalogue has no usage for a transcription: naming the model in the setting says it."""
    policy = await load_policy(session, organisation.id)
    entry = policy.entries.get(model)
    if entry is not None:
        granted = (
            await session.execute(
                select(ModelCatalogueGrantRow.id)
                .join(ModelCatalogueRow, ModelCatalogueRow.id == ModelCatalogueGrantRow.entry_id)
                .where(
                    ModelCatalogueRow.org_id == organisation.id,
                    ModelCatalogueRow.model_name == model,
                    ModelCatalogueGrantRow.project_id == project.id,
                )
            )
        ).first() is not None
        policy.entries[model] = replace(
            entry, enabled=entry.enabled or granted, usages=(*entry.usages, _USAGE)
        )
    return policy.check(model, None, usage=_USAGE)


async def _model_of(session: AsyncSession, organisation: Organization, project: Project) -> str:
    model = apps_transcription_model_of(organisation.settings)
    if model is None:
        raise _off("the organisation names no model")
    refusal = await _catalogue_refusal(session, organisation, project, model) or model_refusal(
        await levels_for(session, project, None), model
    )
    if refusal is not None:
        raise _off(refusal)
    return model


async def _class_refusal(
    session: AsyncSession, organisation: Organization, project: Project, model: str, *, app: str | None = None
) -> str | None:
    """Why the data of this project may not reach `model` (ADR 0351), or None. `app`: who asks for it; without
    one, a screen wants to know whether to offer it, and nothing is recorded."""
    return await data_class_refusal(
        session,
        organisation,
        model_name=model,
        provider_model=await provider_model_of(session, organisation.id, model),
        reach=project_reach(organisation, project),
        where={
            "site": "app.transcription",
            "project": project.slug,
            "project_id": project.id,
            "subject": app,
        },
        asked=app is not None,
    )


async def transcription_on(session: AsyncSession, organisation: Organization, project: Project) -> bool:
    """Whether `features` of an app holds `transcription`: what `transcribe` would refuse is not offered."""
    try:
        model = await _model_of(session, organisation, project)
    except ApiError:
        return False
    return await _class_refusal(session, organisation, project, model) is None


# ───────────────────────────── the call ─────────────────────────────


async def _reserve(
    session: AsyncSession, organisation: Organization, project: Project, policy: Policy
) -> float:
    """What the note may spend: what is left of the project's day, and of the organisation's month."""
    day = PolicyEngine(policy).daily_budget()
    ceiling = ceiling_of(organisation)
    month = ceiling.budgets.monthly_org_usd if ceiling is not None else None
    # Taken together, until the key that holds the reservation is committed: two notes, of two customers too,
    # never both read the same remainder.
    scopes = [f"project:{project.id}"] if day is not None else []
    if month is not None:
        scopes.append(f"org:{organisation.id}")
    await lock_budget_scopes(session, scopes)
    left: dict[str, float | None] = {"call": CALL_CAP_USD}
    if day is not None:
        left["project_day"] = (
            day
            - await project_spent_since(session, project.id, start_of_day())
            - await open_reservations(session, project_id=project.id)
        )
    if month is not None:
        left["org_month"] = month - await spent_and_reserved(session, organisation.id, start_of_month())
    reservation = reserve(left)
    if reservation.below(DEFAULT_FLOOR_USD):
        log.info("app_speech.budget_exhausted", left=reservation.describe())
        raise ApiError(409, "Conflict", "the budget is spent", extra={"code": "budget_exhausted"})
    return reservation.usd


@dataclass(frozen=True, slots=True)
class _Note:
    model: str
    gateway: GatewayAdapter
    key_id: str
    key: str
    row: GatewayKeyRow


async def _open(session: AsyncSession, ctx: AppContext) -> _Note:
    """Every check, then the key: nothing is sent to anyone before them."""
    project = ctx.project
    organisation = await session.get(Organization, ctx.installation.org_id)
    assert organisation is not None, "an installation's organisation exists"
    model = await _model_of(session, organisation, project)

    refusal = await _class_refusal(session, organisation, project, model, app=ctx.app)
    if refusal is not None:
        raise _off(refusal)
    gateway = await project_gateway(session, project)
    if not isinstance(gateway, Transcriber):
        raise _off("the project's gateway transcribes nothing")
    policy = await effective_policy(session, project.id)
    budget = await _reserve(session, organisation, project, policy)
    team_id = None
    try:
        if (day := PolicyEngine(policy).daily_budget()) is not None:
            team_id = await gateway.ensure_team(project_team(project.id), day)
        key = await gateway.mint_key(
            {"project": project.slug, "app": ctx.app, TRANSCRIPTION_METADATA_KEY: "allow"},
            budget_usd=budget,
            ttl_s=KEY_TTL_S,
            models=[model],
            team_id=team_id,
        )
    except (UpstreamError, httpx.HTTPError) as exc:
        raise _unanswered(exc) from None
    row = GatewayKeyRow(
        key_id=key.key_id,
        run_id=f"note:{uuid4()}",
        project_id=project.id,
        budget_usd=budget,
        expires_at=key.expires_at,
    )
    session.add(row)
    return _Note(model, gateway, key.key_id, str(key.key), row)


def _unanswered(exc: Exception) -> ApiError:
    """The gateway's failure, by its class and status only: its words may quote the note."""
    status = getattr(exc, "status_code", None)
    log.warning("app_speech.gateway_failed", error=type(exc).__name__, status=status)
    if status == 429:
        return ApiError(429, "Too many requests", "the model is busy", retry_after=30)
    return ApiError(502, "Bad gateway", "the note could not be transcribed")


async def _close(session: AsyncSession, note: _Note) -> None:
    note.row.revoked = True
    try:
        await note.gateway.revoke(note.key_id)
    except (UpstreamError, httpx.HTTPError) as exc:  # it expires by itself
        log.warning("app_speech.revoke_failed", error=type(exc).__name__)


async def _book(session: AsyncSession, ctx: AppContext, note: _Note, said: Transcription) -> float:
    """One line on the customer's project, with the door `app`, and the alerts of its day."""
    org_id = ctx.installation.org_id
    cost = said.cost_usd
    if cost is None:
        price = await price_of(session, org_id, note.model)
        cost = (
            said.input_tokens * (price.input_per_1k or 0.0)
            + said.output_tokens * (price.output_per_1k or 0.0)
        ) / 1000
        if not cost:
            log.warning("app_speech.cost_unknown", model=note.model)
    spend, _ = await priced_spend(
        session,
        org_id,
        [note.model],
        Spend(tokens_in=said.input_tokens, tokens_out=said.output_tokens, cost_usd=cost),
        measured=True,
    )
    await record_cost(
        session,
        project_id=ctx.project_id,
        work_item_id=None,
        run_id=None,
        provider=note.model.split("/", maxsplit=1)[0] if "/" in note.model else "",
        model=note.model,
        backend=APP,
        stage_role=None,
        size=None,
        tokens_in=spend.tokens_in,
        tokens_out=spend.tokens_out,
        tokens_cached=0,
        cost_usd=spend.cost_usd,
        fx_rate=get_settings().fx_usd_eur,
    )
    await check_project_day(session, ctx.project)
    await record_activity(session, org_id, ctx.principal.user_id)
    return spend.cost_usd


async def transcribe(session: AsyncSession, ctx: AppContext, data: bytes) -> Transcription:
    """The words of the recording `data`, booked on the customer's project."""
    media_type = media_type_of(data)
    note = await _open(session, ctx)
    # The reservation is written before the call, which holds no connection and no lock of the budget.
    await release_connection(session)
    try:
        assert isinstance(note.gateway, Transcriber)
        said = await note.gateway.transcribe(data, media_type, note.model, None, note.key)
    except Exception as exc:
        await _close(session, note)
        await release_connection(session)  # the refusal rolls back: the key stays closed
        raise _unanswered(exc) from None
    cost = await _book(session, ctx, note, said)
    await _close(session, note)
    await audit.record(
        session,
        ctx.principal,
        "app.transcribe",
        org_id=ctx.installation.org_id,
        target_type="app_installation",
        target_id=ctx.installation.id,
        project=ctx.project.slug,
        model=note.model,
        bytes=len(data),
        cost_usd=cost,
    )
    return said


__all__ = ["admit", "media_type_of", "read_recording", "transcribe", "transcription_on"]
