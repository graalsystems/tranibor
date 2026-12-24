# SPDX-License-Identifier: Apache-2.0
"""`tranibor-admin originals`: move the documents' originals to the object store, and back (ADR 0365).

tranibor-admin originals move               # dry run: how many documents and bytes would go
tranibor-admin originals move --apply       # every replica must already run this version
tranibor-admin originals restore --apply    # the way back, before a downgrade
tranibor-admin originals sweep              # delete now the objects no document names
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Annotated, Any

import typer

from .config import get_settings

app = typer.Typer(help="The documents' originals and the object store (ADR 0365)", no_args_is_help=True)

Apply = Annotated[bool, typer.Option("--apply", help="do it; without this, only say what would happen")]
Orgs = Annotated[
    list[str] | None, typer.Option("--org", help="an organisation's slug; repeat it (default: all)")
]
Batch = Annotated[int, typer.Option(min=1, help="documents listed at a time")]
Limit = Annotated[int, typer.Option(min=0, help="stop after this many documents (0: all)")]


def _refuse(why: str) -> None:
    typer.echo(why, err=True)
    raise typer.Exit(2)


def _store_is_in_memory() -> bool:
    settings = get_settings()
    return settings.fakes or settings.object_store_url.startswith("memory://")


def _run(back: bool, apply: bool, orgs: list[str] | None, batch: int, limit: int) -> None:
    from .knowledge.originals_move import move, plan
    from .object_store import object_store

    if apply:
        if not back and not get_settings().knowledge_originals_in_object_store:
            _refuse(
                "TRANIBOR_KNOWLEDGE_ORIGINALS_IN_OBJECT_STORE is not set: turn it on for every replica first"
            )
        if _store_is_in_memory():
            _refuse("the object store is in memory: nothing kept there survives this command")

    async def _work() -> None:
        where = "PostgreSQL" if back else "the object store"
        waiting = await plan(back=back, orgs=orgs)
        typer.echo(f"{waiting.documents} documents ({waiting.bytes} bytes) to move to {where}")
        if not apply:
            typer.echo("dry run: nothing moved (--apply to move)")
            return
        await object_store().check()
        done = await move(back=back, orgs=orgs, batch=batch, limit=limit)
        typer.echo(f"moved {done.documents} documents ({done.bytes} bytes) to {where}")
        for line in done.failed:
            typer.echo(f"NOT MOVED {line}", err=True)
        if done.failed:
            raise typer.Exit(1)

    _with_the_engine(_work())


def _with_the_engine[T](work: Coroutine[Any, Any, T]) -> T:
    """`work` on a loop of its own, the database's connections closed before the loop is."""
    from .db.session import dispose_engine

    async def run() -> T:
        try:
            return await work
        finally:
            await dispose_engine()

    return asyncio.run(run())


@app.command("move")
def originals_move(apply: Apply = False, org: Orgs = None, batch: Batch = 50, limit: Limit = 0) -> None:
    """Move originals out of PostgreSQL into the object store, each read back before its column is cleared.

    Dry run unless `--apply`. It can be stopped and run again. A replica from before this version cannot read
    what has moved: upgrade them all first.
    """
    _run(False, apply, org, batch, limit)


@app.command("restore")
def originals_restore(apply: Apply = False, org: Orgs = None, batch: Batch = 50, limit: Limit = 0) -> None:
    """Move originals back into PostgreSQL, their digest checked. Dry run unless `--apply`."""
    _run(True, apply, org, batch, limit)


@app.command("sweep")
def originals_sweep() -> None:
    """Delete the objects that are due and that no document names (the API does it on its own)."""
    from .knowledge.originals_move import sweep

    typer.echo(f"{_with_the_engine(sweep())} objects deleted")
