"""What the tests of a discussion's images share (S63-93, S63-92): an image's bytes, its upload and whether
the catalogue says a model reads images."""

from __future__ import annotations

import io
from typing import Any

from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select

from .conversations import ME


def image(
    fmt: str, size: tuple[int, int] = (64, 48), colour: tuple[int, ...] = (200, 30, 30), **save: Any
) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format=fmt, **save)
    return out.getvalue()


async def upload(client: AsyncClient, conversation: str, name: str, data: bytes) -> Any:
    return await client.post(
        f"{ME}/{conversation}/files", files={"file": (name, data, "application/octet-stream")}
    )


async def vision(model: str, reads: bool) -> None:
    """The organisation's catalogue row for `model`, saying whether it reads images."""
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=org.id,
                model_name=model,
                gateway_facts={
                    "supports_vision": reads,
                    "input_cost_per_1k": 0.001,
                    "output_cost_per_1k": 0.002,
                },
            )
        )
