# SPDX-License-Identifier: Apache-2.0
"""A person's passkeys and the WebAuthn challenges issued for them (ADR 0242 §4, S89-14).

A personal installation reached through its relay signs its one person in with a passkey: WebAuthn, the
relay's hostname as RP ID. `passkeys` keeps what verifies an assertion and nothing that could make one: the
credential's id, its COSE public key, the signature counter it last showed and the RP ID it was registered for
(a person who changes relays registers again). `passkey_challenges` keeps the digest of each challenge issued,
its purpose, whom and which session it was issued to, and when it expires: a challenge is taken once, by
deleting its row.

Both under forced RLS (migration `20261127_1500_s89_14_passkeys.py`): a passkey is read and written by its
owner or in the platform's scope (the sign-in has no principal yet); a challenge in the platform's scope only.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class Passkey(Base, PkMixin, TimestampMixin):
    """One of a person's passkeys: what verifies its assertions, never what makes one."""

    __tablename__ = "passkeys"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: What the person called it at registration (`my phone`).
    name: Mapped[str] = mapped_column(String(80))
    #: The credential's id, base64url (WebAuthn caps it at 1023 bytes): what an assertion names.
    credential_id: Mapped[str] = mapped_column(String(1400), unique=True)
    #: The credential's public key, COSE-encoded, as the authenticator gave it at registration.
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    #: The signature counter of its last verified ceremony: a later assertion goes past it (0 = no counter).
    sign_count: Mapped[int] = mapped_column(BigInteger, default=0)
    #: The RP ID it was registered for: the relay's hostname at the time.
    rp_id: Mapped[str] = mapped_column(String(253))
    #: The transports the browser reported, handed back in `excludeCredentials`.
    transports: Mapped[list[str]] = mapped_column(Json, default=list)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PasskeyChallenge(Base, PkMixin, TimestampMixin):
    """A WebAuthn challenge issued and not yet taken: its digest, never the challenge itself."""

    __tablename__ = "passkey_challenges"

    #: SHA-256 of the challenge, hex: the ceremony's client data names the challenge, which finds this row.
    challenge_hash: Mapped[str] = mapped_column(String(64), unique=True)
    #: `register` (`startMyPasskeyRegistration`) or `assert` (`startPasskeySignIn`).
    purpose: Mapped[str] = mapped_column(String(16))
    #: For a registration: the person and the session it was issued to; an assertion's names nobody.
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
