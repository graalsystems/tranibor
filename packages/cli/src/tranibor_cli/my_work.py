# SPDX-License-Identifier: Apache-2.0
"""`tranibor items mine`, `claim`, `accept` and `release`: a person's own work (ADR 0247 §11).

`mine` lists what the person holds and what is offered to them, across their projects. `claim`, `accept` and
`release` are the person's own gestures on one work item, on the routes the console uses, as the person: a
pasted API token may claim (the claim is then only an offer) and release, but accepting is the holder's own
gesture and needs their session (`tranibor login`), with a recent authentication (`tranibor login --fresh`).
The API decides; the CLI relays its message and says how to get past a refusal (`decide.explain`).
What a work item's title says is data: control characters are removed before they reach the screen.
"""

from __future__ import annotations

from typing import Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

from .client import ApiError, Client
from .decide import clean, explain

#: The one line each gesture prints when the API has answered.
_DONE = {
    "claim": "taken in charge: you are the responsible person",
    "accept": "accepted: you are the responsible person",
    "release": "released: the project's tech lead is offered it",
}


def _api() -> Client:
    from . import main

    return main.client()


def _fail(message: str) -> None:
    from . import main

    main.fail(message)


def _console() -> Console:
    from . import main

    return main.console


def mine() -> None:
    """What I hold and what is offered to me, the latest change first."""
    rows = _api().get_pages("/me/work-items")
    if not rows:
        _console().print("nothing is held by you or offered to you")
        return
    table = Table("work item", "title", "state", "since")
    for item in rows:
        held = item.get("responsible") or {}
        table.add_row(
            clean(item["tracker_key"]),
            clean(item["title"])[:60],
            "offered to you: `tranibor items accept`" if held.get("state") == "offered" else "yours",
            clean(str(held.get("since") or "")[:10]),
        )
    _console().print(table)


def _gesture(gesture: str, item_id: str, body: dict[str, Any] | None = None) -> None:
    try:
        item = _api().post(f"/work-items/{item_id}/responsible/{gesture}", json=body, quiet=True)
    except ApiError as exc:
        _fail("\n  ".join(explain(exc)))
        return
    held = (item or {}).get("responsible") or {}
    line = _DONE[gesture]
    if gesture == "claim" and held.get("state") == "offered":
        line = "offered to you from a token: accepting is your own gesture (`tranibor items accept`)"
    _console().print(f"[green]✓[/green] {clean((item or {}).get('tracker_key', item_id))} {line}")


def claim(item_id: str) -> None:
    """Take charge of a work item nobody took yet."""
    _gesture("claim", item_id)


def accept(item_id: str) -> None:
    """Accept a work item offered to you (from your own session, recently signed in)."""
    _gesture("accept", item_id)


def release(
    item_id: str, reason: Annotated[str | None, typer.Option(help="why, kept in its history")] = None
) -> None:
    """Let go of a work item you hold or are offered."""
    _gesture("release", item_id, {"reason": reason} if reason else None)


def register(items_app: typer.Typer) -> None:
    items_app.command("mine")(mine)
    items_app.command("claim")(claim)
    items_app.command("accept")(accept)
    items_app.command("release")(release)
