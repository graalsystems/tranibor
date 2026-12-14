"""The offline agent catalogue, with one entry replaced: what a new plugin release changes."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest


def replace_entry(monkeypatch: pytest.MonkeyPatch, new: Any) -> None:
    """The offline catalogue with `new` in place of the entry of the same slug."""
    from tranibor_api.services import agent_catalogue as service

    base = service.offline_catalogue()
    kept = (*(e for e in base.entries if e.slug != new.slug), new)
    view = dataclasses.replace(base, entries=kept)
    monkeypatch.setattr(service, "offline_catalogue", lambda: view)
