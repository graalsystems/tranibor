# SPDX-License-Identifier: Apache-2.0
"""Scriptable fakes of what an outpost talks to (ADR 0005): the platform's door, the host of a person's runs,
and the platform's side of a personal runner's enrolment."""

from .door import FakeCall, FakeDoor, FakeInstance, FakeRun
from .platform import FakePlatform, FakeRunnerSession
from .runhost import FakeRunHost

__all__ = [
    "FakeCall",
    "FakeDoor",
    "FakeInstance",
    "FakePlatform",
    "FakeRun",
    "FakeRunHost",
    "FakeRunnerSession",
]
