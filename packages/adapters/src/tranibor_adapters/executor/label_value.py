# SPDX-License-Identifier: Apache-2.0
"""What Kubernetes accepts as the value of a label, for every executor that writes one from a name.

A value is 63 characters at most, of letters, digits, `-`, `_` and `.`, and starts and ends with a letter or
a digit. A work item's key has no such bound, and one value out of it refuses the whole object (422): the
run never starts. The full key is kept by the platform; the label is a help to whoever reads the cluster.

What identifies the run is never cut: a run's pods are selected by its whole id, whose end is the attempt. An
id too long to be a label is refused before anything is created (`refuse_a_long_run_id`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from ..errors import ConfigurationError

LABEL_VALUE_MAX: Final = 63


def refuse_a_long_run_id(run_id: str) -> None:
    """Trying again changes nothing: the id holds the name of the workflow's transition."""
    over = len(run_id) - LABEL_VALUE_MAX
    if over > 0:
        raise ConfigurationError(
            f"the run's id `{run_id}` is {len(run_id)} characters and a Kubernetes label holds "
            f"{LABEL_VALUE_MAX}: it is made of the work item's id, the transition's name and the attempt, "
            f"so give the workflow's transition a name at least {over} characters shorter"
        )


def label_value(value: Any) -> str:
    text = "".join(c if (c.isascii() and c.isalnum()) or c in "-_." else "-" for c in str(value))
    return text[:LABEL_VALUE_MAX].strip("-_.")


def label_values(labels: Mapping[str, Any] | None) -> dict[str, str]:
    """Written FIRST in an object's labels, so that the run's own (its id, its project) stand as they are."""
    return {key: label_value(value) for key, value in (labels or {}).items()}
