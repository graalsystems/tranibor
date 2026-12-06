# SPDX-License-Identifier: Apache-2.0
"""The title of the action a governed tool call proposes fits an action's title (300 characters).

An MCP server writes a tool's description for a model, and it can run to several paragraphs (Lacydon's
`create_job` is over a thousand characters). The title used to be that description verbatim, so the
`ActionCreate` refused it and the broker answered 500 on every governed write of such a tool. Each test
fails without the cut.
"""

from __future__ import annotations

from types import SimpleNamespace

from tranibor_api.schemas.actions import ActionCreate
from tranibor_api.services.broker import _action_title


def _tool(description: str | None, name: str = "create_job", connector: str = "compute") -> SimpleNamespace:
    return SimpleNamespace(
        connector=SimpleNamespace(name=connector),
        operation=SimpleNamespace(name=name, description=description),
    )


def test_a_short_description_is_kept_whole() -> None:
    assert _action_title(_tool("orders a PC", "commander_poste", "directory")) == "orders a PC (directory)"


def test_a_missing_description_falls_back_to_the_operation_name() -> None:
    assert _action_title(_tool(None)) == "create_job (compute)"


def test_a_long_description_is_cut_to_what_an_action_title_holds_and_keeps_the_connector() -> None:
    title = _action_title(
        _tool("Create a job in a project.\n\n" + "A very long paragraph for a model. " * 80)
    )
    assert len(title) <= 300
    assert title.endswith("… (compute)")
    assert "\n" not in title
    ActionCreate(kind="compute.create_job", title=title, effects=[{"effect": "compute.create_job"}])  # type: ignore[list-item]
