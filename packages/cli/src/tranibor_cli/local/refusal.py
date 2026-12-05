# SPDX-License-Identifier: Apache-2.0
"""`up` never hands compose a model subscription credential (ADR 0241,
`tranibor_core.subscription_credentials`).

A person's Claude or Gemini subscription stays on their own machine, in their runner. A platform service of
the bundle holds none, and `docker inspect` shows a container's environment to whoever may run it, so the
shapes the platform refuses everywhere else are refused here, before compose starts anything.
"""

from __future__ import annotations

from collections.abc import Mapping

from tranibor_core.subscription_credentials import (
    SUBSCRIPTION_VARIABLES,
    SubscriptionCredentialRefusedError,
    shapes_in,
)

from . import envfile
from .engine import LocalError


def refuse_subscription(texts: Mapping[str, str]) -> None:
    """`LocalError` naming the file and the shape, never the value, when a text holds a credential.

    Each text is an env file's: scanned whole (a quoted, commented-out or multi-line value is a copy too) and
    by variable name (`CLAUDE_CODE_OAUTH_TOKEN` holds one whatever it looks like).
    """
    for where, text in texts.items():
        values = envfile.names_in(text)
        labels = shapes_in(text) + [
            f"{n}" for n in sorted(SUBSCRIPTION_VARIABLES) if values.get(n, "").strip()
        ]
        if labels:
            raise LocalError(str(SubscriptionCredentialRefusedError(where, list(dict.fromkeys(labels)))))


def refuse_values(where: str, values: Mapping[str, str]) -> None:
    """The same, for variables `up` sets itself."""
    refuse_subscription({where: "\n".join(f"{k}={v}" for k, v in values.items())})
