# SPDX-License-Identifier: Apache-2.0
"""The organisation's two settings for apps (ADR 0391-0396), keys of `Organization.settings`.

`app_pages` (`on`, the default, or `off`): whether the people of its apps may open an app's own page in its
frame. A stored value that is neither is `off`, since a choice this build cannot read never runs anything.
`apps_transcription_model`: the model that writes down what a person of an app says; none by default.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

APP_PAGES_SETTING = "apps.pages"
APPS_TRANSCRIPTION_MODEL_SETTING = "apps.transcription_model"
AppPages = Literal["on", "off"]


def app_pages_of(settings: Mapping[str, Any] | None) -> AppPages:
    """The organisation's choice; `on` when it made none, `off` when the stored value is not one."""
    return "on" if (settings or {}).get(APP_PAGES_SETTING) in (None, "on") else "off"


def apps_transcription_model_of(settings: Mapping[str, Any] | None) -> str | None:
    found = (settings or {}).get(APPS_TRANSCRIPTION_MODEL_SETTING)
    return found if isinstance(found, str) and found else None
