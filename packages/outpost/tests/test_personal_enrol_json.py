# SPDX-License-Identifier: Apache-2.0
"""`tranibor-outpost personal enrol --json` (S89-88, ADR 0243 section 6): the desktop app reads it.

What is proved, against the fake platform served on the loopback: standard output is one JSON document per
line and nothing else, each a document of `outpost-personal-enrol.schema.json`; the `pending` line comes
before the approval and carries the codes and this machine's own fingerprint; the `enrolled` line carries
what the policy pins; a refused sign-in prints no `enrolled` line; no secret reaches standard output.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from tranibor_outpost import identity as identities
from tranibor_outpost.cli import app
from tranibor_outpost.fakes import FakePlatform
from typer.testing import CliRunner, Result

from ._wire import Background

ORG = "acme"
SCHEMA = Path(__file__).resolve().parents[2] / "contracts/schemas/outpost-personal-enrol.schema.json"


@pytest.fixture
def background() -> Iterator[Background]:
    served = Background()
    try:
        yield served
    finally:
        served.close()


def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA.read_text("utf-8")), format_checker=FormatChecker())


def _enrol_json(tmp_path: Path, background: Background, platform: FakePlatform) -> tuple[Result, Path]:
    platform.pending_polls, platform.interval = 0, 1
    origin = background.serve(platform.handle)
    platform.door.origin = origin
    state = tmp_path / "state"
    result = CliRunner().invoke(
        app, ["--state-dir", str(state), "personal", "enrol", "--url", origin, "--org", ORG, "--json"]
    )
    return result, state


def test_json_prints_the_codes_then_what_the_policy_pins_and_nothing_else(
    tmp_path: Path, background: Background
) -> None:
    platform = FakePlatform(organisation=ORG)
    result, state = _enrol_json(tmp_path, background, platform)
    assert result.exit_code == 0, result.output
    documents: list[dict[str, Any]] = [json.loads(line) for line in result.stdout.splitlines()]
    validator = _validator()
    for document in documents:
        validator.validate(document)
    assert [document["event"] for document in documents] == ["pending", "enrolled"]
    pending, enrolled = documents
    own = identities.load(state / "identity")
    assert pending["fingerprint"] == own.fingerprint == enrolled["fingerprint"]
    assert pending["user_code"] and pending["verification_uri_complete"].startswith("http")
    assert enrolled["door_keys"] == [platform.door.public_key]
    assert enrolled["control_plane"] == platform.door.origin
    assert enrolled["new_keys"] is True
    (session,) = platform.sessions.values()
    assert session.ended
    assert session.token not in result.stdout


def test_a_refused_sign_in_prints_no_enrolled_line(tmp_path: Path, background: Background) -> None:
    platform = FakePlatform(organisation="another")  # no organisation `acme` here: the platform answers 404
    result, _ = _enrol_json(tmp_path, background, platform)
    assert result.exit_code != 0
    assert "enrolled" not in result.stdout


def test_the_schema_is_closed_and_refuses_a_secret_field() -> None:
    validator = _validator()
    enrolled = {
        "event": "enrolled",
        "instance_id": "i1",
        "organisation": ORG,
        "outpost": "o1",
        "fingerprint": "SHA256:" + "A" * 43,
        "control_plane": "https://door.example.com",
        "door_keys": ["A" * 43],
        "new_keys": False,
    }
    assert validator.is_valid(enrolled)
    assert not validator.is_valid({**enrolled, "token": "x"})
    assert not validator.is_valid({**enrolled, "door_keys": []})
    assert not validator.is_valid({"event": "pending", "device_code": "x"})
