# SPDX-License-Identifier: Apache-2.0
"""A contract served to an older reader: what it does not use is not sent (#1431).

A job image is built FROM a pinned runner (ADR 0056), and its `StageInput` forbids a key it does not know
(`extra_forbidden`). Each release that added an optional field to `StageInput` broke every such image, even
while the field was null and its feature unused: the API sent `"scripts": null` and a runner one minor behind
exited before running anything. `without_unused_optionals` leaves out, at every depth, a field whose value is
None and whose default is None, and an empty list or mapping whose default is an empty one: an older reader
that never heard of it reads the same document, and the current one reads it back to the same model. A field
set to anything else is sent.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from pydantic.fields import FieldInfo


def without_unused_optionals(model: BaseModel) -> dict[str, Any]:
    """`model` as JSON (`mode="json"`, by alias), without the optional fields left at an empty default."""
    trimmed = _trim(model, model.model_dump(mode="json", by_alias=True))
    assert isinstance(trimmed, dict)
    return trimmed


def _unused(value: Any, field: FieldInfo) -> bool:
    """None where the default is None, or an empty list or mapping where the default makes an empty one."""
    if field.is_required():
        return False
    if value is None:
        return field.default is None
    if field.default_factory is not None and isinstance(value, list | dict | set | tuple) and not value:
        made = field.default_factory()  # type: ignore[call-arg]
        return isinstance(made, list | dict | set | tuple) and not made
    return False


def _trim(value: Any, dumped: Any) -> Any:
    if isinstance(value, BaseModel) and isinstance(dumped, dict):
        out: dict[str, Any] = {}
        by_key: dict[str, str] = {}
        for name, field in type(value).model_fields.items():
            key = field.serialization_alias or field.alias or name
            by_key[key] = name
            if key not in dumped:
                continue
            attribute = getattr(value, name)
            if _unused(attribute, field):
                continue
            out[key] = _trim(attribute, dumped[key])
        # A computed field, or an extra a model allows, is the model's own to send: kept as dumped.
        out.update({key: item for key, item in dumped.items() if key not in by_key})
        return out
    if isinstance(value, list | tuple) and isinstance(dumped, list) and len(value) == len(dumped):
        return [_trim(item, written) for item, written in zip(value, dumped, strict=True)]
    if isinstance(value, dict) and isinstance(dumped, dict) and len(value) == len(dumped):
        return {
            key: _trim(item, written)
            for item, (key, written) in zip(value.values(), dumped.items(), strict=True)
        }
    return dumped
