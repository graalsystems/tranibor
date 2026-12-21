# SPDX-License-Identifier: Apache-2.0
"""The base of the DTOs, and pagination."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

#: The scale of data classes (ADR 0351 §1), in the order `tranibor_core.data_classes.DATA_CLASSES` keeps.
DataClassName = Literal["public", "internal", "secret"]


class Dto(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


def absent(value: Any) -> bool:
    """`Field(exclude_if=absent)`: an optional field left out of the answer while it is unset, so an answer
    that never carried it stays as it was (an addition to the contract, ADR 0168)."""
    return value is None


class PageMeta(Dto):
    next_cursor: str | None = None
    has_more: bool = False
