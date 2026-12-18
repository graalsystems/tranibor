# SPDX-License-Identifier: Apache-2.0
"""Which tables the core's migrations describe (Alembic's `include_object`)."""

from __future__ import annotations

from typing import Any

from ..base import Base


def is_core_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
    """Alembic's `include_object` filter: the core migrations describe only THEIR tables.

    An extension registers its models in the same `Base`, which is what puts them in `create_all()`,
    and creates its tables through its own migration branch (`tranibor.migrations`). Without this
    filter, an autogeneration run with an extension installed would put its tables in a core
    migration, and the models/migrations comparison of the core would see them as missing. A table
    belongs to the core if its class is defined in `tranibor_api`; an extension's tables do not.
    """
    if type_ != "table":
        return True
    return name in {
        mapper.class_.__tablename__
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("tranibor_api.")
    }
