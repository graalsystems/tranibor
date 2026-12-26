# SPDX-License-Identifier: Apache-2.0
"""What Kubernetes accepts as the value of a label, for every executor that writes one from a name.

A value is 63 characters at most, of letters, digits, `-`, `_` and `.`, and starts and ends with a letter or
a digit. A work item's key has no such bound, and one value out of it refuses the whole object (422): the
run never starts. The full key is kept by the platform; the label is a help to whoever reads the cluster."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

LABEL_VALUE_MAX: Final = 63


def label_value(value: Any) -> str:
    text = "".join(c if (c.isascii() and c.isalnum()) or c in "-_." else "-" for c in str(value))
    return text[:LABEL_VALUE_MAX].strip("-_.")


def label_values(labels: Mapping[str, Any] | None) -> dict[str, str]:
    return {key: label_value(value) for key, value in (labels or {}).items()}
