# SPDX-License-Identifier: Apache-2.0
"""A person enrols this machine as their own runner, with the device flow (ADR 0248 §10, ADR 0262 §2).

On a hosted deployment nothing hands the daemon an enrolment token: the person does, from their own sign-in,
and the daemon never sees that sign-in. `tranibor-outpost personal enrol --url <platform> --org <org>`:

1. makes the instance's keys, or keeps those it has (`identity.load_or_create`);
2. starts a device authorization of kind `runner` with its organisation and the fingerprint of its signing
   key (`POST /api/v1/auth/device`), and prints the user code, the page to open and that fingerprint;
3. polls (`POST /api/v1/auth/device/token`) while the person opens `/device`, signs in again, compares the
   fingerprint the page shows with the one printed here and approves;
4. with the `runner` session it receives, asks for its one enrolment token (`createMyRunnerEnrolment`);
5. enrols at the door with its signed `enrol` verb, as any instance does (`uplink.Uplink.enrol`), and stops
   there if the door's answer echoes another fingerprint than its own;
6. approves the instance that token enrolled against its own fingerprint (`approveMyRunnerInstance`): the
   platform checks that it is the fingerprint the person approved, and ends the session with the approval.

The session's credential lives in this process's memory only: it is never written to the state directory or
anywhere else, never printed and never logged (it is remembered as a secret, so a log line that would carry
it is masked). It opens those two routes and no other, for ten minutes, once; an enrolment that fails half
way leaves a session that dies with its ten minutes and can issue nothing more than its one token.

What is kept on disk is what `enrol` keeps: the keys, and the door's answer (`instance.json`), which holds no
secret. The door's origin and its keys to pin, which the platform answered with the token, are printed for
the policy file `run` reads.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from tranibor_contracts.outpost import OutpostEnrolmentAnswer
from tranibor_core.redaction import remember_secret

from . import identity, uplink

#: The device authorization's kind for a personal runner's daemon (`DeviceAuthorizationRequest.client_kind`).
RUNNER_CLIENT = "runner"
GRANT = "urn:ietf:params:oauth:grant-type:device_code"
API_PREFIX = "/api/v1"
#: The most the daemon reads of one answer of the platform: a code, a token, an instance.
_ANSWER_LIMIT = 1 << 16
#: RFC 8628 §3.5: a `slow_down` adds five seconds when the answer names no interval.
_SLOW_DOWN_STEP_S = 5
_LOOPBACK_NAMES = {"localhost"}


class EnrolmentError(Exception):
    """The enrolment stopped; the message says where, and what the person can do about it."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Codes(_Answer):
    device_code: str = Field(repr=False)
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int


class _Session(_Answer):
    access_token: str = Field(repr=False)
    kind: str
    expires_in: int


class _Issued(_Answer):
    id: str
    token: str = Field(repr=False)
    control_plane: str | None
    door_keys: list[str] = Field(min_length=1)


class _Approved(_Answer):
    id: str
    status: str
    fingerprint: str


@dataclass(frozen=True)
class Pending:
    """What the person needs to approve: the codes the platform issued and this machine's own fingerprint. The
    device code, which polls for the session, is not part of it."""

    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    fingerprint: str


@dataclass(frozen=True)
class Wiring:
    """What the enrolment reaches out with: the platform's client, a maker of the door's client (for the
    origin the platform names; the enrolment closes it), where the person reads what to do, and the clock."""

    http: httpx.AsyncClient
    door_http: Callable[[str], httpx.AsyncClient]
    say: Callable[[str], None]
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    clock: Callable[[], float] = time.monotonic
    #: Called once, when the codes are issued and before the wait: a program that shows them itself (the
    #: desktop app, `personal enrol --json`) reads them here instead of from `say`.
    pending: Callable[[Pending], None] | None = None


@dataclass(frozen=True)
class Enrolled:
    """What the enrolment made: an active instance of the person's runner, and what `run` must pin."""

    instance_id: str
    organisation: str
    outpost: str
    fingerprint: str
    control_plane: str
    door_keys: list[str]
    new_keys: bool


def platform_origin(url: str) -> str:
    """The platform's origin as the person gave it: https, or http on the loopback only, since a session
    travels to it; no path, no credentials."""
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host or "@" in parts.netloc:
        raise EnrolmentError(f"`{url}` is not the address of a platform: give `https://<its host>`")
    if parts.scheme == "http" and not _loopback(host):
        raise EnrolmentError(f"`{url}` is plain http: a sign-in travels to it, so give its https address")
    return f"{parts.scheme}://{parts.netloc}"


def _loopback(host: str) -> bool:
    if host in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


async def _post(
    http: httpx.AsyncClient, url: str, body: dict[str, Any], *, bearer: str | None = None
) -> tuple[int, Any]:
    """One request to the platform, its answer read within a bound: (status, JSON document or None)."""
    headers = {"Accept": "application/json, application/problem+json"}
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    try:
        async with http.stream("POST", url, json=body, headers=headers) as response:
            read = bytearray()
            async for chunk in response.aiter_bytes():
                read += chunk
                if len(read) > _ANSWER_LIMIT:
                    raise EnrolmentError(f"{url} answered more than {_ANSWER_LIMIT} bytes: not read")
            status = response.status_code
    except httpx.HTTPError as error:
        raise EnrolmentError(f"{url} did not answer: {type(error).__name__}: {error}".rstrip(": ")) from error
    try:
        return status, json.loads(bytes(read)) if read else None
    except ValueError:
        return status, None


def _read[Model: _Answer](model: type[Model], document: Any, what: str) -> Model:
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise EnrolmentError(f"the platform's answer is not {what}") from error


def _refused(what: str, status: int, document: Any) -> EnrolmentError:
    detail = document.get("detail") if isinstance(document, dict) else None
    code = document.get("code") if isinstance(document, dict) else None
    named = f" ({code})" if isinstance(code, str) else ""
    said = f": {detail}" if isinstance(detail, str) and detail else ""
    return EnrolmentError(f"{what} was refused, HTTP {status}{named}{said}")


async def _start(http: httpx.AsyncClient, origin: str, org: str, fingerprint: str, name: str) -> _Codes:
    body = {"client_kind": RUNNER_CLIENT, "client_name": name[:80], "org": org, "fingerprint": fingerprint}
    status, document = await _post(http, f"{origin}{API_PREFIX}/auth/device", body)
    if status == 404:
        raise EnrolmentError(
            f"{origin} serves no personal runner's sign-in (HTTP 404): personal runners are off there, or "
            f"there is no organisation `{org}`"
        )
    if status != 200:
        raise _refused("the runner's sign-in", status, document)
    return _read(_Codes, document, "a device authorization")


async def _wait_for_the_person(
    http: httpx.AsyncClient,
    origin: str,
    codes: _Codes,
    sleep: Callable[[float], Awaitable[None]],
    clock: Callable[[], float],
) -> str:
    """Polls until the person decides: the session's credential, or `EnrolmentError`."""
    interval = max(1, codes.interval)
    deadline = clock() + codes.expires_in
    url = f"{origin}{API_PREFIX}/auth/device/token"
    while clock() < deadline:
        await sleep(interval)
        status, document = await _post(http, url, {"grant_type": GRANT, "device_code": codes.device_code})
        if status == 200:
            session = _read(_Session, document, "a session")
            if session.kind != RUNNER_CLIENT:
                raise EnrolmentError(f"the platform opened a `{session.kind}` session, not a runner's")
            return session.access_token
        error = document.get("error") if isinstance(document, dict) else None
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            named = document.get("interval") if isinstance(document, dict) else None
            interval = named if isinstance(named, int) and named > interval else interval + _SLOW_DOWN_STEP_S
            continue
        if error == "access_denied":
            raise EnrolmentError("the sign-in was refused on the device page: nothing was enrolled")
        if error == "expired_token":
            raise EnrolmentError("the code expired before it was approved: run the command again")
        raise _refused("the wait for the approval", status, document)
    raise EnrolmentError("the code expired before it was approved: run the command again")


async def enrol(
    platform: str,
    org: str,
    *,
    identity_dir: Path,
    wiring: Wiring,
    client_name: str,
    facts: dict[str, str],
) -> Enrolled:
    """Enrols this machine into the person's runner of `org` at `platform`, through the device flow. The
    session's credential never leaves this function's memory."""
    origin = platform_origin(platform)
    try:
        own, new = identity.load_or_create(identity_dir)
    except identity.IdentityError as error:
        raise EnrolmentError(str(error)) from error
    codes = await _start(wiring.http, origin, org, own.fingerprint, client_name)
    if wiring.pending is not None:
        wiring.pending(
            Pending(
                user_code=codes.user_code,
                verification_uri=codes.verification_uri,
                verification_uri_complete=codes.verification_uri_complete,
                expires_in=codes.expires_in,
                fingerprint=own.fingerprint,
            )
        )
    say = wiring.say
    say(f"To enrol this machine as your personal runner in {org}, open:")
    say("")
    say(f"    {codes.verification_uri_complete}")
    say("")
    say(f"and check that the page shows the code {codes.user_code} and this machine's fingerprint:")
    say("")
    say(f"    {own.fingerprint}")
    say("")
    say("Approve only if both are exactly these. Waiting for the approval...")
    bearer = await _wait_for_the_person(wiring.http, origin, codes, wiring.sleep, wiring.clock)
    remember_secret(bearer)  # masked in any log line from now on; never written anywhere
    try:
        return await _enrol_with(wiring, origin, org, own, new, bearer, facts, identity_dir)
    finally:
        del bearer


async def _enrol_with(
    wiring: Wiring,
    origin: str,
    org: str,
    own: identity.Identity,
    new: bool,
    bearer: str,
    facts: dict[str, str],
    identity_dir: Path,
) -> Enrolled:
    http = wiring.http
    status, document = await _post(
        http, f"{origin}{API_PREFIX}/me/runners/{quote(org, safe='')}/enrolments", {}, bearer=bearer
    )
    if status != 201:
        raise _refused("the enrolment token", status, document)
    issued = _read(_Issued, document, "an enrolment token")
    if not issued.control_plane:
        raise EnrolmentError(f"{origin} names no door for its outposts: its operator must declare one")
    door = uplink.Uplink(issued.control_plane, own, wiring.door_http(issued.control_plane))
    try:
        answer: OutpostEnrolmentAnswer = await door.enrol(issued.token, facts)
    except uplink.DoorRefusedError as refused:
        raise EnrolmentError(f"the door refused the enrolment: {refused}") from refused
    except uplink.DoorUnreachableError as error:
        raise EnrolmentError(f"the door at {issued.control_plane} did not answer: {error}") from error
    finally:
        await door.aclose()
    if answer.fingerprint != own.fingerprint:
        # The fingerprint the person approved is this machine's own; what the answer echoes is not signed.
        raise EnrolmentError(
            f"the door's answer echoed another fingerprint ({answer.fingerprint}): something between this "
            "machine and the door rewrote the enrolment, and nothing was approved"
        )
    try:
        identity.save_enrolment(
            identity_dir,
            identity.Enrolment(
                instance_id=answer.instance_id,
                organisation=answer.organisation,
                outpost=answer.outpost,
                control_plane=issued.control_plane,
                enrolled_at=datetime.now(UTC).isoformat(),
            ),
        )
    except identity.IdentityError as error:
        raise EnrolmentError(str(error)) from error
    status, document = await _post(
        http,
        f"{origin}{API_PREFIX}/me/runners/instances/{quote(answer.instance_id, safe='')}/approval",
        {"fingerprint": own.fingerprint},
        bearer=bearer,
    )
    if status != 200:
        raise _refused(f"the approval of instance {answer.instance_id}", status, document)
    approved = _read(_Approved, document, "an approved instance")
    if approved.status != "active" or approved.fingerprint != own.fingerprint:
        raise EnrolmentError(f"instance {answer.instance_id} is {approved.status}, not active")
    return Enrolled(
        instance_id=answer.instance_id,
        organisation=answer.organisation,
        outpost=answer.outpost,
        fingerprint=own.fingerprint,
        control_plane=issued.control_plane,
        door_keys=list(issued.door_keys),
        new_keys=new,
    )


__all__ = ["Enrolled", "EnrolmentError", "Pending", "Wiring", "enrol", "platform_origin"]
