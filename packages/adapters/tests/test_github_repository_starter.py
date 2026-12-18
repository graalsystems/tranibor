# SPDX-License-Identifier: Apache-2.0
"""GitHub's repository starter (ADR 0309 §8, S97-10): a repository generated from the starter, once.

Every call goes to the scripted transport: no request reaches GitHub. The organisation and its names are
invented.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from tranibor_adapters.github.auth import STARTER_PERMISSIONS, GitHubAppAuth
from tranibor_adapters.github.repository_starter import (
    DESCRIPTION_MAX,
    FORGE_UNREACHABLE,
    NAME_TAKEN,
    NOT_PERMITTED,
    STARTER_UNREADABLE,
    GitHubRepositoryStarter,
)
from tranibor_core.applications import RepositoryStartError

from ._transport import Wire

API = "https://api.github.test"
STARTER = "https://github.com/northwind/app-starter"
TOKEN = "ghs_starter_only"  # gitleaks:allow - an invented token
MINT = ("POST", "/app/installations/5/access_tokens")
READ = ("GET", "/repos/northwind/supplier-slots")
GENERATE = ("POST", "/repos/northwind/app-starter/generate")
REVOKE = ("DELETE", "/installation/token")
STARTED = {
    "full_name": "northwind/supplier-slots",
    "html_url": "https://github.com/northwind/supplier-slots",
    "template_repository": {"full_name": "northwind/app-starter"},
}


@pytest.fixture(scope="module")
def pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def _starter(pem: str, wire: Wire, *, account: str = "northwind") -> GitHubRepositoryStarter:
    auth = GitHubAppAuth(
        app_id="1", private_key=pem, base_url=API, pinned_installation=5, pinned_account=account
    )
    return GitHubRepositoryStarter(auth, api_url=API, client=wire.client())


async def _start(starter: GitHubRepositoryStarter, description: str = "Suppliers book slots.") -> Any:
    return await starter.start(starter=STARTER, name="supplier-slots", description=description, key="act-1")


async def test_it_generates_a_private_repository_beside_the_starter_with_a_narrow_token_it_revokes(
    pem: str,
) -> None:
    wire = Wire(
        {
            MINT: (201, {"token": TOKEN}),
            READ: (404, {"message": "Not Found"}),
            GENERATE: (201, STARTED),
            REVOKE: (204, None),
        }
    )
    made = await _start(_starter(pem, wire))
    assert (made.url, made.created) == ("https://github.com/northwind/supplier-slots", True)
    assert wire.sent() == [MINT, READ, GENERATE, REVOKE]
    assert wire.body(0) == {"permissions": STARTER_PERMISSIONS}, (
        "the installation's token, narrowed to what a start needs: the new repository has no name to list yet"
    )
    assert wire.body(2) == {
        "owner": "northwind",
        "name": "supplier-slots",
        "description": "Suppliers book slots.",
        "private": True,
        "include_all_branches": False,
    }
    assert wire.requests[2].headers["Authorization"] == f"Bearer {TOKEN}"
    assert wire.requests[3].headers["Authorization"] == f"Bearer {TOKEN}", "the token it used is revoked"


async def test_a_second_start_answers_the_repository_the_first_started_and_generates_nothing(
    pem: str,
) -> None:
    wire = Wire({MINT: (201, {"token": TOKEN}), READ: (200, STARTED), REVOKE: (204, None)})
    made = await _start(_starter(pem, wire))
    assert (made.url, made.created) == ("https://github.com/northwind/supplier-slots", False)
    assert GENERATE not in wire.sent()


async def test_a_repository_of_that_name_not_started_from_the_starter_is_refused(pem: str) -> None:
    other = {**STARTED, "template_repository": None}
    wire = Wire({MINT: (201, {"token": TOKEN}), READ: (200, other), REVOKE: (204, None)})
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, wire))
    assert refused.value.code == NAME_TAKEN
    assert "was not started from the starter" in str(refused.value)
    assert GENERATE not in wire.sent() and REVOKE in wire.sent()


async def test_two_starts_racing_on_the_name_end_on_the_same_repository(pem: str) -> None:
    wire = Wire(
        {
            MINT: (201, {"token": TOKEN}),
            READ: [(404, {"message": "Not Found"}), (200, STARTED)],
            GENERATE: (422, {"message": "Repository creation failed.", "errors": ["name already exists"]}),
            REVOKE: (204, None),
        }
    )
    made = await _start(_starter(pem, wire))
    assert (made.url, made.created) == ("https://github.com/northwind/supplier-slots", False)


async def test_an_installation_without_administration_is_refused_by_name_and_nothing_is_generated(
    pem: str,
) -> None:
    refusal = {"message": "The permissions requested are not granted to this installation."}
    wire = Wire({MINT: (422, refusal)})
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, wire))
    assert refused.value.code == NOT_PERMITTED
    assert "Administration (write) and Contents (read)" in str(refused.value)
    assert wire.sent() == [MINT]


async def test_github_refusing_the_creation_is_said_and_the_token_still_revoked(pem: str) -> None:
    wire = Wire(
        {
            MINT: (201, {"token": TOKEN}),
            READ: (404, {"message": "Not Found"}),
            GENERATE: (403, {"message": "Resource not accessible by integration"}),
            REVOKE: (204, None),
        }
    )
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, wire))
    assert refused.value.code == NOT_PERMITTED
    assert "Resource not accessible by integration" in str(refused.value)
    assert TOKEN not in str(refused.value), "a refusal never carries the token"
    assert wire.sent()[-1] == REVOKE


async def test_a_starter_that_is_not_a_template_the_app_reads_is_named(pem: str) -> None:
    wire = Wire({MINT: (201, {"token": TOKEN}), REVOKE: (204, None)})  # generate: 404
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, wire))
    assert refused.value.code == STARTER_UNREADABLE


async def test_no_token_for_another_owner_nor_for_a_starter_off_github(pem: str) -> None:
    wire = Wire({MINT: (201, {"token": TOKEN})})
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, wire, account="globex"))
    assert refused.value.code == NOT_PERMITTED and "belongs to `globex`" in str(refused.value)
    with pytest.raises(RepositoryStartError) as elsewhere:
        await _starter(pem, wire).start(
            starter="https://gitlab.example.org/northwind/app-starter", name="x", description="", key="k"
        )
    assert elsewhere.value.code == STARTER_UNREADABLE
    assert wire.sent() == [], "nothing is asked of GitHub for either"


async def test_a_long_reason_is_cut_to_what_github_takes_and_a_silent_github_is_said(pem: str) -> None:
    wire = Wire(
        {
            MINT: (201, {"token": TOKEN}),
            READ: (404, {"message": "Not Found"}),
            GENERATE: (201, STARTED),
            REVOKE: (204, None),
        }
    )
    await _start(_starter(pem, wire), description="word " * 200)
    assert len(wire.body(2)["description"]) == DESCRIPTION_MAX

    down = Wire({MINT: httpx.ConnectError("no route")})
    with pytest.raises(RepositoryStartError) as refused:
        await _start(_starter(pem, down))
    assert refused.value.code == FORGE_UNREACHABLE
