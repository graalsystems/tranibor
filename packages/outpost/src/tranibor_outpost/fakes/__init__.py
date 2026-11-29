# SPDX-License-Identifier: Apache-2.0
"""Scriptable fakes of what an outpost talks to (ADR 0005): the platform's door, and the host of a person's
runs."""

from .door import FakeCall, FakeDoor, FakeInstance, FakeRun
from .runhost import FakeRunHost

__all__ = ["FakeCall", "FakeDoor", "FakeInstance", "FakeRun", "FakeRunHost"]
