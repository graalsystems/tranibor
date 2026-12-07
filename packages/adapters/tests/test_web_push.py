"""Web Push's cryptography and its sender (S89-45, ADR 0194 §4, §5).

RFC 8291 Appendix A is the known answer: the same inputs must give the RFC's own octets. The rest
holds what the
sender may and may not do with an endpoint.
"""

from __future__ import annotations

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from tranibor_adapters.notify import web_push as wp

PLAINTEXT = "V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
HEADER = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlm"
    "lMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
)
CIPHERTEXT = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrd" + "irN6GcG7sFz1y1sqLgVi1VhjVkHsUoEs" + "bI_0LpXMuGvnzQ"


def _private(raw: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(wp.unb64u(raw), "big"), ec.SECP256R1())


def test_rfc_8291_appendix_a_is_reproduced_octet_for_octet() -> None:
    body = wp.encrypt(
        wp.unb64u(PLAINTEXT),
        wp.unb64u(UA_PUBLIC),
        wp.unb64u(AUTH),
        salt=wp.unb64u(SALT),
        sender_key=_private(AS_PRIVATE),
        pad_to=None,
    )
    assert body == wp.unb64u(HEADER) + wp.unb64u(CIPHERTEXT)


def test_every_record_is_padded_to_one_length_and_the_receiver_reads_it_back() -> None:
    receiver = _private(UA_PRIVATE)
    ua_public = wp.unb64u(UA_PUBLIC)
    short = wp.encrypt(b'{"a":1}', ua_public, wp.unb64u(AUTH))
    long = wp.encrypt(b"x" * 600, ua_public, wp.unb64u(AUTH))
    assert len(short) == len(long) == 86 + wp.PADDED_TO + 16, "the size says nothing of the message"
    # the receiver side of RFC 8291 §3.4
    salt, as_public = short[:16], short[21:86]
    secret = receiver.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    )
    ikm = wp._hkdf(wp.unb64u(AUTH), secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = wp._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = wp._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = AESGCM(cek).decrypt(nonce, short[86:], None)
    assert record.rstrip(b"\x00").endswith(b'{"a":1}\x02')


def test_a_payload_that_does_not_fit_is_refused() -> None:
    with pytest.raises(ValueError, match="does not fit"):
        wp.encrypt(b"x" * wp.PADDED_TO, wp.unb64u(UA_PUBLIC), wp.unb64u(AUTH))


def test_the_vapid_header_names_the_origin_the_contact_and_the_public_key() -> None:
    pem = wp.generate_vapid_private_key()
    header = wp.vapid_header(pem, "https://push.example/send/abc?x=1", "mailto:ops@example.org", now=1000)
    assert header.startswith("vapid t=") and ", k=" in header
    token = header.split("t=", 1)[1].split(",", 1)[0]
    key = header.rsplit("k=", 1)[1]
    assert key == wp.vapid_public_key(pem)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), wp.unb64u(key))
    claims = jwt.decode(
        token, public, algorithms=["ES256"], audience="https://push.example", options={"verify_exp": False}
    )
    assert claims == {"aud": "https://push.example", "exp": 1000 + 12 * 3600, "sub": "mailto:ops@example.org"}


def test_a_vapid_key_of_another_curve_is_refused() -> None:
    from cryptography.hazmat.primitives import serialization

    other = ec.generate_private_key(ec.SECP384R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    for bad in (other.decode(), "not a key", ""):
        with pytest.raises(ValueError):
            wp.vapid_private_key(bad)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://push.example/x",
        "https://push.example:8443/x",
        "https://user:pw@push.example/x",
        "https://192.0.2.7/x",
        "https://[2001:db8::1]/x",
    ],
)
def test_an_endpoint_that_is_not_plain_https_on_a_name_is_refused(endpoint: str) -> None:
    assert wp.endpoint_problem(endpoint) is not None


def test_a_good_endpoint_has_no_problem() -> None:
    assert wp.endpoint_problem("https://fcm.googleapis.com/fcm/send/abc") is None


def _subscription(host: str = "push.example") -> wp.PushSubscription:
    return wp.PushSubscription(f"https://{host}/send/secret-path", UA_PUBLIC, AUTH)


def _sender(handler: httpx.MockTransport, addresses: list[str]) -> wp.HttpWebPushSender:
    async def resolver(host: str) -> list[str]:
        return addresses

    return wp.HttpWebPushSender(
        wp.generate_vapid_private_key(), "mailto:ops@example.org", resolver=resolver, transport=handler
    )


async def test_the_sender_connects_to_the_checked_address_and_to_nothing_else() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    result = await _sender(httpx.MockTransport(handler), ["93.184.216.34"]).send(
        _subscription(), b"{}", kind="human_step", reference="r1", urgent=True
    )
    assert result.outcome == "delivered" and result.host == "push.example"
    (request,) = seen
    assert request.url.host == "93.184.216.34", "the URL carries the address that was checked"
    assert request.headers["host"] == "push.example"
    assert request.extensions["sni_hostname"] == "push.example"
    assert request.headers["content-encoding"] == "aes128gcm"
    assert request.headers["urgency"] == "high" and request.headers["ttl"] == str(24 * 3600)
    assert request.headers["authorization"].startswith("vapid t=")
    assert "r1" not in request.headers["topic"] and len(request.headers["topic"]) <= 32
    assert request.headers["topic"] == wp.topic_of("human_step", "r1")


async def test_a_host_with_a_private_address_is_never_called() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may leave")

    for addresses in (["10.0.0.5"], ["93.184.216.34", "127.0.0.1"], []):
        result = await _sender(httpx.MockTransport(handler), addresses).send(
            _subscription(), b"{}", kind="test", reference="t", urgent=False
        )
        assert result.outcome == "refused"


async def test_a_redirect_is_not_followed() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://evil.example/"})

    result = await _sender(httpx.MockTransport(handler), ["93.184.216.34"]).send(
        _subscription(), b"{}", kind="test", reference="t", urgent=False
    )
    assert len(calls) == 1 and result.outcome == "refused"


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(201, "delivered"), (404, "gone"), (410, "gone"), (429, "retry"), (503, "retry"), (400, "refused")],
)
async def test_the_push_service_answers_decide_what_happens_next(status: int, outcome: str) -> None:
    result = await _sender(httpx.MockTransport(lambda r: httpx.Response(status)), ["93.184.216.34"]).send(
        _subscription(), b"{}", kind="test", reference="t", urgent=False
    )
    assert result.outcome == outcome


async def test_a_network_failure_is_retried_later() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    result = await _sender(httpx.MockTransport(handler), ["93.184.216.34"]).send(
        _subscription(), b"{}", kind="test", reference="t", urgent=False
    )
    assert result.outcome == "retry"


async def _sent(kind: str, reference: str) -> httpx.Request:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    await _sender(httpx.MockTransport(handler), ["93.184.216.34"]).send(
        _subscription(), b"{}", kind=kind, reference=reference, urgent=False
    )
    return seen[0]


async def test_the_test_message_lives_a_minute_and_the_others_a_day() -> None:
    assert (await _sent("test", "t")).headers["ttl"] == "60"
    assert (await _sent("human_step", "t")).headers["ttl"] == str(24 * 3600)


async def test_the_topic_is_a_url_safe_digest_that_differs_between_references() -> None:
    first, second = await _sent("human_step", "r1"), await _sent("human_step", "r2")
    topic = first.headers["topic"]
    assert topic == wp.topic_of("human_step", "r1") and len(topic) <= 32
    assert all(c.isalnum() or c in "-_" for c in topic)
    assert topic != second.headers["topic"], "a constant topic would make each push replace the last"
    assert topic != (await _sent("launch", "r1")).headers["topic"]
