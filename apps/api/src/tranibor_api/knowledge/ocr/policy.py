# SPDX-License-Identifier: Apache-2.0
"""Which OCR model may read a base's pages, and what it costs (ADR 0354 §3, §5, §6; S88-29).

`local/tesseract` may always: it runs in the API's image, sends nothing anywhere and costs nothing. Any
other model is a gateway model of the organisation's catalogue, enabled for the `ocr` usage, priced, that the
gateway says reads images, and that the base's data class admits. The data class bounds an OCR model whatever
the organisation's data-class mode (§6): the page goes to the model whole, so a `secret` base's scan reaches
only a model the rules admit for `secret`.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.data_classes import refusal as class_refusal

from ...config import Settings, get_settings
from ...db.models import KnowledgeBase, ModelCatalogueRow, Organization
from . import FAKE_MODEL, LOCAL_MODEL, FakeOcr, LocalTesseract, OcrError, OcrModel

#: What one page costs a vision model, in tokens, to estimate before reading: an image of about 1,500
#: pixels on its long edge and the prompt (measured: 1,900 to 2,100), and a dense page's transcription.
PAGE_INPUT_TOKENS, PAGE_OUTPUT_TOKENS = 2100, 900


async def _row(session: AsyncSession, org_id: str, model: str) -> ModelCatalogueRow | None:
    return (
        await session.execute(
            select(ModelCatalogueRow).where(
                ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
            )
        )
    ).scalar_one_or_none()


def is_local(model: str) -> bool:
    return model in (LOCAL_MODEL, FAKE_MODEL)


async def refusal(session: AsyncSession, base: KnowledgeBase, model: str) -> str | None:
    """Why `model` may not read this base's pages, or `None`."""
    if is_local(model):
        return None
    from ...services import data_classes, data_policy
    from ...services.model_catalogue import load_policy, model_facts

    row = await _row(session, base.org_id, model)
    if row is None:
        return (
            f"`{model}` is not an OCR model: the models that read pages are `{LOCAL_MODEL}` and the "
            "catalogue's models enabled for `ocr` (/admin/models)"
        )
    # A base is the organisation's, not one project's: only an enabled model reads it (ADR 0384).
    why = (await load_policy(session, base.org_id, project=None)).check(model, usage="ocr")
    if why:
        return why
    if (row.gateway_facts or {}).get("supports_vision") is not True:
        return f"the model `{model}` does not read images, as its gateway states it: it cannot read a page"
    organisation = await session.get(Organization, base.org_id)
    if organisation is None:
        return "the organisation is gone"
    rules = data_policy.load_policy(organisation)["rules"]
    klass, _ = data_classes.knowledge_base_class(base, data_classes.default_class(organisation.settings))
    facts = replace(model_facts(row), model_name=model)
    return class_refusal(facts, klass, f"the knowledge base `{base.slug}`", rules)


async def page_cost(session: AsyncSession, org_id: str, model: str) -> float:
    """What reading one page is expected to cost with `model`, in US dollars: nothing for the local model."""
    if is_local(model):
        return 0.0
    from ...services.model_catalogue import price_from
    from ..distill import cost_of

    price = price_from(await _row(session, org_id, model), None)
    return float(cost_of(price, PAGE_INPUT_TOKENS, PAGE_OUTPUT_TOKENS) or 0.0)


async def engine(
    session: AsyncSession, base: KnowledgeBase, model: str, settings: Settings | None = None
) -> OcrModel:
    """The model that reads, after `refusal` said it may; under the fakes, the fake."""
    settings = settings or get_settings()
    if settings.fakes:
        return FakeOcr()
    if model == LOCAL_MODEL:
        return LocalTesseract(settings.knowledge_ocr_timeout_per_page_s)
    if not settings.gateway_master_key:
        raise OcrError("no gateway key: a gateway model cannot read pages")
    from ...services.model_catalogue import price_from
    from .gateway import GatewayOcr

    row = await _row(session, base.org_id, model)
    facts: dict[str, Any] = (row.gateway_facts if row else None) or {}
    # The provider's model behind the gateway's name is the reading's version: a new one reads again.
    version = str(facts.get("provider_model") or "").strip() or "unstated"
    return GatewayOcr(
        settings.gateway_url, settings.gateway_master_key, model, version=version, price=price_from(row, None)
    )
