# SPDX-License-Identifier: Apache-2.0
"""Who a forge's issue is assigned to, as the platform may match it (ADR 0247 §8, ADR 0161 §1-2).

A tracker that is a code forge (GitHub, GitLab, a Forgejo tracker plugin) names its assignees by a login,
which is shown and never matched, and by a stable numeric user id of one instance, which a member's
verified linked account may name. These helpers read the ids, in the tracker's order, and the instance
they belong to, for the issue mappings (`fetch_item`) and the webhook parsers. No business logic: the API
decides who is offered the work item (`tranibor_api.services.tracker_assignee`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final
from urllib.parse import urlsplit

import structlog
from tranibor_core.domain import FORGE_PROVIDERS, ForgeInstance

from ..errors import AdapterError
from ..forge_accounts import GITHUB_COM, normalise_base_url

log = structlog.get_logger(__name__)

#: The keys an issue event's payload carries them under (the webhook parsers and `dispatch`).
IDS: Final = "assignee_ids"
FORGE: Final = "assignee_forge"
#: `True` when the forge says this event changed the assignees (GitHub's `assigned` and `unassigned`,
#: GitLab's `changes.assignees`): the only events whose assignees the platform follows after birth.
CHANGED: Final = "assignees_changed"
#: The most ids read from one item: an issue has a handful of assignees, never hundreds.
MAX_IDS: Final = 20
#: The keys a `/tranibor` comment's event carries its author under: the stable numeric id and the forge
#: instance it belongs to (ADR 0161, amendment of 2026-12-10). The login (`by`) is shown, never matched.
BY_ID: Final = "by_id"
BY_FORGE: Final = "by_forge"


def forge_instance(provider: str, base_url: str | None) -> ForgeInstance | None:
    """The forge instance, its address normalised as a linked account's is; `None` when it is not one."""
    if provider not in FORGE_PROVIDERS or not base_url:
        return None
    try:
        return ForgeInstance.model_validate({"provider": provider, "base_url": normalise_base_url(base_url)})
    except AdapterError:
        return None


def github_instance(api_url: str | None) -> ForgeInstance | None:
    """The GitHub instance whose REST API answers at `api_url`: github.com for `https://api.github.com`, a
    GitHub Enterprise Server for `https://ghes.example/api/v3`."""
    raw = (api_url or "").strip().rstrip("/")
    parts = urlsplit(raw)
    if (parts.hostname or "").lower() == "api.github.com":
        return forge_instance("github", GITHUB_COM)
    if raw.endswith("/api/v3"):
        raw = raw[: -len("/api/v3")]
    return forge_instance("github", raw)


def instance_of_page(provider: str, page_url: Any, path: Any) -> ForgeInstance | None:
    """The instance a forge's page of `path` sits on: `https://tools.example/gitlab` for
    `https://tools.example/gitlab/group/project` and `group/project`. `None` when the page is not under it."""
    if not isinstance(page_url, str) or not isinstance(path, str) or not path.strip("/"):
        return None
    page = page_url.rstrip("/")
    suffix = "/" + path.strip("/")
    if not page.casefold().endswith(suffix.casefold()):
        return None
    return forge_instance(provider, page[: -len(suffix)])


def ids_of(people: Any, key: str = "id") -> list[str]:
    """The people's stable ids, as strings, in the tracker's order, without repeats. A person without one
    (a login alone, a malformed entry, a boolean) is left out: a login is never an id (ADR 0161 §2)."""
    found: list[str] = []
    for person in people if isinstance(people, list) else []:
        value = person.get(key) if isinstance(person, Mapping) else person
        text = _id(value)
        if text is not None and text not in found:
            found.append(text)
    return found[:MAX_IDS]


def _id(value: Any) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip().isdigit():
        return value.strip()
    return None


def event_fields(forge: ForgeInstance | None, ids: Iterable[str], *, changed: bool) -> dict[str, Any]:
    """What an issue event's payload says of its assignees: their ids, their forge, and whether the event
    changed them."""
    return {
        IDS: list(ids),
        FORGE: forge.model_dump() if forge is not None else None,
        CHANGED: changed,
    }


def commenter_fields(forge: ForgeInstance | None, person: Any, key: str = "id") -> dict[str, Any]:
    """What a `/tranibor` comment's event says of its author: their stable id on the instance, and the
    instance. An author without an id, or a page that is not on a forge instance, names nobody."""
    value = person.get(key) if isinstance(person, Mapping) else None
    return {
        BY_ID: _id(value) or "",
        BY_FORGE: forge.model_dump() if forge is not None else None,
    }


def from_plugin(answer: Mapping[str, Any], server: str) -> tuple[list[str], ForgeInstance | None]:
    """A tracker plugin's item may name its assignees' ids and their forge (`assignee_ids`, `assignee_forge`:
    `{provider, base_url}`), keys the profile's answer may carry beside the core's. Anything else there,
    or ids without a forge the platform knows, offers nothing."""
    raw_forge = answer.get(FORGE)
    raw_ids = answer.get(IDS)
    if raw_forge is None and raw_ids is None:
        return [], None
    forge = None
    if isinstance(raw_forge, Mapping):
        forge = forge_instance(str(raw_forge.get("provider") or ""), _text(raw_forge.get("base_url")))
    ids = ids_of(raw_ids)
    if forge is None or (raw_ids and not ids):
        log.info("tracker.plugin.assignees_unread", server=server, forge=str(raw_forge)[:120])
    return (ids, forge) if forge is not None else ([], None)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None
