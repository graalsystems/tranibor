# SPDX-License-Identifier: Apache-2.0
"""An app a partner installs for a customer, and the people who use it (S112-11, ADR 0392).

An installation is one customer's copy of an app, and it owns one project: every row below is that
customer's, and the database keeps a session limited to one project from reading another's
(`db/project_wall.py`). What the app's work leaves behind is in `app_work.py`, imported from here."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin
from .app_work import AppExport, AppPhoneMessage, AppRollout, AppRolloutStep, MailCursor, WorkItemMessage

__all__ = [
    "AppDevice",
    "AppExport",
    "AppGrant",
    "AppInstallation",
    "AppInvitation",
    "AppPhoneMessage",
    "AppRequest",
    "AppRollout",
    "AppRolloutStep",
    "AppSignInCode",
    "AppUpload",
    "MailCursor",
    "WorkItemMessage",
]


def _org() -> Mapped[str]:
    return mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


def _installation() -> Mapped[str]:
    return mapped_column(ForeignKey("app_installations.id", ondelete="CASCADE"), index=True)


def _person() -> Mapped[str]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


def _who() -> Mapped[str | None]:
    """Who did something: the row stays when the account goes."""
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)


def _when() -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True), nullable=True)


class AppInstallation(Base, PkMixin, TimestampMixin):
    __tablename__ = "app_installations"
    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_app_installations_org_id"),
        UniqueConstraint("org_id", "request_key", name="uq_app_installations_request"),
        UniqueConstraint("project_id", name="uq_app_installations_project_id"),
        CheckConstraint("status IN ('incomplete', 'ready')", name="status"),
    )

    org_id: Mapped[str] = _org()
    #: One project holds one app.
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(63))
    plugin: Mapped[str] = mapped_column(String(64))
    app_name: Mapped[str] = mapped_column(String(64))
    plugin_version: Mapped[str] = mapped_column(String(128))
    plugin_digest: Mapped[str] = mapped_column(String(80))
    #: Agent slug → the version this customer runs.
    pins: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    customer: Mapped[str] = mapped_column(String(120))
    #: The partner's own number for this customer.
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    settings: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    look: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    language: Mapped[str] = mapped_column(String(8), default="en", server_default="en")
    time_zone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    #: Computed from what is missing, never set by hand.
    status: Mapped[str] = mapped_column(String(16), default="incomplete", server_default="incomplete")
    #: What it lacks before it is `ready` (`AppMissing`), as last computed: what a list shows.
    missing: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    suspended_at: Mapped[datetime | None] = _when()
    #: Null: no limit.
    phone_messages_monthly: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The events this customer's phones sent on `events_day`.
    events_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    events_today: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_by: Mapped[str | None] = _who()
    request_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    request_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)


class AppGrant(Base, PkMixin, TimestampMixin):
    """What lets a person use an installation. They hold no membership (ADR 0392)."""

    __tablename__ = "app_grants"
    __table_args__ = (
        Index(
            "uq_app_grants_live",
            "installation_id",
            "user_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    user_id: Mapped[str] = _person()
    role: Mapped[str] = mapped_column(String(64))
    granted_by: Mapped[str | None] = _who()
    ended_at: Mapped[datetime | None] = _when()


class AppInvitation(Base, PkMixin, TimestampMixin):
    __tablename__ = "app_invitations"
    __table_args__ = (UniqueConstraint("token_sha256", name="uq_app_invitations_token_sha256"),)

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    #: In lower case.
    email: Mapped[str] = mapped_column(String(254))
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    role: Mapped[str] = mapped_column(String(64))
    token_sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = _when()
    accepted_by: Mapped[str | None] = _who()
    revoked_at: Mapped[datetime | None] = _when()
    invited_by: Mapped[str | None] = _who()


class AppSignInCode(Base, PkMixin, TimestampMixin):
    __tablename__ = "app_sign_in_codes"

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    user_id: Mapped[str] = _person()
    code_sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    used_at: Mapped[datetime | None] = _when()


class AppUpload(Base, PkMixin, TimestampMixin):
    """A file a person of an app sent, before something takes it."""

    __tablename__ = "app_uploads"

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    user_id: Mapped[str] = _person()
    name: Mapped[str] = mapped_column(String(255))
    type: Mapped[str] = mapped_column(String(127))
    digest: Mapped[str] = mapped_column(String(80))
    bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(500))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[str | None] = mapped_column(String(120), nullable=True)


class AppRequest(Base, PkMixin, TimestampMixin):
    """What a request of an app was answered, so that the same one again is not done twice."""

    __tablename__ = "app_requests"
    __table_args__ = (
        UniqueConstraint("installation_id", "user_id", "key", name="uq_app_requests_installation_id"),
    )

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    user_id: Mapped[str] = _person()
    key: Mapped[str] = mapped_column(String(80))
    digest: Mapped[str] = mapped_column(String(80))
    answer: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)


class AppDevice(Base, PkMixin, TimestampMixin):
    """A phone of one person of an app, one per session."""

    __tablename__ = "app_devices"
    __table_args__ = (UniqueConstraint("session_id", name="uq_app_devices_session_id"),)

    org_id: Mapped[str] = _org()
    installation_id: Mapped[str] = _installation()
    user_id: Mapped[str] = _person()
    session_id: Mapped[str] = mapped_column(ForeignKey("user_sessions.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    messages: Mapped[bool] = mapped_column(Boolean, default=False)
    missed_calls: Mapped[bool] = mapped_column(Boolean, default=False)
    sends: Mapped[bool] = mapped_column(Boolean, default=False)
    app_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_seen_at: Mapped[datetime | None] = _when()
    #: The hour `events_this_hour` counts.
    events_hour: Mapped[datetime | None] = _when()
    events_this_hour: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
