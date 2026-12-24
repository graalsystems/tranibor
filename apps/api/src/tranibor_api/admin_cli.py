# SPDX-License-Identifier: Apache-2.0
"""`tranibor-admin`: the gestures that come before the first token.

The first API token cannot come from the API: calling `POST /me/tokens` takes a session, and a
session comes from an IdP or from the front end. A new installation, from a terminal, needs a
server-side gesture: this one. It talks to the database directly, like the migrations, and is
used for nothing else.

    tranibor-admin tokens create --email admin@example.org --name bootstrap
    tranibor-admin orgs bootstrap   # replays the bootstrap (TRANIBOR_BOOTSTRAP_*) by hand
    tranibor-admin audit verify     # walks every audit chain, reports the first break (ADR 0182)
    tranibor-admin audit checkpoint --key-file - < audit-checkpoint.pem
    tranibor-admin audit prune --dry-run   # applies the retention rule once (ADR 0221)
    tranibor-admin data prune --dry-run    # what the data retention rules would delete (ADR 0358)
    tranibor-admin originals move   # the documents' originals into the object store (ADR 0365), dry run
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from sqlalchemy import select
from tranibor_core import utcnow

from .originals_cli import app as originals_app

app = typer.Typer(help=__doc__, no_args_is_help=True)
tokens_app = typer.Typer(help="API tokens", no_args_is_help=True)
orgs_app = typer.Typer(help="Organisations", no_args_is_help=True)
app.add_typer(tokens_app, name="tokens")
app.add_typer(orgs_app, name="orgs")
audit_app = typer.Typer(help="The audit log's hash chain (ADR 0182)", no_args_is_help=True)
app.add_typer(audit_app, name="audit")
app.add_typer(originals_app, name="originals")


class PersonalRefusalError(Exception):
    """A gesture a personal installation refuses (ADR 0242)."""


@tokens_app.command("create")
def tokens_create(
    email: Annotated[str, typer.Option(help="the owning user (created if absent)")],
    name: Annotated[str, typer.Option()] = "bootstrap",
    expires_in_days: Annotated[int, typer.Option()] = 30,
) -> None:
    """Mint an API token and print it ONCE.

    No role: those come from the bootstrap or from an admin.
    """

    async def _run() -> str:
        from .db.models import ApiToken, User
        from .db.session import session_scope
        from .personal_installation import (
            PERSONAL,
            persons_holding_a_membership,
            recorded_posture,
        )
        from .security import generate_api_token

        async with session_scope(orgs="*") as session:
            user = (
                await session.execute(select(User).where(User.email == email.lower()))
            ).scalar_one_or_none()
            # A personal installation holds one person (ADR 0242): a token for another address would be a
            # second person with a `*` token. A machine account's own user is no person.
            if not (user is not None and user.is_service) and await recorded_posture(session) == PERSONAL:
                persons = await persons_holding_a_membership(session)
                if persons and email.lower() not in persons:
                    raise PersonalRefusalError(
                        f"this installation is personal and holds one person ({persons[0]}): no token for "
                        f"{email.lower()} (ADR 0242)"
                    )
            if user is None:
                user = User(email=email.lower(), display_name=email.split("@", 1)[0])
                session.add(user)
                await session.flush()
            raw, digest = generate_api_token()
            session.add(
                ApiToken(
                    user_id=user.id,
                    name=name,
                    hash=digest,
                    scopes=["*"],
                    expires_at=utcnow() + timedelta(days=expires_in_days),
                )
            )
        return raw

    try:
        typer.echo(asyncio.run(_run()))
    except PersonalRefusalError as refused:
        typer.echo(str(refused), err=True)
        raise typer.Exit(1) from refused


@orgs_app.command("bootstrap")
def orgs_bootstrap() -> None:
    """Replay the bootstrap (`TRANIBOR_BOOTSTRAP_ORG`, `TRANIBOR_BOOTSTRAP_ADMINS`). Idempotent."""
    from .bootstrap import bootstrap_installation
    from .config import get_settings

    created = asyncio.run(bootstrap_installation(get_settings()))
    organisations = ", ".join(created["organisations"]) or "none"
    admins = ", ".join(created["administrateurs"]) or "none"
    typer.echo(f"organisations created: {organisations}; admins: {admins}")


#: `verify`'s and `checkpoint`'s exit codes: a chain is broken, or there is no chain to read.
BROKEN, NO_CHAIN = 1, 2

Orgs = Annotated[
    list[str] | None, typer.Option("--org", help="an organisation's slug; repeat it (default: all)")
]
Platform = Annotated[
    bool, typer.Option("--platform/--no-platform", help="the platform's chain too (sign-ins, tokens)")
]


def _postgres_or_exit() -> None:
    from .config import get_settings

    if get_settings().is_sqlite:
        typer.echo("SQLite keeps no audit chain: the chain is PostgreSQL's (ADR 0182)", err=True)
        raise typer.Exit(NO_CHAIN)


def _line(report: Any) -> str:
    """One chain, one line."""
    if report.first_break is not None:
        where = f" (entry id {report.first_break.entry_id})" if report.first_break.entry_id else ""
        return f"{report.label}: BROKEN at entry {report.first_break.seq}{where}: {report.first_break.reason}"
    if report.problems:
        return f"{report.label}: NOT VERIFIED: " + "; ".join(report.problems)
    said = [f"{report.label}: intact, {report.entries} entries"]
    if report.pruned is not None:
        said.append(
            f"entries 1 to {report.pruned.seq} were removed by retention on "
            f"{report.pruned.created_at:%Y-%m-%d} and are no longer evidence; the rest verifies from "
            "that checkpoint"
        )
    if report.genesis is not None:
        said.append(
            f"entries 1 to {report.genesis.seq} chained by the migration on "
            f"{report.genesis.created_at:%Y-%m-%d} (evidence from then on, not before)"
        )
    if (last := report.last_signed) is not None:
        age = (utcnow() - _utc(last.created_at)).days
        said.append(
            f"{len(report.matched)} signed checkpoint(s), the last at entry {last.seq}, signed on "
            f"{last.created_at:%Y-%m-%d} ({age} days ago)"
        )
    else:
        said.append("no signed checkpoint")
    return "; ".join(said)


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def verify_chains(
    orgs: list[str], platform: bool, trusted: list[str], anchor_files: list[Path]
) -> list[Any]:
    """Every chain asked for, walked under the platform's scope."""
    from .audit_chain import chains, read_anchors, verify
    from .db.session import session_scope

    anchors = [
        item
        for path in anchor_files
        for item in read_anchors(
            (sys.stdin.read() if str(path) == "-" else path.read_text(encoding="utf-8")).splitlines(),
            "stdin" if str(path) == "-" else str(path),
        )
    ]
    async with session_scope(orgs="*") as session:
        return [
            await verify(session, chain, label, trusted=trusted, anchors=anchors)
            for chain, label in await chains(session, orgs, platform)
        ]


async def checkpoint_chains(
    orgs: list[str], platform: bool, private_pem: str, trusted: list[str]
) -> list[Any]:
    """Each chain asked for, verified then signed at its last entry, one transaction per chain: the entry a
    checkpoint writes holds its chain's head until the commit, so it must not wait for the other walks."""
    from tranibor_core import utcnow

    from .audit_chain import chains, checkpoint
    from .db.session import session_scope

    async with session_scope(orgs="*") as session:
        wanted = await chains(session, orgs, platform)
    moment = utcnow()
    results = []
    for chain, label in wanted:
        async with session_scope(orgs="*") as session:
            results.append(await checkpoint(session, chain, label, private_pem, at=moment, trusted=trusted))
    return results


@audit_app.command("verify")
def audit_verify(
    org: Orgs = None,
    platform: Platform = True,
    trust: Annotated[
        list[str] | None,
        typer.Option(help="a public key whose signed checkpoints are trusted (base64url); repeat it"),
    ] = None,
    anchor: Annotated[
        list[Path] | None,
        typer.Option(
            help="a file of checkpoints kept outside the database, as `checkpoint` prints them; `-` for "
            "standard input"
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="one JSON object per chain")] = False,
) -> None:
    """Walk each audit chain and report its first break. Exit 1 if one is broken.

    The walk recomputes every hash from the columns, checks each entry links to the one before it, and
    compares the chain with its head, its stored checkpoints and the anchors given.
    """
    _postgres_or_exit()
    try:
        reports = asyncio.run(verify_chains(org or [], platform, trust or [], anchor or []))
    except (LookupError, ValueError, OSError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(NO_CHAIN) from None
    for report in reports:
        typer.echo(json.dumps(report.as_dict()) if as_json else _line(report))
    if not all(report.intact for report in reports):
        raise typer.Exit(BROKEN)


@audit_app.command("checkpoint")
def audit_checkpoint(
    key_file: Annotated[
        str,
        typer.Option(help="the Ed25519 private key (PEM, PKCS#8) that signs, `-` for standard input"),
    ],
    org: Orgs = None,
    platform: Platform = True,
    trust: Annotated[
        list[str] | None,
        typer.Option(help="former public keys whose checkpoints are trusted (a rotation); repeat it"),
    ] = None,
) -> None:
    """Verify each audit chain, sign its last entry and keep the checkpoint; print one JSON line per
    checkpoint, to be kept OUTSIDE the database (`verify --anchor`). A broken chain is not signed: exit 1.

    The key is read here and nowhere else: give it on standard input from where it is kept, so that the
    API's pods never hold it.
    """
    _postgres_or_exit()
    private_pem = sys.stdin.read() if key_file == "-" else Path(key_file).read_text(encoding="utf-8")
    try:
        results = asyncio.run(checkpoint_chains(org or [], platform, private_pem, trust or []))
    except (LookupError, ValueError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(NO_CHAIN) from None
    for report, signed in results:
        if signed is not None:
            typer.echo(json.dumps(signed.as_anchor(report.label)))
        elif not report.intact:
            typer.echo(_line(report), err=True)
    if not all(report.intact for report, _ in results):
        raise typer.Exit(BROKEN)


@audit_app.command("prune")
def audit_prune(
    org: Orgs = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="say what would go (one batch per chain)")
    ] = False,
) -> None:
    """Apply the retention rule (`TRANIBOR_AUDIT_RETENTION_*`, ADR 0221) once, as the loop does: remove each
    chain's verified prefix that is older than the rule and already shipped to the SIEM, behind a checkpoint.
    Nothing is removed when the rule is off (0, the default). Exit 1 when a chain's entries due to go do not
    verify: they stay.
    """
    from .audit_retention import Pruner

    _postgres_or_exit()
    from .config import get_settings

    try:
        pruner = Pruner.from_settings(get_settings())
        if pruner.days <= 0:
            typer.echo("audit retention is off (TRANIBOR_AUDIT_RETENTION_DAYS=0): nothing to prune", err=True)
            return
        result = asyncio.run(pruner.run_pass(dry_run=dry_run, orgs=org or []))
    except (LookupError, ValueError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(NO_CHAIN) from None
    for item in result.chains:
        said = f"would remove {item.would_prune}" if dry_run else f"removed {item.pruned}"
        extra = [" (held: another replica prunes it)"] if item.skipped else []
        extra += [" (older entries wait for the SIEM export)"] if item.held_back else []
        extra += [f" (NOT PRUNED: {item.broken})"] if item.broken else []
        typer.echo(f"{item.label}: {said} entries{''.join(extra)}")
    if result.failed:
        raise typer.Exit(BROKEN)


data_app = typer.Typer(help="Data retention (ADR 0358)", no_args_is_help=True)
app.add_typer(data_app, name="data")


@data_app.command("prune")
def data_prune(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="count what would go, delete nothing")] = False,
) -> None:
    """Apply the data retention rules (`TRANIBOR_DATA_RETENTION_*`, ADR 0358) once, as the loop does.
    Nothing is removed while every rule is 0 (the default). Exit 1 when a kind's pass failed.
    """
    from .config import get_settings
    from .services.data_retention import KINDS, DataPruner

    try:
        pruner = DataPruner.from_settings(get_settings())
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(NO_CHAIN) from None
    result = asyncio.run(pruner.run_pass(dry_run=dry_run))
    verb = "would delete" if dry_run else "deleted"
    for kind in KINDS:
        days = pruner.rules[kind.key]
        if days <= 0:
            typer.echo(f"{kind.key}: kept for ever")
        else:
            typer.echo(f"{kind.key}: {verb} {result.rows.get(kind.key, 0)} rows older than {days} days")
    if result.backfilled:
        wrote = "would first write" if dry_run else "wrote"
        typer.echo(f"{wrote} {result.backfilled} missing run summaries to the audit log")
    if dry_run and pruner.compact:
        typer.echo("compaction is on: what it removes is not counted by a dry run")
    if result.failed:
        typer.echo(f"failed: {', '.join(result.failed)}", err=True)
        raise typer.Exit(BROKEN)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
