# SPDX-License-Identifier: Apache-2.0
"""Teams activities, verified and normalised (S89-63, ADR 0273 §5, §7 and §8).

The Bot Framework signs each activity with an RS256 JWT. What these tests hold is that nothing is decided
from an activity whose token is missing, expired, signed by another key, for another bot, from another
issuer, or whose `serviceurl` claim is not the activity's own `serviceUrl` (the check that stops a token
meant for one service URL from authorising an activity that sends replies to another); that a tenant that
is not the connector's is refused; and that the ChatEvent carries no token.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from tranibor_adapters.chat.teams import (
    ISSUER,
    OPENID_METADATA_URL,
    TeamsDelivery,
    TeamsRefusedError,
    fetch_keys,
    receive,
)
from tranibor_adapters.errors import ConfigurationError
from tranibor_contracts import ChatEvent

APP_ID = "11111111-2222-3333-4444-555555555555"
TENANT = "72f988bf-86f1-41af-91ab-2d7cd011db47"
INSTANCE = f"https://login.microsoftonline.com/{TENANT}"
SERVICE_URL = "https://smba.trafficmanager.net/emea/"
NOW = 1_700_000_000.0
KID = "kid-1"

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(*pairs: tuple[str, Any], endorsements: list[str] | None = None) -> dict[str, Any]:
    extra = {"endorsements": endorsements} if endorsements is not None else {}
    return {
        "keys": [
            json.loads(RSAAlgorithm.to_jwk(key.public_key())) | {"kid": kid, "use": "sig"} | extra
            for kid, key in pairs
        ]
    }


KEYS = jwks((KID, _KEY))


def token(
    *,
    key: Any = _KEY,
    kid: str = KID,
    alg: str = "RS256",
    iss: str = ISSUER,
    aud: str = APP_ID,
    serviceurl: str | None = SERVICE_URL,
    iat: float = NOW,
    exp: float = NOW + 3600,
    nbf: float | None = None,
) -> str:
    claims: dict[str, Any] = {"iss": iss, "aud": aud, "iat": int(iat), "exp": int(exp)}
    if nbf is not None:
        claims["nbf"] = int(nbf)
    if serviceurl is not None:
        claims["serviceurl"] = serviceurl
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


def bearer(**kwargs: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(**kwargs)}"}


def activity(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "type": "message",
        "id": "1700000000001",
        "timestamp": "2023-11-14T22:13:20.000Z",
        "serviceUrl": SERVICE_URL,
        "channelId": "msteams",
        "from": {"id": "29:1abc", "name": "Ada", "aadObjectId": "oid-ada"},
        "conversation": {"id": "19:meeting@thread.v2", "conversationType": "personal", "tenantId": TENANT},
        "recipient": {"id": f"28:{APP_ID}", "name": "Tranibor"},
        "channelData": {"tenant": {"id": TENANT}},
        "text": "hello",
        "entities": [],
    }
    return base | over


def run(act: dict[str, Any], headers: dict[str, str] | None = None, **kwargs: Any) -> TeamsDelivery:
    body = json.dumps(act).encode()
    return receive(
        body,
        headers if headers is not None else bearer(),
        app_id=kwargs.pop("app_id", APP_ID),
        connector="teams-main",
        instance=kwargs.pop("instance", INSTANCE),
        keys=kwargs.pop("keys", KEYS),
        now=NOW,
        **kwargs,
    )


def event_of(act: dict[str, Any], headers: dict[str, str] | None = None, **kwargs: Any) -> ChatEvent:
    delivery = run(act, headers, **kwargs)
    assert delivery.kind == "event" and delivery.event is not None, delivery
    return delivery.event


def refused(act: dict[str, Any], headers: dict[str, str] | None = None, **kwargs: Any) -> str:
    with pytest.raises(TeamsRefusedError) as caught:
        run(act, headers, **kwargs)
    return caught.value.reason


# ───────────────────────────── the token ─────────────────────────────


def test_a_valid_token_is_accepted() -> None:
    assert event_of(activity()).kind == "direct_message"


def test_a_missing_or_malformed_authorization_is_refused() -> None:
    assert refused(activity(), {}) == "missing_token"
    assert refused(activity(), {"Authorization": "Basic abc"}) == "missing_token"
    assert refused(activity(), {"Authorization": "Bearer"}) == "missing_token"
    assert refused(activity(), {"Authorization": "Bearer not.a.jwt"}) == "bad_token"
    # The header's name is case-insensitive, as HTTP's is.
    assert event_of(activity(), {"authorization": bearer()["Authorization"]}).kind == "direct_message"


def test_a_token_signed_by_another_key_is_refused() -> None:
    # Same kid, other private key: the signature is what is checked, not the claims.
    assert refused(activity(), bearer(key=_OTHER)) == "bad_token"


def test_an_unknown_kid_is_refused() -> None:
    assert refused(activity(), bearer(kid="kid-2")) == "bad_token"


def test_the_algorithm_is_rs256_only() -> None:
    forged = jwt.encode(
        {"iss": ISSUER, "aud": APP_ID, "exp": int(NOW) + 60, "serviceurl": SERVICE_URL},
        "k" * 40,
        algorithm="HS256",
        headers={"kid": KID},
    )
    assert refused(activity(), {"Authorization": f"Bearer {forged}"}) == "bad_token"
    unsigned = jwt.encode(
        {"iss": ISSUER, "aud": APP_ID, "exp": int(NOW) + 60, "serviceurl": SERVICE_URL},
        None,
        algorithm="none",
        headers={"kid": KID},
    )
    assert refused(activity(), {"Authorization": f"Bearer {unsigned}"}) == "bad_token"


def test_an_expired_token_is_refused_within_a_five_minute_leeway() -> None:
    assert event_of(activity(), bearer(iat=NOW - 4000, exp=NOW - 299)).kind == "direct_message"
    assert refused(activity(), bearer(iat=NOW - 4000, exp=NOW - 301)) == "expired"
    assert refused(activity(), bearer(nbf=NOW + 301)) == "expired"
    assert event_of(activity(), bearer(nbf=NOW + 299)).kind == "direct_message"


def test_a_token_without_an_expiry_is_refused() -> None:
    no_exp = jwt.encode(
        {"iss": ISSUER, "aud": APP_ID, "serviceurl": SERVICE_URL},
        _KEY,
        algorithm="RS256",
        headers={"kid": KID},
    )
    assert refused(activity(), {"Authorization": f"Bearer {no_exp}"}) == "bad_token"


def test_a_token_for_another_bot_or_issuer_is_refused() -> None:
    assert refused(activity(), bearer(aud="99999999-0000-0000-0000-000000000000")) == "wrong_audience"
    assert refused(activity(), bearer(iss="https://sts.windows.net/someone/")) == "wrong_issuer"


def test_the_service_url_claim_must_be_the_activitys() -> None:
    other = activity(serviceUrl="https://attacker.example/")
    assert refused(other) == "wrong_service_url"
    assert refused(activity(), bearer(serviceurl=None)) == "wrong_service_url"
    assert refused(activity(), bearer(serviceurl="https://attacker.example/")) == "wrong_service_url"
    # A trailing slash is not a different service.
    assert event_of(activity(serviceUrl=SERVICE_URL.rstrip("/"))).kind == "direct_message"


def test_the_service_url_is_compared_without_regard_to_case() -> None:
    assert event_of(activity(serviceUrl=SERVICE_URL.upper())).kind == "direct_message"


def test_a_key_endorsed_for_other_channels_does_not_sign_for_teams() -> None:
    assert (
        event_of(activity(), keys=jwks((KID, _KEY), endorsements=["msteams", "webchat"])).kind
        == "direct_message"
    )
    assert refused(activity(), keys=jwks((KID, _KEY), endorsements=["webchat"])) == "bad_token"


def test_a_key_with_an_empty_endorsement_list_still_signs_for_teams() -> None:
    assert event_of(activity(), keys=jwks((KID, _KEY), endorsements=[])).source == "teams"


def test_a_changed_activity_url_is_refused_whatever_the_rest() -> None:
    body = json.dumps(activity()).encode().replace(SERVICE_URL.encode(), b"https://evil.example/")
    with pytest.raises(TeamsRefusedError) as caught:
        receive(body, bearer(), app_id=APP_ID, connector="c", instance=INSTANCE, keys=KEYS, now=NOW)
    assert caught.value.reason == "wrong_service_url"


def test_without_an_app_id_or_keys_nothing_is_accepted() -> None:
    with pytest.raises(ConfigurationError):
        run(activity(), app_id="")
    with pytest.raises(ConfigurationError):
        run(activity(), keys={"keys": []})
    with pytest.raises(ConfigurationError):
        run(activity(), instance="https://slack.com/T1")


def test_the_token_is_checked_before_the_body_is_read() -> None:
    with pytest.raises(TeamsRefusedError) as caught:
        receive(b"{not json", {}, app_id=APP_ID, connector="c", instance=INSTANCE, keys=KEYS, now=NOW)
    assert caught.value.reason == "missing_token"
    with pytest.raises(TeamsRefusedError) as caught:
        receive(b"{not json", bearer(), app_id=APP_ID, connector="c", instance=INSTANCE, keys=KEYS, now=NOW)
    assert caught.value.reason == "malformed"
    with pytest.raises(TeamsRefusedError) as caught:
        receive(b"[1]", bearer(), app_id=APP_ID, connector="c", instance=INSTANCE, keys=KEYS, now=NOW)
    assert caught.value.reason == "malformed"


# ───────────────────────────── the tenant ─────────────────────────────


def test_an_activity_of_another_tenant_is_refused() -> None:
    other = "00000000-0000-0000-0000-00000000dead"
    act = activity(
        conversation={"id": "c", "conversationType": "personal", "tenantId": other},
        channelData={"tenant": {"id": other}},
    )
    assert refused(act) == "foreign_instance"
    # Another tenant in one of the two places is enough.
    assert refused(activity(channelData={"tenant": {"id": other}})) == "foreign_instance"
    # No tenant at all is not "ours".
    assert refused(activity(conversation={"id": "c"}, channelData={})) == "foreign_instance"


# ───────────────────────────── normalising ─────────────────────────────


def test_a_direct_message_is_addressed_to_its_author_by_object_id() -> None:
    event = event_of(activity())
    assert event.source == "teams"
    assert event.connector == "teams-main"
    assert event.instance == INSTANCE
    assert event.event_id == "1700000000001"
    assert event.kind == "direct_message"
    assert event.actor.id == "oid-ada" and event.actor.instance == INSTANCE
    assert [(a.id, a.instance, a.why) for a in event.addressed] == [("oid-ada", INSTANCE, "author")]
    assert event.where.channel == "19:meeting@thread.v2"
    assert event.text == "hello"
    assert event.ts.year == 2023


def test_a_mention_of_the_bot_in_a_channel_is_addressed_to_its_author() -> None:
    act = activity(
        conversation={
            "id": "19:chan@thread.tacv2;messageid=1",
            "conversationType": "channel",
            "tenantId": TENANT,
        },
        text="<at>Tranibor</at> look at this",
        entities=[
            {
                "type": "mention",
                "mentioned": {"id": f"28:{APP_ID}", "name": "Tranibor"},
                "text": "<at>Tranibor</at>",
            }
        ],
    )
    event = event_of(act)
    assert event.kind == "mention"
    assert [(a.id, a.why) for a in event.addressed] == [("oid-ada", "author")]


def test_members_mentioned_are_addressed_by_object_id_and_the_bot_is_not() -> None:
    act = activity(
        conversation={"id": "19:chan@thread.tacv2", "conversationType": "channel", "tenantId": TENANT},
        entities=[
            {
                "type": "mention",
                "mentioned": {"id": f"28:{APP_ID}", "name": "Tranibor", "aadObjectId": "oid-bot"},
            },
            {"type": "mention", "mentioned": {"id": "29:bob", "name": "Bob", "aadObjectId": "oid-bob"}},
            {"type": "mention", "mentioned": {"id": "29:bob", "name": "Bob", "aadObjectId": "oid-bob"}},
        ],
    )
    event = event_of(act)
    assert event.kind == "mention"
    assert [(a.id, a.instance, a.why) for a in event.addressed] == [("oid-bob", INSTANCE, "mentioned")]


def test_a_channel_message_that_names_nobody_we_can_match_is_ignored() -> None:
    plain = activity(conversation={"id": "c", "conversationType": "channel", "tenantId": TENANT})
    assert run(plain).kind == "ignored"
    # A mention without an object id cannot be matched to a link: it is not guessed from the Teams id.
    no_oid = activity(
        conversation={"id": "c", "conversationType": "channel", "tenantId": TENANT},
        entities=[{"type": "mention", "mentioned": {"id": "29:bob", "name": "Bob"}}],
    )
    assert run(no_oid).kind == "ignored"


def test_what_is_not_a_person_writing_is_ignored() -> None:
    for kind in (
        "conversationUpdate",
        "typing",
        "installationUpdate",
        "messageReaction",
        "endOfConversation",
    ):
        assert run(activity(type=kind)).kind == "ignored", kind
    # A card submission or a message-extension invoke is not a chat event (ADR 0273 §14).
    assert (
        run(activity(type="invoke", name="adaptiveCard/action", value={"action": {"verb": "approve"}})).kind
        == "ignored"
    )
    # The bot's own echo, and a message with no human author.
    assert run(activity(**{"from": {"id": f"28:{APP_ID}", "name": "Tranibor"}})).kind == "ignored"
    assert run(activity(**{"from": {"id": "29:x", "name": "x"}})).kind == "ignored"


def test_a_message_without_an_id_is_malformed() -> None:
    act = activity()
    del act["id"]
    assert refused(act) == "malformed"


def test_the_text_is_bounded_and_the_event_has_no_token() -> None:
    event = event_of(activity(text="x" * 9000))
    assert event.text is not None and len(event.text) == 4000
    dumped = event.model_dump_json()
    for secret in (token(), "Bearer", "serviceUrl", "smba.trafficmanager.net"):
        assert secret not in dumped


# ───────────────────────────── the keys ─────────────────────────────


async def test_the_published_keys_are_read_from_the_openid_metadata() -> None:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if str(request.url) == OPENID_METADATA_URL:
            return httpx.Response(
                200, json={"jwks_uri": "https://login.botframework.com/v1/.well-known/keys"}
            )
        return httpx.Response(200, json=KEYS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        fetched = await fetch_keys(client)
    assert fetched == KEYS and len(seen) == 2


@pytest.mark.parametrize(
    "uri",
    [
        "https://attacker.example/keys",
        "http://login.botframework.com/v1/.well-known/keys",
        "https://login.botframework.com.attacker.example/keys",
    ],
)
async def test_keys_published_outside_the_bot_frameworks_host_are_not_read(uri: str) -> None:
    # Every URL other than the metadata one serves a perfectly valid key set: only the guard can refuse.
    fetched: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if str(request.url) == OPENID_METADATA_URL:
            return httpx.Response(200, json={"jwks_uri": uri})
        return httpx.Response(200, json=KEYS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ConfigurationError):
            await fetch_keys(client)
    assert fetched == [OPENID_METADATA_URL]


async def test_keys_that_are_not_keys_are_not_trusted() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"jwks_uri": "https://login.botframework.com/k", "keys": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ConfigurationError):
            await fetch_keys(client)
