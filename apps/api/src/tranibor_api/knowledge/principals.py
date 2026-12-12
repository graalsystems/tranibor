# SPDX-License-Identifier: Apache-2.0
"""The principals a person holds in an external knowledge index (ADR 0291, contract C1 and C5).

An external index keeps a document's permissions as a list of opaque strings and compares them exactly.
What the platform sends for a person is derived here, in one place:

- `user:<email>`, lowercased (the index compares exactly, so the case is the platform's to fix);
- `group:<external_id>` for each group of the organisation the person belongs to that a directory pushed
  (`OrgGroup.external_id`): an internal group has none and is not a principal there;
- `atlassian:<subject>` when the person has a connected account on an Atlassian connector, for the page whose
  author's address Atlassian hides. The connector is recognised by the host of its `url` (`atlassian.com`): a
  connector at another host, or with no subject, adds nothing, because a principal that cannot be proven is
  one the person would be wrongly given;
- the base's `index_config.everyone_principal` (`org:all`), when the base names one.

No person means no principals, so the index answers only the documents that carry no restriction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ConnectedAccount, OrgConnector, User
from ..services.org_groups import external_group_ids

ATLASSIAN_DOMAIN = "atlassian.com"


def user_principal(email: str) -> str:
    return f"user:{email.strip().lower()}"


def _is_atlassian(connector: OrgConnector) -> bool:
    host = (urlsplit(str((connector.config or {}).get("url") or "")).hostname or "").lower()
    return host == ATLASSIAN_DOMAIN or host.endswith(f".{ATLASSIAN_DOMAIN}")


async def _atlassian_subjects(session: AsyncSession, user_id: str, org_id: str) -> list[str]:
    rows = (
        await session.execute(
            select(ConnectedAccount.subject, OrgConnector)
            .join(
                OrgConnector,
                (OrgConnector.org_id == ConnectedAccount.org_id)
                & (OrgConnector.name == ConnectedAccount.connector),
            )
            .where(
                ConnectedAccount.user_id == user_id,
                ConnectedAccount.org_id == org_id,
                ConnectedAccount.subject.is_not(None),
            )
        )
    ).tuples()
    return sorted({str(subject) for subject, connector in rows if subject and _is_atlassian(connector)})


def everyone_principal(config: dict[str, Any] | None) -> str | None:
    value = (config or {}).get("everyone_principal")
    return value.strip() if isinstance(value, str) and value.strip() else None


async def principals_of(
    session: AsyncSession, *, org_id: str, user: User | None, base: Any
) -> tuple[str, ...]:
    """The principals `user` holds for a search or a read of `base`; empty without a person (fail closed)."""
    if user is None or not user.email:
        return ()
    found = [user_principal(user.email)]
    found += [f"group:{external}" for external in await external_group_ids(session, user.id, org_id)]
    found += [f"atlassian:{subject}" for subject in await _atlassian_subjects(session, user.id, org_id)]
    everyone = everyone_principal(getattr(base, "index_config", None))
    if everyone is not None:
        found.append(everyone)
    return tuple(dict.fromkeys(found))


@dataclass
class Reader:
    """Whom a read is for, as an external index sees them: the person, or nobody (`user` is None).

    Holds the person's own principals once read, so that a search over several external bases asks the
    database once; the base's `everyone_principal` is added per base."""

    org_id: str = ""
    user: User | None = None
    _own: tuple[str, ...] | None = field(default=None, repr=False)

    @classmethod
    def nobody(cls, org_id: str = "") -> Reader:
        return cls(org_id=org_id)

    async def principals(self, session: AsyncSession, base: Any) -> tuple[str, ...]:
        if self.user is None:
            return ()
        if self._own is None:
            self._own = await principals_of(session, org_id=self.org_id, user=self.user, base=None)
        everyone = everyone_principal(getattr(base, "index_config", None))
        return self._own if everyone is None or everyone in self._own else (*self._own, everyone)


async def reader_of_user(session: AsyncSession, org_id: str, user_id: str | None) -> Reader:
    """The reader for a person's id (a conversation's user); nobody when it names no one."""
    user = await session.get(User, user_id) if user_id else None
    return Reader(org_id=org_id, user=user)
