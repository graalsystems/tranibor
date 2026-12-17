# SPDX-License-Identifier: Apache-2.0
"""The extension is registered as the API and the worker register it: through its entry point."""

from __future__ import annotations

import os

import pytest
from tranibor_adapters import load_extensions
from tranibor_testkit.delivery.boarded_before_removal import boarded_before_removal  # noqa: F401  (a fixture)
from tranibor_testkit.delivery.gitops import provider  # noqa: F401  (a fixture)
from tranibor_testkit.delivery.train_templates import (  # noqa: F401  (fixtures)
    train_policy,
    train_templates,
    trains_accepted,
)

# The egress allowlist (S39-22) only warns in the connector types' suites, as in the adapters' own: the
# tests that prove the guard ask for `enforce` themselves.
os.environ.setdefault("TRANIBOR_EGRESS_MODE", "warn")

load_extensions()


@pytest.fixture(autouse=True)
def gitops_effect_declared() -> None:
    """The shipped delivery workflows carry `gitops.sync` (ADR 0302). An extension declares its effects once
    per process, and a test of the actions that ran before in it leaves only the core's (`effects.reset`)."""
    from tranibor_software_delivery.gitops_sync import declare_gitops_effect

    declare_gitops_effect()
