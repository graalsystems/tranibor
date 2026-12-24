# SPDX-License-Identifier: Apache-2.0
"""The audit log's hash chain (ADR 0182): walk it, report the first break, sign its checkpoints.

PostgreSQL links every entry as it is inserted (`choregos_audit_link`, migration `e2a4c6b8d0f3`): one
chain per organisation and one for the platform's entries, each entry carrying its place (`seq`), the
hash of the entry before it (`prev_hash`) and its own (`hash`). This module recomputes every hash from the
columns, **without the database's function**: the canonical form is specified in ADR 0182 and written
here a second time, so a verifier does not trust the code it checks.

What a walk sees, entry by entry and in the order of `seq`: an entry whose content no longer gives its
hash (altered), a place missing (deleted), a place taken twice (a fork), an entry that does not link to
the one before it (rewritten), an entry outside the chain (inserted with the trigger off), and, at the
end, a chain shorter than its head or than a checkpoint (deleted from the end). A rewrite of the whole
chain from some entry on, hashes recomputed, is seen only against a checkpoint kept where the rewriter
could not reach: one signed with a key the database does not hold, or one copied outside (`--anchor`).

A chain whose prefix retention removed (ADR 0221) is walked from the `prune` checkpoint written before the
delete: the first entry left must be the one after it and link to its hash, and the checkpoint must be
recorded by an `audit.retention.prune` entry inside the chain, so a checkpoint added or changed by hand
shows. What was removed is no longer evidence, and the report says how far it went.

The commands are `tranibor-admin audit verify` and `tranibor-admin audit checkpoint` (`admin_cli.py`).
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import AsyncIterator, Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .audit import record
from .config import PUBLIC_KEY, ed25519_public_key
from .db.models import AuditChainHead, AuditCheckpoint, AuditLog, Organization

#: The first element of an entry's canonical form; a new form gets a new tag, never a new meaning.
VERSION = "choregos.audit/1"
#: The first element of a checkpoint's signed statement.
CHECKPOINT_VERSION = "choregos.audit.checkpoint/1"
#: What the first entry of a chain links to.
GENESIS = "0" * 64
#: The chain key of the platform's entries (`org_id IS NULL`); an organisation's is its id.
PLATFORM = ""
#: The action of the entry that carries a signed checkpoint into its chain, so that the SIEM export takes a
#: copy of it out of the database (ADR 0363).
CHECKPOINT_ACTION = "audit.checkpoint"
#: The action of the entry that records a retention prune inside the chain (ADR 0221).
PRUNE_ACTION = "audit.retention.prune"
#: How many entries a walk reads per query.
PAGE = 5000


@dataclass(frozen=True)
class Link:
    """One entry as stored. `payload` is the stored `jsonb` as PostgreSQL renders it (`payload::text`),
    taken verbatim: parsing it back into Python and writing it again would not give the same text for
    every number."""

    id: str
    org_id: str | None
    seq: int | None
    ts: datetime
    actor_kind: str
    actor_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    payload: str
    prev_hash: str | None
    hash: str | None


def timestamp(moment: datetime) -> str:
    """UTC to the microsecond, `2026-11-17T23:00:00.000000Z`: what `to_char(ts AT TIME ZONE 'UTC',
    'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')` gives."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical(link: Link) -> str:
    """The entry's canonical form (ADR 0182): the JSON array PostgreSQL's `jsonb` renders for
    `[VERSION, org_id, seq, id, ts, actor_kind, actor_id, action, target_type, target_id, payload]`, that
    is ", " between the elements and strings escaped as `json.dumps(..., ensure_ascii=False)` escapes
    them."""
    head = [
        VERSION,
        link.org_id,
        link.seq,
        link.id,
        timestamp(link.ts),
        link.actor_kind,
        link.actor_id,
        link.action,
        link.target_type,
        link.target_id,
    ]
    return (
        "[" + ", ".join(json.dumps(value, ensure_ascii=False) for value in head) + ", " + link.payload + "]"
    )


def link_hash(prev_hash: str, link: Link) -> str:
    """`sha256(prev_hash || canonical(entry))`, lower-case hex."""
    return hashlib.sha256((prev_hash + canonical(link)).encode("utf-8")).hexdigest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True)
class Checkpoint:
    """A point of a chain someone vouched for: the genesis the migration wrote, a signed head, or a
    signed head copied outside the database (an anchor)."""

    chain: str
    seq: int
    hash: str
    kind: str
    created_at: datetime
    key_id: str | None = None
    signature: str | None = None
    #: Where it was read: `database`, or the anchor file it came from.
    source: str = "database"
    #: `prune` only: the entries that prune removed, and the retention rule it applied (ADR 0221).
    pruned: int | None = None
    retention_days: int | None = None

    def statement(self) -> bytes:
        """What is signed: the chain (an organisation's id, `""` for the platform), the place, the hash and
        the moment, as compact JSON with sorted keys."""
        return json.dumps(
            {
                "v": CHECKPOINT_VERSION,
                "chain": self.chain,
                "seq": self.seq,
                "hash": self.hash,
                "at": timestamp(self.created_at),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    def signature_holds(self) -> bool:
        """Whether `signature` is `key_id`'s over `statement()`."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        if not self.key_id or not self.signature or not PUBLIC_KEY.fullmatch(self.key_id):
            return False
        try:
            public = Ed25519PublicKey.from_public_bytes(_unb64(self.key_id))
            public.verify(_unb64(self.signature), self.statement())
        except (InvalidSignature, ValueError):
            return False
        return True

    def as_anchor(self, label: str) -> dict[str, Any]:
        """The line `tranibor-admin audit checkpoint` prints, to be kept outside the database."""
        return {
            "v": CHECKPOINT_VERSION,
            "org": label,
            "chain": self.chain,
            "seq": self.seq,
            "hash": self.hash,
            "at": timestamp(self.created_at),
            "key_id": self.key_id,
            "signature": self.signature,
        }


def sign(chain: str, seq: int, hash_: str, at: datetime, private_pem: str) -> Checkpoint:
    """A checkpoint of `chain` at `seq`, signed with an Ed25519 private key (PEM, PKCS#8), the key format
    of the outposts' door (`config.ed25519_public_key`). `ValueError` when the text is not such a key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key_id = ed25519_public_key(private_pem)
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    if not isinstance(key, Ed25519PrivateKey):  # `ed25519_public_key` already refused it
        raise ValueError("an Ed25519 key is expected")
    unsigned = Checkpoint(chain=chain, seq=seq, hash=hash_, kind="signed", created_at=at, key_id=key_id)
    signature = _b64(key.sign(unsigned.statement()))
    return Checkpoint(
        chain=chain, seq=seq, hash=hash_, kind="signed", created_at=at, key_id=key_id, signature=signature
    )


def read_anchors(lines: Iterable[str], source: str) -> list[Checkpoint]:
    """Checkpoints kept outside the database, one JSON object per line as `checkpoint` prints them.
    `ValueError` names the first line that is not one."""
    found: list[Checkpoint] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if item.get("v") != CHECKPOINT_VERSION:
                raise ValueError(f"not a {CHECKPOINT_VERSION} line")
            found.append(
                Checkpoint(
                    chain=str(item["chain"]),
                    seq=int(item["seq"]),
                    hash=str(item["hash"]),
                    kind="signed",
                    created_at=datetime.fromisoformat(str(item["at"]).replace("Z", "+00:00")),
                    key_id=item.get("key_id"),
                    signature=item.get("signature"),
                    source=source,
                )
            )
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{source}:{number}: not a checkpoint ({error})") from None
    return found


@dataclass(frozen=True)
class Break:
    """Where the chain stops being evidence: the first place that fails, and why."""

    seq: int | None
    entry_id: str | None
    reason: str


@dataclass
class Report:
    """What a walk of one chain found."""

    chain: str
    label: str
    entries: int = 0
    last_seq: int = 0
    last_hash: str = GENESIS
    #: The genesis checkpoint: entries up to its place were chained by the migration, not as written.
    genesis: Checkpoint | None = None
    #: The latest `prune` checkpoint: entries 1 to its place were removed by retention, and the walk starts
    #: after it (ADR 0221).
    pruned: Checkpoint | None = None
    #: The signed checkpoints (database and anchors) the chain matched, the latest last.
    matched: list[Checkpoint] = field(default_factory=list)
    #: The first break; `None` when the chain is intact.
    first_break: Break | None = None
    #: What is wrong besides the chain itself: a checkpoint whose signature fails, or whose key is not
    #: trusted. Each one fails the verdict.
    problems: list[str] = field(default_factory=list)

    @property
    def last_signed(self) -> Checkpoint | None:
        """The most recently signed checkpoint the chain matched, `None` when nobody ever signed it."""
        return max(self.matched, key=lambda c: c.created_at, default=None)

    @property
    def intact(self) -> bool:
        return self.first_break is None and not self.problems

    def as_dict(self) -> dict[str, Any]:
        return {
            "org": self.label,
            "chain": self.chain,
            "intact": self.intact,
            "entries": self.entries,
            "last_seq": self.last_seq,
            "last_hash": self.last_hash,
            "genesis_seq": self.genesis.seq if self.genesis else None,
            "genesis_at": timestamp(self.genesis.created_at) if self.genesis else None,
            "pruned_through_seq": self.pruned.seq if self.pruned else None,
            "pruned_at": timestamp(self.pruned.created_at) if self.pruned else None,
            "signed_checkpoints": len(self.matched),
            "last_signed_seq": self.last_signed.seq if self.last_signed else None,
            "last_signed_at": timestamp(self.last_signed.created_at) if self.last_signed else None,
            "first_break": (
                {
                    "seq": self.first_break.seq,
                    "entry_id": self.first_break.entry_id,
                    "reason": self.first_break.reason,
                }
                if self.first_break
                else None
            ),
            "problems": list(self.problems),
        }


class ChainWalker:
    """Walks one chain, entry by entry in the order of `seq`, and stops at the first break.

    `checkpoints` are this chain's; a signed one whose signature fails, or whose key is not in `trusted`
    when `trusted` names keys, is reported as a problem and anchors nothing.
    """

    def __init__(
        self,
        chain: str,
        label: str,
        checkpoints: Iterable[Checkpoint] = (),
        trusted: Collection[str] = (),
    ) -> None:
        self.report = Report(chain=chain, label=label)
        self._expected = 1
        self._prev = GENESIS
        #: What the `audit.retention.prune` entries seen in the chain say they pruned: (seq, hash).
        self._recorded: set[tuple[int, str]] = set()
        self._anchors: dict[int, list[Checkpoint]] = {}
        for checkpoint in sorted(checkpoints, key=lambda c: (c.seq, c.created_at)):
            if checkpoint.chain != chain:
                continue
            if checkpoint.kind == "genesis":
                self.report.genesis = checkpoint
            elif checkpoint.kind == "prune":
                # The latest one (the list is in the order of `seq`) is where the walk starts.
                self.report.pruned = checkpoint
                continue
            elif not checkpoint.signature_holds():
                self.report.problems.append(
                    f"the checkpoint at entry {checkpoint.seq} ({checkpoint.source}, "
                    f"{timestamp(checkpoint.created_at)}) carries a signature that does not verify"
                )
                continue
            elif trusted and checkpoint.key_id not in trusted:
                self.report.problems.append(
                    f"the checkpoint at entry {checkpoint.seq} ({checkpoint.source}) is signed by "
                    f"{checkpoint.key_id}, which is not a trusted key"
                )
                continue
            self._anchors.setdefault(checkpoint.seq, []).append(checkpoint)
        if self.report.pruned is not None:
            self._start_after(self.report.pruned)

    def _start_after(self, prune: Checkpoint) -> None:
        """Entries 1 to `prune.seq` are gone: the walk starts at the next place, linked to the hash the
        checkpoint kept. A checkpoint kept outside at that place must agree with it; earlier ones vouch for
        entries nobody can read any more and are set aside."""
        self._expected = prune.seq + 1
        self._prev = prune.hash
        self.report.last_seq = prune.seq
        self.report.last_hash = prune.hash
        for seq in [seq for seq in self._anchors if seq <= prune.seq]:
            for anchor in self._anchors.pop(seq):
                if seq == prune.seq and anchor.hash != prune.hash:
                    self._stop(
                        prune.seq,
                        None,
                        f"the prune checkpoint at entry {prune.seq} is not the entry the "
                        f"{anchor.kind} checkpoint of {timestamp(anchor.created_at)} ({anchor.source}) "
                        "vouched for: the chain was rewritten from there or before",
                    )

    def _stop(self, seq: int | None, entry_id: str | None, reason: str) -> bool:
        self.report.first_break = Break(seq=seq, entry_id=entry_id, reason=reason)
        return False

    def feed(self, link: Link) -> bool:
        """One more entry; `False` once the chain is broken (the rest is not read)."""
        if self.report.first_break is not None:
            return False
        if link.seq is None:
            return self._stop(
                None, link.id, "an entry is outside the chain: it was inserted with the link trigger off"
            )
        if link.seq < self._expected:
            return self._stop(link.seq, link.id, f"entry {link.seq} appears twice: the chain forks")
        if link.seq > self._expected:
            missing = (
                f"entry {self._expected} is missing"
                if link.seq == self._expected + 1
                else f"entries {self._expected} to {link.seq - 1} are missing"
            )
            return self._stop(self._expected, link.id, f"{missing}: deleted after they were written")
        if link.prev_hash != self._prev:
            return self._stop(
                link.seq,
                link.id,
                f"entry {link.seq} does not link to entry {link.seq - 1}: one of the two was rewritten",
            )
        computed = link_hash(self._prev, link)
        if link.hash != computed:
            return self._stop(
                link.seq,
                link.id,
                f"entry {link.seq} was altered after it was written: it no longer gives its hash",
            )
        for checkpoint in self._anchors.get(link.seq, []):
            if checkpoint.hash != computed:
                return self._stop(
                    link.seq,
                    link.id,
                    f"entry {link.seq} is not the one the {checkpoint.kind} checkpoint of "
                    f"{timestamp(checkpoint.created_at)} ({checkpoint.source}) vouched for: the chain was "
                    "rewritten from there or before",
                )
            if checkpoint.kind == "signed":
                self.report.matched.append(checkpoint)
        if link.action == PRUNE_ACTION:
            self._note_prune(link)
        self.report.entries += 1
        self.report.last_seq = link.seq
        self.report.last_hash = computed
        self._prev = computed
        self._expected += 1
        return True

    def _note_prune(self, link: Link) -> None:
        """A retention prune records what it removed in the chain itself; remember it."""
        try:
            said = json.loads(link.payload)
            self._recorded.add((int(said["through_seq"]), str(said["through_hash"])))
        except (ValueError, KeyError, TypeError):
            return

    def finish(self, head: tuple[int, str] | None) -> Report:
        """The end of the chain against its head and against the checkpoints past it."""
        if self.report.first_break is not None:
            return self.report
        pruned = self.report.pruned
        if pruned is not None and (pruned.seq, pruned.hash) not in self._recorded:
            self._stop(
                pruned.seq + 1,
                None,
                f"the prune checkpoint at entry {pruned.seq} is not recorded in the chain by an "
                f"`{PRUNE_ACTION}` entry: it was not written by a retention prune",
            )
            return self.report
        beyond = sorted(seq for seq in self._anchors if seq > self.report.last_seq)
        if beyond:
            self._stop(
                self.report.last_seq + 1,
                None,
                f"a checkpoint vouches for entry {beyond[-1]}, and the chain ends at entry "
                f"{self.report.last_seq}: entries were deleted from the end",
            )
        elif head is not None and head != (self.report.last_seq, self.report.last_hash):
            seq, hash_ = head
            self._stop(
                min(seq, self.report.last_seq) + 1,
                None,
                f"the chain's head is entry {seq} ({hash_[:12]}…), the chain ends at entry "
                f"{self.report.last_seq}: entries were deleted from the end, or the head was moved",
            )
        return self.report


async def chains(
    session: AsyncSession, orgs: Collection[str] = (), platform: bool = True
) -> list[tuple[str, str]]:
    """`(chain, label)` for the organisations named by slug (every one when none is named), then the
    platform's when `platform`. `LookupError` names a slug that is no organisation."""
    rows = (
        await session.execute(select(Organization.id, Organization.slug).order_by(Organization.slug))
    ).all()
    by_slug = {slug: org_id for org_id, slug in rows}
    unknown = sorted(set(orgs) - set(by_slug))
    if unknown:
        raise LookupError(f"no such organisation: {', '.join(unknown)}")
    named = [(by_slug[slug], slug) for slug in sorted(orgs)] if orgs else [(i, s) for i, s in rows]
    return named + ([(PLATFORM, "platform")] if platform else [])


#: An entry's columns as a walk reads them: the payload as PostgreSQL renders it.
_COLUMNS = (
    "id, org_id, seq, ts, actor_kind, actor_id, action, target_type, target_id, "
    "payload::text AS payload, prev_hash, hash"
)


def _where(chain: str) -> str:
    return "org_id IS NULL" if chain == PLATFORM else "org_id = :chain"


async def _links(session: AsyncSession, chain: str) -> AsyncIterator[Link]:
    """The chain's entries in the order of `(seq, id)`, a page at a time; entries outside the chain
    (`seq IS NULL`) first."""
    # Constants and `_where`'s two literals: nothing of the caller's goes into the text, `chain` is bound.
    select_links = f"SELECT {_COLUMNS} FROM audit_log WHERE {_where(chain)}"  # noqa: S608
    outside = await session.execute(
        text(f"{select_links} AND seq IS NULL ORDER BY ts, id LIMIT 1"), {"chain": chain}
    )
    for row in outside.mappings():
        yield Link(**row)
    after: tuple[int, str] = (0, "")
    while True:
        page = (
            await session.execute(
                text(
                    f"{select_links} AND seq IS NOT NULL AND (seq, id) > (:seq, :id) "
                    "ORDER BY seq, id LIMIT :page"
                ),
                {"chain": chain, "seq": after[0], "id": after[1], "page": PAGE},
            )
        ).mappings()
        rows = [Link(**row) for row in page]
        for link in rows:
            yield link
        if len(rows) < PAGE:
            return
        last = rows[-1]
        after = (int(last.seq or 0), last.id)


async def links_after(session: AsyncSession, chain: str, after: int, limit: int) -> list[Link]:
    """The chain's next `limit` entries after place `after`, in the order of `seq`: what an exporter reads
    (ADR 0207). Entries outside the chain (`seq IS NULL`) are not returned. The payload is
    `CAST(payload AS TEXT)`, which PostgreSQL renders as `payload::text` does, so `canonical` of the result
    is the text the hash covers. The session must see the chain: the platform's scope (`*`)."""
    owner = AuditLog.org_id.is_(None) if chain == PLATFORM else AuditLog.org_id == chain
    rows = (
        await session.execute(
            select(
                AuditLog.id,
                AuditLog.org_id,
                AuditLog.seq,
                AuditLog.ts,
                AuditLog.actor_kind,
                AuditLog.actor_id,
                AuditLog.action,
                AuditLog.target_type,
                AuditLog.target_id,
                cast(AuditLog.payload, Text).label("payload"),
                AuditLog.prev_hash,
                AuditLog.hash,
            )
            .where(owner, AuditLog.seq.is_not(None), AuditLog.seq > after)
            .order_by(AuditLog.seq, AuditLog.id)
            .limit(limit)
        )
    ).mappings()
    return [Link(**row) for row in rows]


@dataclass(frozen=True)
class EntryIntegrity:
    """What a LOCAL look at one entry says (the console's entry page): its place, its two hashes, whether its
    columns still give its hash and whether it links to the entry before it."""

    seq: int
    prev_hash: str
    hash: str
    content_matches: bool
    links_to_previous: bool


async def entry_integrity(session: AsyncSession, entry_id: str) -> EntryIntegrity | None:
    """The local check of ONE entry (ADR 0276), `None` when it is outside the chain (`hash IS NULL`: SQLite or
    an entry inserted with the trigger off). `content_matches` recomputes the hash from the columns, reading
    the payload as `CAST(payload AS TEXT)` as `links_after` does. `links_to_previous` compares `prev_hash`
    with the hash of the entry at `seq - 1` of the same chain; when that entry is gone it is `GENESIS` for
    the first place and the `prune` checkpoint (ADR 0221) otherwise; with neither, the link is broken.

    It is not the chain's verdict: a rewrite of the whole chain from this entry on, hashes recomputed, still
    passes here and is seen only by `audit verify` against a checkpoint kept elsewhere."""
    row = (
        (
            await session.execute(
                select(
                    AuditLog.id,
                    AuditLog.org_id,
                    AuditLog.seq,
                    AuditLog.ts,
                    AuditLog.actor_kind,
                    AuditLog.actor_id,
                    AuditLog.action,
                    AuditLog.target_type,
                    AuditLog.target_id,
                    cast(AuditLog.payload, Text).label("payload"),
                    AuditLog.prev_hash,
                    AuditLog.hash,
                ).where(AuditLog.id == entry_id)
            )
        )
        .mappings()
        .first()
    )
    if row is None or row["seq"] is None or row["hash"] is None or row["prev_hash"] is None:
        return None
    link = Link(**row)
    seq, prev_hash, own_hash = int(row["seq"]), str(row["prev_hash"]), str(row["hash"])
    owner = AuditLog.org_id.is_(None) if link.org_id is None else AuditLog.org_id == link.org_id
    before = (
        await session.execute(select(AuditLog.hash).where(owner, AuditLog.seq == seq - 1))
    ).scalar_one_or_none()
    if before is not None:
        links = before == prev_hash
    elif seq == 1:
        links = prev_hash == GENESIS
    else:
        # The place before is gone: only a retention prune (ADR 0221) explains it, and says what it hashed.
        pruned = (
            AuditCheckpoint.org_id.is_(None) if link.org_id is None else AuditCheckpoint.org_id == link.org_id
        )
        kept = (
            await session.execute(
                select(AuditCheckpoint.hash).where(
                    pruned, AuditCheckpoint.kind == "prune", AuditCheckpoint.seq == seq - 1
                )
            )
        ).scalar_one_or_none()
        links = kept == prev_hash
    return EntryIntegrity(
        seq=seq,
        prev_hash=prev_hash,
        hash=own_hash,
        content_matches=link_hash(prev_hash, link) == own_hash,
        links_to_previous=links,
    )


async def stored_checkpoints(session: AsyncSession, chain: str) -> list[Checkpoint]:
    owner = AuditCheckpoint.org_id.is_(None) if chain == PLATFORM else AuditCheckpoint.org_id == chain
    rows = (await session.execute(select(AuditCheckpoint).where(owner))).scalars()
    return [
        Checkpoint(
            chain=chain,
            seq=row.seq,
            hash=row.hash,
            kind=row.kind,
            created_at=row.created_at,
            key_id=row.key_id,
            signature=row.signature,
            pruned=row.pruned,
            retention_days=row.retention_days,
        )
        for row in rows
    ]


async def verify(
    session: AsyncSession,
    chain: str,
    label: str,
    *,
    trusted: Collection[str] = (),
    anchors: Iterable[Checkpoint] = (),
) -> Report:
    """Walk one chain (PostgreSQL), against its stored checkpoints, the `anchors` kept outside and its
    head. The session must see the chain: the platform's scope (`*`)."""
    checkpoints = [*await stored_checkpoints(session, chain), *(a for a in anchors if a.chain == chain)]
    walker = ChainWalker(chain, label, checkpoints, trusted)
    async for link in _links(session, chain):
        if not walker.feed(link):
            break
    head = await session.get(AuditChainHead, chain)
    return walker.finish((head.seq, head.hash) if head is not None else None)


async def checkpoint(
    session: AsyncSession,
    chain: str,
    label: str,
    private_pem: str,
    *,
    at: datetime,
    trusted: Collection[str] = (),
) -> tuple[Report, Checkpoint | None]:
    """Verify the chain, then sign its last entry and keep the checkpoint. Nothing is signed for a broken
    chain or an empty one. The signed checkpoint is also written into the chain as an `audit.checkpoint`
    entry, its payload the anchor line itself, for the SIEM export to carry away (ADR 0363).

    Only the signing key's own public half and `trusted` (the former keys of a rotation) are trusted: a stored
    checkpoint signed by any other key fails the verification, so that nothing is ever signed on top of a
    checkpoint someone else made."""
    key_id = ed25519_public_key(private_pem)
    report = await verify(session, chain, label, trusted={*trusted, key_id})
    if not report.intact or report.entries == 0:
        return report, None
    signed = sign(chain, report.last_seq, report.last_hash, at, private_pem)
    session.add(
        AuditCheckpoint(
            org_id=chain or None,
            seq=signed.seq,
            hash=signed.hash,
            kind="signed",
            created_at=signed.created_at,
            key_id=signed.key_id,
            signature=signed.signature,
        )
    )
    await record(
        session,
        None,
        CHECKPOINT_ACTION,
        org_id=chain or None,
        target_type="audit_chain",
        **signed.as_anchor(label),
    )
    await session.flush()
    return report, signed


async def signed_since(session: AsyncSession) -> datetime | None:
    """The moment the LEAST recently signed chain was last signed, `None` when there is no chain (SQLite, or
    nothing written yet). A chain nobody ever signed counts from its first entry, so that a chain that is
    broken, and therefore no longer signed, makes this moment old while the others stay fresh."""
    signed: dict[str, datetime] = {
        str(org or PLATFORM): at
        for org, at in (
            await session.execute(
                select(AuditCheckpoint.org_id, func.max(AuditCheckpoint.created_at))
                .where(AuditCheckpoint.kind == "signed")
                .group_by(AuditCheckpoint.org_id)
            )
        ).all()
    }
    moments: list[datetime] = []
    for chain in (await session.execute(select(AuditChainHead.chain))).scalars().all():
        since = signed.get(chain)
        if since is None:
            owner = AuditLog.org_id.is_(None) if chain == PLATFORM else AuditLog.org_id == chain
            since = (
                await session.execute(
                    select(AuditLog.ts)
                    .where(owner, AuditLog.seq.is_not(None))
                    .order_by(AuditLog.seq)
                    .limit(1)
                )
            ).scalar_one_or_none()
        if since is not None:
            moments.append(since if since.tzinfo is not None else since.replace(tzinfo=UTC))
    return min(moments, default=None)
