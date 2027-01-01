# SPDX-License-Identifier: Apache-2.0
"""Apps (ADR 0391-0396): one module per story, all listed here, and the list registered once in `main.py`.

A story adds its routes to the router of its own module and changes nothing else. No router here carries a
dependency: each route says who may call it (`/me/apps/…` an app session, `/orgs/…` the console,
`/public/…` nobody in particular).
"""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    conversations,
    device,
    exports,
    gestures,
    installations,
    mine,
    pages,
    people,
    personal,
    public,
    questions,
    rollouts,
    screens,
    signals,
    speech,
    usage,
)

#: Each module's own router, in the order they are registered. Not nested in one router: the guard that reads
#: what the core serves (`extensions.signatures`) refuses a nested one.
routers: tuple[APIRouter, ...] = (
    mine.router,
    screens.router,
    gestures.router,
    signals.router,
    pages.router,
    speech.router,
    device.router,
    conversations.router,
    public.router,
    installations.router,
    personal.router,
    people.router,
    rollouts.router,
    exports.router,
    usage.router,
    questions.router,
)

__all__ = ["routers"]
