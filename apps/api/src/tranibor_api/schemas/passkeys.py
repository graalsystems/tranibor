# SPDX-License-Identifier: Apache-2.0
"""A personal installation's passkeys (ADR 0242 §4): the contract's `Passkey*` schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .base import Dto


class PasskeyDto(Dto):
    """One of a person's passkeys: what tells it apart, never its public key."""

    id: str
    name: str
    created_at: datetime
    last_used_at: datetime | None = None


class PasskeyListDto(Dto):
    items: list[PasskeyDto]


class PasskeyOptionsDto(Dto):
    """`PasskeyRegistrationOptions` and `PasskeyAssertionOptions`: what the browser hands WebAuthn."""

    public_key: dict[str, Any]


class WebAuthnCredentialDto(BaseModel):
    """`PublicKeyCredential.toJSON()`: a registration's or an assertion's, verified by `passkeys.py`.

    The four members the contract requires are checked here; the rest (`clientExtensionResults`,
    `authenticatorAttachment`) is kept as the browser sent it."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    id: str = Field(min_length=1, max_length=1400)
    raw_id: str = Field(alias="rawId", min_length=1, max_length=1400)
    type: str = Field(max_length=32)
    response: dict[str, Any]

    def as_json(self) -> dict[str, Any]:
        """The credential as WebAuthn's JSON names it, for the verifier."""
        return self.model_dump(by_alias=True)


class PasskeyRegistrationDto(Dto):
    name: str = Field(min_length=1, max_length=80)
    credential: WebAuthnCredentialDto


class PasskeyAssertionDto(Dto):
    credential: WebAuthnCredentialDto
