# SPDX-License-Identifier: Apache-2.0
"""The secrets a plugin server asks of each member (ADR 0278, S63-123).

A server declares `member_secret_fields` (`{name, title, description?, required?}`), beside the organisation's
`secret_fields`. A member types each one in My account: it is sealed in the store of ADR 0058 under
`user/<user_id>/member/<connector>/<field>` and never read back by any route. When the platform calls the
server FOR A PERSON, it opens the values that person has set and sends them for that call only, in
`X-Tranibor-Member-Secret-<field>`; a call with no person, or a person who has set nothing, sends nothing.
The server decides what it does without one.

What stands behind a call (`person_of`): the person of an `Acting` in `user_exchange` or `user_consent`, the
person of a conversation that calls in `service` mode, the person that `person:<email>` or `mcp:<email>`
names as the initiator of a run or of the action's run. A schedule, a trigger, a tracker event, a machine
and a `subscriber:` start have no person here, whatever they run as. An action a person CONFIRMED (ADR 0334
§4: their decision carries `confirms`) is played as that person, not as its run's initiator; an approver's
decision does not change who the write is made for.

A field the server marks `required` is one it answers no call without (ADR 0334 §10): the organisation's own
secrets never answer instead, so the member's own token IS the person's identity there. Such a connector is
called in the person's mode `member_secret` (`ask_sources.reach_identity`), and a call for a person who has
not set every required field is refused before it leaves (`MemberSecretMissing`, `member_secret_missing`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.wire import header
from tranibor_core.redaction import remember_secret
from tranibor_core.secrets import SecretNotFound

from ..audit import record
from ..db.models import Organization, OrgConnector, OrgSecret, User
from ..errors import conflict, not_found, unprocessable
from ..rbac import Principal
from ..secret_store import SecretStoreUnavailable, get_secret_store
from .catalogue_rights import not_reserved
from .identity_exchange import IdentityUnavailable

#: The most a value may be; a token, a key, never a document.
MAX_VALUE: Final = 4096
#: What a header may carry: printable ASCII, no edge space, no line break (a header is not a place to
#: smuggle a second header).
_VALUE: Final = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")
HEADER_PREFIX: Final = "Member-Secret-"
#: The header the address of the person a call is made for travels in, to a server that declares
#: `member_email` (ADR 0339): `X-Tranibor-Member-Email`. Not a secret: it is the person's identity, which the
#: server compares with the one the source gives for the member's own secret.
MEMBER_EMAIL_HEADER: Final = "Member-Email"
#: A run or an action started by these kinds has a person behind it (ADR 0077 §2); a `subscriber:` start
#: acts for a person only under a delegation, and nothing here follows one.
_PERSON_KINDS: Final = ("person", "mcp")
#: The mark of a decision that CONFIRMS an action for the person who takes it (ADR 0334 §4): a write a run
#: proposed for its owner, confirmed by that owner, is played as them. `{"by": <email>, "decision":
#: "approve", "confirms": true, ...}` among the action's `decisions`; an approver's decision has no such mark.
CONFIRMS: Final = "confirms"
#: A person's session must be younger than this to type a secret (ADR 0278 §3).
FRESH_MINUTES: Final = 15
#: The person's mode of a connector whose server answers no call without the member's own secret (ADR 0334
#: §10): called in its own identity, FOR the person, with their secret on every call.
MEMBER_SECRET: Final = "member_secret"  # noqa: S105 - the name of a mode, not a secret
#: The tool error of a call for a person who has not set a secret the server requires.
MISSING: Final = "member_secret_missing"
#: Where a member types their own secrets in the console: My account, its section of connector secrets.
ACCOUNT_PAGE: Final = "/account#connector-secrets"


@dataclass(frozen=True, slots=True)
class MemberField:
    name: str
    title: str
    description: str | None = None
    #: The server answers no call without it (ADR 0334 §10).
    required: bool = False


class MemberSecretMissing(IdentityUnavailable):
    """A call for a person who has not set a secret the server requires on every call (ADR 0334 §10): refused
    before it leaves, answered `member_secret_missing` with the console's page where they type it. It is an
    `IdentityUnavailable`: whoever handles a person's mode that cannot be had handles it too."""

    def __init__(self, connector: str, fields: list[str], url: str) -> None:
        names = ", ".join(f"`{f}`" for f in fields)
        super().__init__(
            f"`{connector}` answers only with your own token, and you have not given it ({names}): give it "
            f"in My account, under the secrets of your connectors ({url}), then ask again. Nothing was sent."
        )
        self.connector = connector
        self.fields = fields
        self.url = url


def secret_name(user_id: str, connector: str, field: str) -> str:
    return f"user/{user_id}/member/{connector}/{field}"


def header_name(field: str) -> str:
    """`Member-Secret-<field>`, its underscores hyphens: a proxy may drop a header name with one."""
    return f"{HEADER_PREFIX}{field.replace('_', '-')}"


def declared(instance: Any) -> list[MemberField]:
    """The fields the connector's plugin server asks of each member; none for any other connector."""
    server = getattr(instance, "plugin_server", None)
    if not isinstance(server, dict):
        return []
    fields: list[MemberField] = []
    for raw in server.get("member_secret_fields") or ():
        if isinstance(raw, dict) and isinstance(raw.get("name"), str):
            description = raw.get("description")
            fields.append(
                MemberField(
                    raw["name"],
                    str(raw.get("title") or raw["name"]),
                    str(description) if description else None,
                    raw.get("required") is True,
                )
            )
    return fields


def sends_member_email(instance: Any) -> bool:
    """Whether the connector's plugin server asks for the address of the person a call is for (ADR 0339)."""
    server = getattr(instance, "plugin_server", None)
    return isinstance(server, dict) and server.get("member_email") is True


def required(instance: Any) -> list[str]:
    """The fields the connector's server answers no call without (`required: true`, ADR 0334 §10)."""
    return [field.name for field in declared(instance) if field.required]


def identifies_the_person(instance: Any) -> bool:
    """Whether the member's own token is the person's identity at this connector: its server requires a member
    secret on every call, so no organisation-level token answers instead (ADR 0334 §10)."""
    return bool(required(instance))


async def account_url(org_slug: str) -> str:
    """The console's page where a member types their own secrets, for `member_secret_missing`: on the
    organisation's own host when it has one (ADR 0175)."""
    from urllib.parse import urlencode

    from ..tenant_host import org_base_url

    base = await org_base_url(org_slug or None)
    path, _, anchor = ACCOUNT_PAGE.partition("#")
    return f"{base}{path}?{urlencode({'org': org_slug})}#{anchor}"


async def refuse_missing(instance: Any, sent: list[str], org_slug: str) -> None:
    """`MemberSecretMissing` when a field the server requires was not sent with this call."""
    missing = [name for name in required(instance) if name not in sent]
    if missing:
        url = await account_url(org_slug)
        raise MemberSecretMissing(str(getattr(instance, "name", "")), missing, url)


async def _values(session: AsyncSession, org_id: str, names: dict[str, str]) -> dict[str, str]:
    """field -> opened value, for the sealed names that exist. One name at a time: the store refuses a read
    that names a secret nobody has set, and a member who set one field has not set the other."""
    store = get_secret_store()
    out: dict[str, str] = {}
    for field, name in names.items():
        try:
            opened = (await store.get_many(session, org_id, [name])).get(name)
        except (SecretNotFound, SecretStoreUnavailable):
            continue
        if opened:
            out[field] = opened
    return out


async def headers_for(
    session: AsyncSession, instance: OrgConnector, user_id: str | None
) -> tuple[dict[str, str], list[str]]:
    """`(headers, fields)` a call to the connector's server carries for this person: each value the person
    has set for a declared field, in `X-Tranibor-Member-Secret-<field>` and no other name (no server ever read
    a former one: ADR 0226's window is for headers that existed before it), and the field names sent, which
    is all an audit keeps. Nothing for no person, no declared field or no value. Each value is registered with
    the redactor, so an error that quotes one is masked."""
    fields = declared(instance)
    if not user_id or not fields:
        return {}, []
    values = await _values(
        session, instance.org_id, {f.name: secret_name(user_id, instance.name, f.name) for f in fields}
    )
    headers: dict[str, str] = {}
    sent: list[str] = []
    for field in fields:
        value = values.get(field.name)
        if value is None:
            continue
        remember_secret(value)
        headers[header(header_name(field.name))] = value
        sent.append(field.name)
    if sent and sends_member_email(instance):
        # Who the call is made for (ADR 0339), with what they typed and only then: the server checks that
        # the secret is theirs at the source. Not a secret, so not given to the redactor; not a field, so
        # not in `sent`.
        email = await session.scalar(select(User.email).where(User.id == user_id))
        if email:
            headers[header(MEMBER_EMAIL_HEADER)] = str(email)
    return headers, sent


async def person_of_initiator(session: AsyncSession, initiated_by: str | None, org_id: str) -> str | None:
    """The member `person:<email>` or `mcp:<email>` names, when they belong to the organisation."""
    kind, _, email = (initiated_by or "").partition(":")
    if kind not in _PERSON_KINDS or not email:
        return None
    return await member_named(session, email, org_id)


async def member_named(session: AsyncSession, email: str, org_id: str) -> str | None:
    """The id of the organisation's member at this address, or None."""
    from ..db.models import Membership

    return await session.scalar(
        select(User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(User.email == email, Membership.org_id == org_id)
        .limit(1)
    )


def confirmer_of(action: Any) -> str | None:
    """The address of the person whose decision confirmed the action for themself (`CONFIRMS`), the latest
    one; None when nobody did (an approver's decision, the policy's)."""
    for decision in reversed(list(getattr(action, "decisions", None) or [])):
        if (
            isinstance(decision, dict)
            and decision.get(CONFIRMS) is True
            and decision.get("decision") == "approve"
            and decision.get("by")
        ):
            return str(decision["by"])
    return None


async def person_of_action(session: AsyncSession, action: Any, org_id: str) -> str | None:
    """The member an approved action is played for: the person who confirmed it (ADR 0334 §4) when one did,
    and then them or nobody (a confirmer who left the organisation never hands the write to the initiator);
    else the member who started the work item it belongs to, else its run's initiator."""
    from ..db.models import Run, WorkItem

    confirmer = confirmer_of(action)
    if confirmer is not None:
        return await member_named(session, confirmer, org_id)
    item = await session.get(WorkItem, action.work_item_id) if action.work_item_id else None
    initiator = item.initiated_by if item is not None else None
    if not initiator and action.run_id:
        run = await session.get(Run, action.run_id)
        initiator = run.initiated_by if run is not None else None
    return await person_of_initiator(session, initiator, org_id)


# ──────────────────────────────── the member's own gestures ────────────────────────────────


@dataclass(frozen=True, slots=True)
class FieldState:
    name: str
    title: str
    description: str | None
    set: bool
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class ConnectorSecrets:
    org: str
    connector: str
    plugin: str | None
    fields: list[FieldState]


async def _updated(session: AsyncSession, org_id: str, names: list[str]) -> dict[str, datetime]:
    if not names:
        return {}
    metas = await get_secret_store().meta(session, org_id, names)
    return {name: meta.rotated_at for name, meta in metas.items()}


async def mine(session: AsyncSession, principal: Principal) -> list[ConnectorSecrets]:
    """Each connector of the caller's organisations whose server asks for a member secret, and which fields
    the caller has set. Never a value."""
    from .organisations import organisation_by_slug

    out: list[ConnectorSecrets] = []
    for slug in sorted(principal.org_roles):
        organisation = await organisation_by_slug(session, slug)
        connectors = (
            (
                await session.execute(
                    select(OrgConnector)
                    .where(
                        OrgConnector.org_id == organisation.id,
                        OrgConnector.plugin_server.is_not(None),
                        not_reserved(),  # a person keeps no secret for one (ADR 0393)
                    )
                    .order_by(OrgConnector.name)
                )
            )
            .scalars()
            .all()
        )
        for connector in connectors:
            fields = declared(connector)
            if not fields:
                continue
            names = {f.name: secret_name(principal.user_id, connector.name, f.name) for f in fields}
            when = await _updated(session, organisation.id, list(names.values()))
            out.append(
                ConnectorSecrets(
                    org=slug,
                    connector=connector.name,
                    plugin=str((connector.plugin_server or {}).get("plugin") or "") or None,
                    fields=[
                        FieldState(
                            f.name,
                            f.title,
                            f.description,
                            names[f.name] in when,
                            when.get(names[f.name]),
                        )
                        for f in fields
                    ],
                )
            )
    return out


async def _own_field(
    session: AsyncSession, principal: Principal, org: str, connector: str, field: str
) -> tuple[Organization, OrgConnector, MemberField]:
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    organisation = await organisation_by_slug(session, org)
    return (organisation, *(await _declared_field(session, organisation, connector, field)))


async def _declared_field(
    session: AsyncSession, organisation: Organization, connector: str, field: str
) -> tuple[OrgConnector, MemberField]:
    instance = await session.scalar(
        select(OrgConnector).where(
            OrgConnector.org_id == organisation.id, OrgConnector.name == connector, not_reserved()
        )
    )
    if instance is None:
        raise not_found("Connector", connector)
    found = next((f for f in declared(instance) if f.name == field), None)
    if found is None:
        raise not_found("Member secret", f"{connector}/{field}")
    return instance, found


def refuse_a_bad_value(value: str) -> None:
    if len(value) > MAX_VALUE:
        raise unprocessable(f"a secret is at most {MAX_VALUE} characters")
    if not _VALUE.fullmatch(value):  # never `$`: it matches before a trailing newline
        raise unprocessable(
            "a secret is printable ASCII with no line break and no space at either end: "
            "it travels in a header"
        )


async def put(
    session: AsyncSession, principal: Principal, org: str, connector: str, field: str, value: str
) -> FieldState:
    """The caller types, or replaces, their own value. Sealed, audited by field name, never returned."""
    organisation, instance, spec = await _own_field(session, principal, org, connector, field)
    refuse_a_bad_value(value)
    store = get_secret_store()
    if not store.available():
        raise conflict("no secrets key is configured: a secret cannot be sealed")
    name = secret_name(principal.user_id, connector, field)
    meta = await store.put(session, organisation.id, name, value, principal.user_id)
    remember_secret(value)
    await record(
        session,
        principal,
        "member_secret.set",
        org_id=organisation.id,
        target_type="connector",
        target_id=instance.name,
        field=field,
        version=meta.version,
    )
    return FieldState(spec.name, spec.title, spec.description, True, meta.rotated_at)


async def delete(session: AsyncSession, principal: Principal, org: str, connector: str, field: str) -> None:
    """The caller deletes their own value; deleting a value that is not set is a 404."""
    organisation, instance, _ = await _own_field(session, principal, org, connector, field)
    await _delete(
        session, principal, organisation, instance, principal.user_id, field, "member_secret.delete"
    )


async def _delete(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    instance: OrgConnector,
    user_id: str,
    field: str,
    action: str,
) -> None:
    removed = await get_secret_store().delete(
        session, organisation.id, secret_name(user_id, instance.name, field)
    )
    if not removed:
        raise not_found("Member secret", f"{instance.name}/{field}")
    await record(
        session,
        principal,
        action,
        org_id=organisation.id,
        target_type="connector",
        target_id=instance.name,
        field=field,
        member=user_id,
    )


# ─────────────────────────── the administrator's view and removal ───────────────────────────


@dataclass(frozen=True, slots=True)
class Holder:
    user_id: str
    email: str
    display_name: str | None
    fields: list[tuple[str, datetime]]


async def holders(
    session: AsyncSession, organisation: Organization, connector: str
) -> tuple[list[MemberField], list[Holder]]:
    """The declared fields and the members who have set one, by e-mail. Which ones and when, never a value."""
    instance = await session.scalar(
        select(OrgConnector).where(
            OrgConnector.org_id == organisation.id, OrgConnector.name == connector, not_reserved()
        )
    )
    if instance is None:
        raise not_found("Connector", connector)
    fields = declared(instance)
    if not fields:
        return [], []
    # `_` and `%` are wildcards of LIKE: a connector name has neither, and a field name's `_` is matched as
    # itself below, by comparing the whole name again.
    rows = (
        await session.execute(
            select(OrgSecret.name, OrgSecret.rotated_at).where(
                OrgSecret.org_id == organisation.id,
                OrgSecret.name.like(f"user/%/member/{connector}/%"),
            )
        )
    ).all()
    wanted = {f.name for f in fields}
    by_user: dict[str, list[tuple[str, datetime]]] = {}
    for name, rotated_at in rows:
        parts = name.split("/")
        if len(parts) == 5 and parts[3] == connector and parts[4] in wanted:
            by_user.setdefault(parts[1], []).append((parts[4], rotated_at))
    if not by_user:
        return fields, []
    users = {
        user.id: user
        for user in (await session.execute(select(User).where(User.id.in_(list(by_user))))).scalars()
    }
    return fields, sorted(
        (
            Holder(
                user_id,
                users[user_id].email,
                users[user_id].display_name or None,
                sorted(set_fields),
            )
            for user_id, set_fields in by_user.items()
            if user_id in users
        ),
        key=lambda holder: holder.email,
    )


async def admin_delete(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    connector: str,
    user_id: str,
    field: str,
) -> None:
    instance, _ = await _declared_field(session, organisation, connector, field)
    await _delete(session, principal, organisation, instance, user_id, field, "member_secret.admin_delete")
