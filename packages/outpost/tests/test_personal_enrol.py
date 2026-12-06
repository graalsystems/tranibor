# SPDX-License-Identifier: Apache-2.0
"""`tranibor-outpost personal enrol`: a person enrols their machine with the device flow (S89-85, ADR 0248).

The platform is the fake one (`FakePlatform`, with its `FakeDoor`), reached without a socket or served on the
loopback for the command line. What is proved: the device request is a runner's and carries this machine's own
fingerprint; the daemon enrols at the door with its signed verb and approves that instance against its own
fingerprint; the session ends with the approval; and no session token is left anywhere in the state directory,
nor printed, nor logged.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from tranibor_contracts.outpost import FINGERPRINT_PATTERN
from tranibor_outpost import identity as identities
from tranibor_outpost import personal
from tranibor_outpost.cli import app
from tranibor_outpost.fakes import FakePlatform
from typer.testing import CliRunner

from ._wire import Background

ORG = "acme"
PLATFORM = "https://tranibor.example.com"
FINGERPRINT = re.compile(FINGERPRINT_PATTERN.strip("^$"))


async def _no_wait(_: float) -> None:
    return None


def _every_byte_under(root: Path) -> bytes:
    """Every file under `root`, its name and its content: where a token could have been written."""
    found = b""
    for path in sorted(root.rglob("*")):
        found += str(path).encode() + b"\n"
        if path.is_file():
            found += path.read_bytes() + b"\n"
    return found


async def _enrol(platform: FakePlatform, state: Path, said: list[str], **changes: Any) -> personal.Enrolled:
    transport = platform.transport()
    async with httpx.AsyncClient(transport=transport) as http:
        return await personal.enrol(
            changes.pop("url", PLATFORM),
            changes.pop("org", ORG),
            identity_dir=state / "identity",
            wiring=personal.Wiring(
                http=http,
                door_http=lambda _: httpx.AsyncClient(transport=transport),
                say=said.append,
                sleep=_no_wait,
            ),
            client_name="tranibor-outpost on ada-laptop",
            facts={"hostname": "ada-laptop", "platform": "linux/amd64"},
        )


async def test_no_session_token_in_the_state_dir_after_enrolment(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    """The whole flow, then a search of the state directory, of what was printed and of the log."""
    platform = FakePlatform(organisation=ORG)
    state = tmp_path / "state"
    said: list[str] = []
    enrolled = await _enrol(platform, state, said)

    own = identities.load(state / "identity")
    (grant,) = platform.grants
    assert grant == {
        "client_kind": "runner",
        "client_name": "tranibor-outpost on ada-laptop",
        "org": ORG,
        "fingerprint": own.fingerprint,
    }, "the device request is a runner's, with this machine's own fingerprint"
    (session,) = platform.sessions.values()
    assert session.ended and session.approved_instance == enrolled.instance_id
    instance = platform.door.instances[enrolled.instance_id]
    assert instance.status == "active" and instance.fingerprint == own.fingerprint
    assert enrolled.fingerprint == own.fingerprint and enrolled.door_keys == [platform.door.public_key]
    assert identities.load_enrolment(state / "identity") is not None

    # The person was shown what to open and what to compare, and never the session's credential.
    printed = "\n".join(said)
    assert "https://tranibor.example.com/device?user_code=BCDF-GHJK" in printed
    assert own.fingerprint in printed and "BCDF-GHJK" in printed

    token = session.token.encode()
    assert token.startswith(b"chs_")
    assert token not in _every_byte_under(tmp_path), "a session token was written to disk"
    assert token[4:] not in _every_byte_under(tmp_path)
    assert session.token not in printed and session.token not in daemon_log.getvalue()
    # Two requests carried it, the enrolment token and the approval, and nothing else did.
    assert [(path, bearer) for _, path, bearer in platform.received if bearer] == [
        ("/api/v1/me/runners/acme/enrolments", True),
        (f"/api/v1/me/runners/instances/{enrolled.instance_id}/approval", True),
    ]


async def test_a_log_line_carrying_the_session_token_is_masked(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    """What `remember_secret(bearer)` is for: a line logged while the bearer is held (an HTTP client's
    debug line, say) comes out masked, so the token never reaches the log."""
    platform = FakePlatform(organisation=ORG)
    handle = platform.handle
    carried: list[str] = []

    async def logging_the_bearer(request: httpx.Request) -> httpx.Response:
        header = request.headers.get("authorization")
        if header:
            carried.append(header)
            structlog.get_logger("httpx").debug("request", authorization=header, line=f"sent {header}")
        return await handle(request)

    platform.handle = logging_the_bearer  # type: ignore[method-assign]
    await _enrol(platform, tmp_path / "state", [])
    (session,) = platform.sessions.values()
    assert carried and all(session.token in header for header in carried), "the token was on the wire"
    written = daemon_log.getvalue()
    assert "authorization" in written, "the lines were logged"
    assert session.token not in written and session.token[4:] not in written


async def test_a_refused_sign_in_enrols_nothing(tmp_path: Path) -> None:
    platform = FakePlatform(organisation=ORG)
    platform.decide("deny")
    with pytest.raises(personal.EnrolmentError, match="refused on the device page"):
        await _enrol(platform, tmp_path / "state", [])
    assert not platform.door.instances and not platform.sessions


async def test_an_answer_that_echoes_another_fingerprint_is_not_approved(tmp_path: Path) -> None:
    """Something on the path rewrote the enrolment: the daemon approves nothing, whatever the door says."""
    platform = FakePlatform(organisation=ORG)
    door = platform.door
    original = door.handle

    async def rewritten(request: httpx.Request) -> httpx.Response:
        response = await original(request)
        if request.url.path.endswith("/enrol") and response.status_code == 201:
            document = response.json() | {"fingerprint": "SHA256:" + "A" * 43}
            return httpx.Response(201, json=document)
        return response

    door.handle = rewritten  # type: ignore[method-assign]
    with pytest.raises(personal.EnrolmentError, match="rewrote the enrolment"):
        await _enrol(platform, tmp_path / "state", [])
    (session,) = platform.sessions.values()
    assert session.approved_instance is None
    assert all(instance.status == "pending" for instance in door.instances.values())


async def test_a_sign_in_never_goes_to_a_plain_http_platform(tmp_path: Path) -> None:
    platform = FakePlatform(organisation=ORG)
    with pytest.raises(personal.EnrolmentError, match="plain http"):
        await _enrol(platform, tmp_path / "state", [], url="http://tranibor.example.com")
    assert not platform.received
    assert personal.platform_origin("http://127.0.0.1:8080/console") == "http://127.0.0.1:8080"


@pytest.fixture
def background() -> Iterator[Background]:
    served = Background()
    try:
        yield served
    finally:
        served.close()


def test_the_command_line_enrols_and_keeps_no_session(tmp_path: Path, background: Background) -> None:
    """`tranibor-outpost personal enrol --url --org`, against the fake platform served on the loopback."""
    platform = FakePlatform(organisation=ORG)
    platform.pending_polls, platform.interval = 0, 1
    origin = background.serve(platform.handle)
    platform.door.origin = origin
    state = tmp_path / "state"
    result = CliRunner().invoke(
        app, ["--state-dir", str(state), "personal", "enrol", "--url", origin, "--org", ORG]
    )
    assert result.exit_code == 0, result.output
    (session,) = platform.sessions.values()
    assert session.ended
    fingerprint = identities.load(state / "identity").fingerprint
    assert fingerprint in result.output and FINGERPRINT.search(result.output)
    assert f"control_plane: {origin}" in result.output and platform.door.public_key in result.output
    assert session.token not in result.output
    assert session.token.encode() not in _every_byte_under(tmp_path)
