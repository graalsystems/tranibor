"""The house assistant `ask` in a test's plugin supply (S63-51), for the tests that open a discussion through
`POST /me/conversations` and let the platform resolve the assistant."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

ASK = Path(__file__).resolve().parents[4] / "plugins" / "ask"  # the real bundled plugin (S63-50)


@pytest.fixture
def ask_offline(tmp_path: Path) -> Iterator[Path]:
    """The image's baked plugin directory, holding `ask`."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(ASK, root / "ask" / "0.1.0")
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


async def reconcile() -> list[tuple[str, str]]:
    """Installs Ask, started for `@members`, in every organisation, as the API's start-up does."""
    from tranibor_api.services import ask_install

    return await ask_install.reconcile_all()
