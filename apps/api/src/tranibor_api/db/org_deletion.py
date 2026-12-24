# SPDX-License-Identifier: Apache-2.0
"""An organisation's row is deleted only once its audit log was taken out of the database (ADR 0363).

`audit_log.org_id` cascades: the row's deletion takes the organisation's whole chain with it. So the ORM
refuses `session.delete(organisation)` unless `services.audit_farewell.seal_organisation_audit` ran for that
organisation in the SAME transaction: it writes the export (or records that somebody chose to do without one)
and marks the session. A statement-level `delete(Organization)` does not pass through this guard;
`tests/architecture/test_nothing_deletes_a_person_or_an_organisation.py` keeps the core free of one."""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import object_session

from ..errors import conflict

#: `session.info`'s key: organisation id -> the transaction in which its audit was sealed.
SEALED = "audit_sealed_organisations"


def mark_sealed(session: AsyncSession, org_id: str) -> None:
    """Allows the deletion of the organisation `org_id` until the end of the current transaction."""
    session.info.setdefault(SEALED, {})[org_id] = session.sync_session.get_transaction()


def guard(model: type[Any]) -> None:
    """Refuses `session.delete` of a row of `model`, the organisations', without the seal. Called where the
    model is declared, so that no process can delete one without the guard."""
    event.listen(model, "before_delete", _sealed_first)


def _sealed_first(_mapper: Any, _connection: Any, organisation: Any) -> None:
    session = object_session(organisation)
    sealed = None if session is None else session.info.get(SEALED, {}).get(organisation.id)
    if session is None or sealed is None or sealed is not session.get_transaction():
        raise conflict(
            "an organisation's audit log is deleted with it: take it out first "
            "(`services.audit_farewell.seal_organisation_audit`, ADR 0363), in the same transaction"
        )
