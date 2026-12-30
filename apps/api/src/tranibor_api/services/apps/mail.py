# SPDX-License-Identifier: Apache-2.0
"""The two mails of an app (S112-23): the invitation and the sign-in code.

They leave through one of the organisation's own notice connectors, the first by name that tells a person at
their address and can send. The only words of an operator in them are the partner's organisation and the
app's name, stripped of what could start a header or reorder a line; nothing a person typed is repeated. The
subject is theirs alone: the reader is a customer, who may never have heard of the platform."""

from __future__ import annotations

import unicodedata
from collections.abc import Awaitable, Callable
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.notices import send_notice
from tranibor_core.domain import Message
from tranibor_core.egress import EgressPolicy, use_policy

from ...db.models import Organization
from ...logging import get_logger
from ...secret_store import resolved_configuration
from ..egress import load_policy
from ..personal_notices import can_send, carriers, provider_of

log = get_logger("tranibor.apps.mail")

#: The most characters of an operator's name that a mail repeats.
NAME_CHARS: Final = 120

#: What sends through a connector: `(kind, type, configuration, address, message)`.
Transport = Callable[[str, str, dict[str, Any], str, Message], Awaitable[None]]
#: Sends one message to one address; `False` when the connector refused or failed. Never raises.
Sender = Callable[[str, Message], Awaitable[bool]]
_TRANSPORTS: list[Transport] = []


def set_transport(transport: Transport | None) -> None:
    """For tests: in place of the adapters'."""
    _TRANSPORTS.clear()
    if transport is not None:
        _TRANSPORTS.append(transport)


async def sender(session: AsyncSession, organisation: Organization) -> Sender | None:
    """What mails for `organisation`, or `None` when none of its connectors can. Everything it needs is read
    here: it is called after the commit, and holds no database."""
    for connector in (await carriers(session, organisation)).values():
        provider = provider_of(connector)
        if provider is None or provider.account_provider is not None or not can_send(connector):
            continue
        try:
            configuration = await resolved_configuration(
                session,
                connector.org_id,
                connector.kind,
                connector.type,
                connector.config,
                connector.secret_refs,
            )
        except Exception as error:  # a connector that cannot be read has nothing to send through
            log.warning("apps.mail_unreadable", connector=connector.name, error=type(error).__name__)
            continue
        if provider.needs and not configuration.get(provider.needs):
            continue
        policy = await load_policy(session, organisation, None)
        return _through(connector.name, connector.kind, connector.type, configuration, policy)
    return None


def _through(name: str, kind: str, type_: str, configuration: dict[str, Any], policy: EgressPolicy) -> Sender:
    async def send(address: str, message: Message) -> bool:
        transport = _TRANSPORTS[0] if _TRANSPORTS else send_notice
        try:
            with use_policy(policy, "api", "app.mail"):
                await transport(kind, type_, configuration, address, message)
        except Exception as error:  # an error's text may hold the address: its type only
            log.warning("apps.mail_failed", connector=name, error=type(error).__name__)
            return False
        return True

    return send


def one_line(value: str) -> str:
    """`value` on one line, without control, format (bidirectional overrides) or separator characters."""
    kept = "".join(
        " " if char.isspace() else char
        for char in value
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Co"}
    )
    return " ".join(kept.split())[:NAME_CHARS]


_INVITATION: Final = {
    "en": (
        "{app}: your invitation",
        "{partner} invites you to {app}.\n\nThe link below opens it. It works once, for seven days, and is "
        "yours alone. If you did not expect this message, ignore it.",
    ),
    "fr": (
        "{app} : votre invitation",  # lang: fr-ok
        "{partner} vous invite à utiliser {app}.\n\n"  # lang: fr-ok
        "Le lien ci-dessous l'ouvre. Il sert une seule fois, pendant sept jours, "  # lang: fr-ok
        "et n'est que pour vous. Si vous n'attendiez pas ce message, ignorez-le.",  # lang: fr-ok
    ),
}
_CODE: Final = {
    "en": (
        "{app}: your sign-in code",
        "Your code: {code}\n\nIt opens {app}, run by {partner}, and works for ten minutes. Nobody will ask "
        "you for it. If you did not ask for it, ignore this message: nobody gets in without it.",
    ),
    "fr": (
        "{app} : votre code de connexion",  # lang: fr-ok
        "Votre code : {code}\n\n"  # lang: fr-ok
        "Il ouvre {app}, géré par {partner}, et sert dix minutes. Personne ne vous le "  # lang: fr-ok
        "demandera. Si vous ne l'avez pas demandé, ignorez ce message : "  # lang: fr-ok
        "personne n'entre sans lui.",  # lang: fr-ok
    ),
}


def invitation(*, language: str, partner: str, app: str, link: str) -> Message:
    title, body = _INVITATION.get(language, _INVITATION["en"])
    words = {"partner": one_line(partner), "app": one_line(app)}
    said = title.format(**words)
    return Message(title=said, subject=said, body=body.format(**words), url=link)


def sign_in_code(*, language: str, partner: str, app: str, code: str) -> Message:
    """No link: a code is typed where it was asked for."""
    title, body = _CODE.get(language, _CODE["en"])
    words = {"partner": one_line(partner), "app": one_line(app), "code": code}
    said = title.format(**words)
    return Message(title=said, subject=said, body=body.format(**words))
