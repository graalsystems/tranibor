# SPDX-License-Identifier: Apache-2.0
"""A project's verification account (ADR 0312 §3): what its deployment check signs in with.

The step that checks the application on dev could not read a page behind its sign-in, reported it "not
observed" and fell back on the image tag. A project now declares the account as a connector of this kind: the
application's address (`base_url`), how to sign in (`auth`), the roles of the steps that may use it (`roles`),
and its secret, typed once through the connector's write-only routes and sealed (ADR 0058).

This module holds the declaration only. The request is the platform's: the built-in tool `verification_fetch`
(`tranibor_api.services.verification_fetch`) reads the sealed secret for a run whose role the connector names,
sends it under `base_url` only, audits the use and redacts the secret from the answer. The adapter built from
the connector holds the configuration, never a network client: nothing calls the application through it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from tranibor_adapters.errors import ConfigurationError

from ..names import DeliveryKind, DeliveryRole

VERIFICATION_KIND = DeliveryKind.VERIFICATION.value
VERIFICATION_TYPE = "http"
#: `bearer`: `Authorization: Bearer <secret>`; `basic`: `username` and the secret as its password;
#: `header`: the secret in the header the connector names.
VERIFICATION_AUTH: tuple[str, ...] = ("bearer", "basic", "header")
#: The steps that may sign in when the connector names none: the production check of the delivery workflows.
VERIFICATION_DEFAULT_ROLES: tuple[str, ...] = (DeliveryRole.VERIFY_PROD.value,)


def check_verification_config(config: dict[str, Any]) -> None:
    """Refuses, before it is saved, a configuration the platform could not use safely: an address that is not
    `https` or `http`, carries a user or a query; a sign-in mode it does not know, or one missing its name."""
    base = str(config.get("base_url") or "")
    parts = urlsplit(base)
    if parts.scheme not in {"https", "http"} or not parts.hostname:
        raise ConfigurationError(f"base_url `{base}`: an https:// (or http://) address of the application")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigurationError("base_url: no user, query or fragment; the secret is the connector's")
    auth = str(config.get("auth") or "bearer")
    if auth not in VERIFICATION_AUTH:
        raise ConfigurationError(f"auth `{auth}`: one of {', '.join(VERIFICATION_AUTH)}")
    if auth == "basic" and not str(config.get("username") or "").strip():
        raise ConfigurationError("auth `basic` needs the account's `username`")
    if auth == "header" and not str(config.get("header") or "").strip():
        raise ConfigurationError("auth `header` needs the `header` that carries the secret")
    roles = config.get("roles")
    if roles is not None and (
        not isinstance(roles, list) or not all(isinstance(r, str) and r for r in roles)
    ):
        raise ConfigurationError("roles: a list of step roles")


@dataclass(frozen=True)
class VerificationAccount:
    """The connector as the platform builds it: its configuration, checked; never a client of the app."""

    base_url: str
    auth: str = "bearer"
    roles: tuple[str, ...] = VERIFICATION_DEFAULT_ROLES

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> VerificationAccount:
        check_verification_config(config)
        return cls(
            base_url=str(config["base_url"]),
            auth=str(config.get("auth") or "bearer"),
            roles=tuple(config.get("roles") or VERIFICATION_DEFAULT_ROLES),
        )
