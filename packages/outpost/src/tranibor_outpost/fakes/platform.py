# SPDX-License-Identifier: Apache-2.0
"""A scriptable fake of the platform's side of a personal runner's enrolment (ADR 0005, ADR 0248 §10).

The real routes are the API's (`routers/device_sign_in.py`, `routers/me_runners.py`). This one stands in for
them where `tranibor-outpost personal enrol` is tested without a platform, in memory, one organisation, with a
`FakeDoor` for the door's own verb (a request under `/outposts/v1` is the door's). What it does, it reads from
`openapi.yaml` where the contract says it: each request body is validated against its schema.

- `POST /api/v1/auth/device` takes a `runner` request (its organisation, its fingerprint) and answers codes;
- `POST /api/v1/auth/device/token` answers `authorization_pending` for `pending_polls` polls, then what the
  person decided (`decide`: approve, by default, or deny): a `runner` session's bearer, kind `runner`;
- that bearer opens `createMyRunnerEnrolment` (one token, in the organisation it was granted for) and
  `approveMyRunnerInstance` (the instance its token enrolled, with the fingerprint the person approved, which
  the door must have recorded: 409 `fingerprint_mismatch` otherwise); the approval ends it; any other route
  answers it 403 `runner_session`, and an ended or unknown bearer 401.

A test reads `grants` (each device request's body), `sessions` and `received` (each request's method, path
and whether it carried a bearer).
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from tranibor_contracts import load_openapi
from tranibor_contracts.outpost import OUTPOST_DOOR_PREFIX

from .door import FakeDoor

API = "/api/v1"
_ENROLMENTS = re.compile(rf"^{API}/me/runners/(?P<org>[^/]+)/enrolments$")
_APPROVAL = re.compile(rf"^{API}/me/runners/instances/(?P<instance>[^/]+)/approval$")


@dataclass
class FakeRunnerSession:
    """A `runner` session the fake opened: its grant, and how far it was spent."""

    token: str
    org: str
    fingerprint: str
    enrolment_token: str | None = None
    approved_instance: str | None = None
    ended: bool = False


class FakePlatform:
    def __init__(self, door: FakeDoor | None = None, *, organisation: str = "acme") -> None:
        self.door = door or FakeDoor(organisation=organisation)
        self.organisation = organisation
        self.contract = load_openapi()
        #: Polls answered `authorization_pending` before the person's decision is told.
        self.pending_polls = 1
        #: The `interval` the codes name: a test that polls with a real clock asks for less.
        self.interval = 5
        self.decision = "approve"
        self.grants: list[dict[str, Any]] = []
        self.sessions: dict[str, FakeRunnerSession] = {}
        self.received: list[tuple[str, str, bool]] = []
        self._codes: dict[str, dict[str, Any]] = {}

    # ───────────────────────── what a test scripts ─────────────────────────

    def decide(self, decision: str) -> None:
        """What the person does on `/device`: `approve` or `deny`."""
        self.decision = decision

    def transport(self) -> httpx.MockTransport:
        """An `httpx` transport that reaches the platform and its door without a socket."""
        return httpx.MockTransport(self.handle)

    # ───────────────────────── the routes ─────────────────────────

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith(OUTPOST_DOOR_PREFIX + "/"):
            return await self.door.handle(request)
        bearer = request.headers.get("authorization", "")
        self.received.append((request.method, path, bearer.lower().startswith("bearer ")))
        if request.method != "POST":
            return self._problem(405, "Method not allowed")
        try:
            document = json.loads(request.content or b"{}")
        except ValueError:
            return self._problem(422, "Invalid request")
        if path == f"{API}/auth/device":
            return self._start(document)
        if path == f"{API}/auth/device/token":
            return self._poll(document)
        session = self._session(bearer)
        if session is None:
            return self._problem(401, "Not authenticated", "this session was ended: sign in again")
        enrolments, approval = _ENROLMENTS.match(path), _APPROVAL.match(path)
        if enrolments:
            return self._enrolment(session, enrolments["org"])
        if approval:
            return self._approval(session, approval["instance"], document)
        return self._problem(403, "Forbidden", "a runner session opens nothing else", code="runner_session")

    def _valid(self, name: str, document: Any) -> list[str]:
        schema = {"$ref": f"#/components/schemas/{name}", "components": self.contract["components"]}
        return [error.message for error in Draft202012Validator(schema).iter_errors(document)]

    def _start(self, document: Any) -> httpx.Response:
        faults = self._valid("DeviceAuthorizationRequest", document)
        if faults or document.get("client_kind") != "runner" or not document.get("fingerprint"):
            return self._problem(422, "Invalid request", "; ".join(faults) or "a runner names its key")
        if document.get("org") != self.organisation:
            return self._problem(404, "Not found", f"no organisation `{document.get('org')}`")
        self.grants.append(dict(document))
        device_code = secrets.token_urlsafe(32)
        self._codes[device_code] = {"grant": dict(document), "polls": 0, "consumed": False}
        user_code = "BCDF-GHJK"
        base = "https://tranibor.example.com/device"
        return httpx.Response(
            200,
            json={
                "device_code": device_code,
                "user_code": user_code,
                "verification_uri": base,
                "verification_uri_complete": f"{base}?user_code={user_code}",
                "expires_in": 600,
                "interval": self.interval,
            },
        )

    def _poll(self, document: Any) -> httpx.Response:
        if self._valid("DeviceTokenRequest", document):
            return self._problem(422, "Invalid request")
        held = self._codes.get(document["device_code"])
        if held is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        if held["consumed"]:
            return httpx.Response(400, json={"error": "expired_token"})
        held["polls"] += 1
        if held["polls"] <= self.pending_polls:
            return httpx.Response(400, json={"error": "authorization_pending"})
        if self.decision != "approve":
            return httpx.Response(400, json={"error": "access_denied"})
        held["consumed"] = True
        token = "chs_" + secrets.token_urlsafe(48)
        grant = held["grant"]
        self.sessions[token] = FakeRunnerSession(token, grant["org"], grant["fingerprint"])
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "Bearer",
                "session_id": secrets.token_hex(8),
                "kind": "runner",
                "expires_in": 600,
                "auth_time": None,
            },
        )

    def _session(self, bearer: str) -> FakeRunnerSession | None:
        token = bearer[7:].strip() if bearer.lower().startswith("bearer ") else ""
        session = self.sessions.get(token)
        return None if session is None or session.ended else session

    def _enrolment(self, session: FakeRunnerSession, org: str) -> httpx.Response:
        if org != session.org or session.enrolment_token is not None:
            return self._problem(403, "Forbidden", "one token, in its organisation", code="runner_session")
        session.enrolment_token = self.door.enrolment_token()
        return httpx.Response(
            201,
            json={
                "id": secrets.token_hex(8),
                "token": session.enrolment_token,
                "expires_at": "2026-11-27T15:15:00Z",
                "control_plane": self.door.origin,
                "door_keys": [self.door.public_key],
            },
        )

    def _approval(self, session: FakeRunnerSession, instance_id: str, document: Any) -> httpx.Response:
        if self._valid("OutpostInstanceApprove", document):
            return self._problem(422, "Invalid request")
        instance = self.door.instances.get(instance_id)
        if session.enrolment_token is None or instance is None:
            return self._problem(403, "Forbidden", "not this session's instance", code="runner_session")
        sent = document["fingerprint"]
        if sent != session.fingerprint or instance.fingerprint != session.fingerprint:
            return self._problem(409, "Conflict", "not the approved fingerprint", code="fingerprint_mismatch")
        self.door.approve(instance_id, sent)
        session.approved_instance = instance_id
        session.ended = True
        return httpx.Response(
            200, json={"id": instance_id, "status": "active", "fingerprint": instance.fingerprint}
        )

    @staticmethod
    def _problem(status: int, title: str, detail: str = "", **extra: Any) -> httpx.Response:
        body = {"type": "about:blank", "title": title, "status": status, "detail": detail, **extra}
        return httpx.Response(status, json=body, headers={"Content-Type": "application/problem+json"})


__all__ = ["FakePlatform", "FakeRunnerSession"]
