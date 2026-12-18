# SPDX-License-Identifier: Apache-2.0
"""What a connector type declares when it can carry a notice (ADR 0294 §1).

A type with a `NoticeSpec` is a notice provider: the platform offers its connectors, resolves the person's
address, sends, and reads the answer, without knowing which tool it is. A provider of the core and one an
extension registers declare the same thing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from tranibor_core.domain import Message

if TYPE_CHECKING:
    from .base import Notifier

#: `NoticeSpec.person` for the address the person signs in with.
EMAIL: Final = "email"


def _object(properties: dict[str, Any], *required: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


#: The targets of the core's own types. A webhook's target is in its secret: nothing to say.
CHANNEL: Final = _object(
    {
        "channel": {
            "type": "string",
            "title": "Channel",
            "x-help": "#releases, or the channel's identifier",
            "pattern": r"^(#[^\s#@]{1,80}|[CG][A-Z0-9]{6,20})$",
            "maxLength": 81,
        }
    },
    "channel",
)
ADDRESSES: Final = _object(
    {
        "to": {
            "type": "array",
            "title": "Addresses",
            "items": {"type": "string", "pattern": r"^[^@\s,]+@[^@\s,]+$", "maxLength": 254},
            "minItems": 1,
            "maxItems": 20,
        }
    },
    "to",
)
NOTHING: Final = _object({})
_ACCOUNT: Final = "account:"


@dataclass(frozen=True, slots=True)
class NoticePackage:
    """A file an administrator installs at the vendor before the type can reach anybody; never a secret."""

    content: bytes
    media_type: str = "application/zip"


@dataclass(frozen=True, slots=True)
class NoticeSpec:
    """How a connector type reaches people. A destination is proven or the platform's own, never typed."""

    #: What a member reads in their list of channels: "Microsoft Teams", "E-mail".
    label: str
    #: How it addresses ONE person: `email`, or `account:<provider>`, the id of their VERIFIED linked account
    #: of that provider (ADR 0273). `None`: it reaches no one person.
    person: str | None = None
    #: `account:` only: the instance the linked account must belong to, from the connector's configuration
    #: (its team, its directory); `None` when the configuration names none, and nobody is reached.
    instance: Callable[[Mapping[str, Any]], str | None] | None = None
    #: The secret without which the type cannot send; `None` when it may send without one.
    needs: str | None = None
    #: The fields of the type that play no part in a notice: the notices' set-up form leaves them out.
    elsewhere: tuple[str, ...] = ()
    #: How it addresses a PLACE several people read (ADR 0294 §3): the JSON Schema of a destination's target,
    #: and the address the target says. `None`: it reaches no place.
    place: Mapping[str, Any] | None = None
    address: Callable[[Mapping[str, Any]], str] | None = None
    #: What sends, from the resolved configuration; `None`: the adapter the registry builds for the type.
    sender: Callable[[dict[str, Any]], Notifier] | None = None
    #: What the administrator must install at the vendor, when the platform can write it: the name of the
    #: file, and the file from the connector's configuration (no secret) and the console's address.
    package_name: str | None = None
    package: Callable[[Mapping[str, Any], str], NoticePackage] | None = None

    def __post_init__(self) -> None:
        if self.person is not None and self.person != EMAIL and not self.account_provider:
            raise ValueError(f"`person` is `email` or `account:<provider>`, not `{self.person}`")
        if (self.place is None) != (self.address is None):
            raise ValueError("a place needs both its schema and the address its target says")
        if (self.package is None) != (self.package_name is None):
            raise ValueError("a package needs both its name and what writes it")
        if self.account_provider and self.instance is None:
            raise ValueError("a person named by a linked account needs `instance`, the tenant it must be of")

    @property
    def account_provider(self) -> str | None:
        """`entra` for `account:entra`."""
        person = self.person or ""
        return person.removeprefix(_ACCOUNT) or None if person.startswith(_ACCOUNT) else None


async def send_notice(
    kind: str, type_name: str, configuration: dict[str, Any], address: str, message: Message
) -> None:
    """Send through a connector of this type. Raises `NotReachableError` when the tool says that this person
    cannot be reached, and another error when it failed and may be tried again."""
    from .registry import build, spec_of

    spec = spec_of(kind, type_name)
    if spec is None or spec.notifies is None:
        raise KeyError(f"`{kind}/{type_name}` carries no notice")
    notifier: Notifier = (
        spec.notifies.sender(configuration) if spec.notifies.sender else build(kind, type_name, configuration)
    )
    await notifier.send(address, message)


__all__ = ["ADDRESSES", "CHANNEL", "EMAIL", "NOTHING", "NoticePackage", "NoticeSpec", "send_notice"]
