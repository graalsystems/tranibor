# SPDX-License-Identifier: Apache-2.0
"""The Teams application an administrator publishes so that the organisation's bot may write to its members.

Teams lets a bot write to a person only once an application that carries it is installed for them, and to a
channel only once it is installed in the channel's team (ADR 0310): the bot declares both scopes. That
application is a zip: a manifest naming the bot, and two icons. Everything in it is known here: the
bot's id is the connector's `app_id`, and the links lead to the console. It holds no secret.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from importlib import resources
from typing import Any, Final

from ..notices import NoticePackage
from .teams_bot import check_config

#: Teams refuses a manifest whose links are not https: one served over http names the product's site.
SITE: Final = "https://graal.systems/en/docs/agentic"
#: The schema of the manifest. Teams refuses an application in the `team` scope whose manifest does not
#: declare `supportsChannelFeatures` (December 2026, "UnableToParseTeamsAppManifest"), a property of 1.25 on.
_VERSION: Final = "1.25"
#: What Teams compares when a package is uploaded again: raise it when the manifest or the icons change.
APP_VERSION: Final = "1.1.1"
#: One date for every file: the same connector gives the same bytes.
_DATE: Final = (2026, 1, 1, 0, 0, 0)


def manifest(app_id: str, console: str) -> dict[str, Any]:
    site = console.rstrip("/") if console.startswith("https://") else SITE
    return {
        "$schema": f"https://developer.microsoft.com/json-schemas/teams/v{_VERSION}/MicrosoftTeams.schema.json",
        "manifestVersion": _VERSION,
        "version": APP_VERSION,
        "id": app_id,
        "developer": {
            "name": "Tranibor",
            "websiteUrl": site,
            "privacyUrl": site,
            "termsOfUseUrl": site,
        },
        "name": {"short": "Tranibor", "full": "Tranibor notifications"},
        "description": {
            "short": "Tells you and your team when something waits in Tranibor.",
            "full": "The bot writes to you alone when something waits for you in Tranibor, and, added to a "
            "team, posts in the channels a project chose. The message holds a link to the console, never the "
            "content. It reads no message and answers none.",
        },
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": "#0B1020",
        "bots": [{"botId": app_id, "scopes": ["personal", "team"], "isNotificationOnly": True}],
        # The first tier: the bot posts in a channel without reading its members, files or messages.
        "supportsChannelFeatures": "tier1",
        "validDomains": [],
    }


def teams_package(config: Mapping[str, Any], console: str) -> NoticePackage:
    check_config(config)
    files = {"manifest.json": json.dumps(manifest(str(config["app_id"]).lower(), console), indent=2).encode()}
    icons = resources.files(__package__).joinpath("teams_app")
    for icon in ("color.png", "outline.png"):
        files[icon] = icons.joinpath(icon).read_bytes()
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, _DATE), data)
    return NoticePackage(content.getvalue())
