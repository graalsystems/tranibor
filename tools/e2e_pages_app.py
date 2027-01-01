# SPDX-License-Identifier: Apache-2.0
"""An installation of the app `field-desk` behind a hostile partner's page (`e2e-pages/app-page.spec.ts`,
S112-41): a customer of its own with its reminder to decide, a person with a grant and an app session, and the
page the test writes as the screen `reminders`'s own, read by the platform's reader as a plugin's is."""

from __future__ import annotations

import itertools
import sys
import tempfile
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1] / "apps" / "api" / "tests"
#: One customer per installation: each test of the suite has its own.
_numbers = itertools.count(1)


async def install(page: str) -> dict[str, Any]:
    """What the browser needs to open that screen: the app's address and its session's cookie."""
    sys.path.insert(0, str(TESTS))
    from kits.app_scenes import _manifest, _reminder, _scene  # type: ignore[import-not-found]
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope
    from tranibor_api.doors import APP_COOKIE, app_cookie_path
    from tranibor_api.services import plugin_files
    from tranibor_core.plugins import apps as app_files

    document = _manifest()
    for screen in document["screens"]:
        screen.pop("page", None)
    next(screen for screen in document["screens"] if screen["id"] == "reminders")["page"] = "page.html"
    with tempfile.TemporaryDirectory(prefix="tranibor-e2e-app-") as folder:
        root = Path(folder)
        (root / "page.html").write_text(page, encoding="utf-8")
        read = app_files.read_page(root, "page.html")
        content = (root / "page.html").read_bytes()
    number = next(_numbers)
    scene = await _scene(f"e2e-{number}", document=document)
    # The scene's cached files have no page: the same ones, with it.
    plugin_files._apps[(scene.org_id, scene.digest, "field-desk")] = plugin_files.AppFiles(
        document=document,
        texts=document.get("texts") or {},
        pages={"reminders": plugin_files.AppPage(content, read.inline_scripts, read.libraries)},
        icon=b"",
    )
    async with session_scope(orgs="*") as session:
        if number == 1:
            plugin = OrgPlugin(org_id=scene.org_id, name="field-desk", source="offline", version="1.0.0")
            plugin.digest = scene.digest
            session.add(plugin)
    item, _ = await _reminder(scene)
    return {
        "app": scene.app,
        "item": item,
        "cookie": {
            "name": APP_COOKIE,
            "value": scene.headers["Authorization"].removeprefix("Bearer cha_"),
            "path": app_cookie_path("northwind", scene.app),
        },
    }
