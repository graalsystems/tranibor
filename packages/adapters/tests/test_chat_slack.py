# SPDX-License-Identifier: Apache-2.0
"""Slack deliveries, verified and normalised (S89-62, ADR 0245 §5, §7 and §8).

The door hands the verifier the bytes it received; what these tests hold is that nothing is decided
from a delivery whose signature is missing, stale, wrong or over another body, that a Slack Connect
guest is never stamped with the connector's instance, and that the ChatEvent carries no token.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any
from urllib.parse import urlencode

import pytest
from tranibor_adapters.chat.slack import SlackDelivery, SlackRefusedError, receive, verify_signature
from tranibor_adapters.errors import ConfigurationError
from tranibor_contracts import ChatEvent

SECRET = "8f742231b10e8888abcd99yyyzzz85a5"  # Slack's documentation example, not a credential
TEAM = "T0123456"
INSTANCE = f"https://slack.com/{TEAM}"
NOW = 1_700_000_000.0
BOT_TOKEN_LIKE = "xoxb-0000-not-a-real-token"


def sign(body: bytes, *, ts: int = int(NOW), secret: str = SECRET) -> dict[str, str]:
    digest = hmac.new(secret.encode(), b"v0:" + str(ts).encode() + b":" + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": str(ts), "X-Slack-Signature": f"v0={digest}"}


def callback(event: dict[str, Any], **top: Any) -> bytes:
    payload = {
        "token": BOT_TOKEN_LIKE,  # Slack still posts its deprecated verification token
        "team_id": TEAM,
        "type": "event_callback",
        "event_id": "Ev0001",
        "event_time": int(NOW),
        "authorizations": [{"team_id": TEAM, "user_id": "U0BOT", "is_bot": True}],
        "event": event,
    } | top
    return json.dumps(payload).encode()


def run(body: bytes, headers: dict[str, str] | None = None, **kwargs: Any) -> SlackDelivery:
    return receive(
        body,
        headers if headers is not None else sign(body),
        secret=SECRET,
        connector="slack-main",
        instance=INSTANCE,
        now=NOW,
        **kwargs,
    )


def event_of(body: bytes, headers: dict[str, str] | None = None) -> ChatEvent:
    delivery = run(body, headers)
    assert delivery.kind == "event" and delivery.event is not None, delivery
    return delivery.event


# ───────────────────────────── the signature ─────────────────────────────


def test_a_signed_delivery_is_accepted() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "<@U0BOT> hi", "channel": "C1"}
    )
    assert event_of(body).kind == "mention"


def test_a_changed_body_is_refused() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "<@U0BOT> hi", "channel": "C1"}
    )
    headers = sign(body)
    tampered = body.replace(b"U0AUTHOR", b"U0ADMIN1")
    with pytest.raises(SlackRefusedError) as refused:
        run(tampered, headers)
    assert refused.value.reason == "bad_signature"


def test_a_replayed_delivery_is_refused() -> None:
    """A captured request signed over five minutes ago is the replay Slack's window exists for."""
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "x", "channel": "C1"}
    )
    for skew, accepted in ((-300, True), (300, True), (-301, False), (301, False), (-86_400, False)):
        headers = sign(body, ts=int(NOW) + skew)
        if accepted:
            assert run(body, headers).kind == "event"
        else:
            with pytest.raises(SlackRefusedError) as refused:
                run(body, headers)
            assert refused.value.reason == "stale"


def test_a_wrong_secret_is_refused() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "x", "channel": "C1"}
    )
    with pytest.raises(SlackRefusedError) as refused:
        run(body, sign(body, secret="another-secret"))
    assert refused.value.reason == "bad_signature"


@pytest.mark.parametrize(
    ("drop", "reason"),
    [
        ("X-Slack-Signature", "missing_signature"),
        ("X-Slack-Request-Timestamp", "missing_signature"),
    ],
)
def test_a_delivery_without_its_signature_headers_is_refused(drop: str, reason: str) -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "x", "channel": "C1"}
    )
    headers = {k: v for k, v in sign(body).items() if k != drop}
    with pytest.raises(SlackRefusedError) as refused:
        run(body, headers)
    assert refused.value.reason == reason


def test_a_timestamp_that_is_not_a_number_and_a_signature_of_another_version_are_refused() -> None:
    body = b"{}"
    good = sign(body)
    with pytest.raises(SlackRefusedError) as refused:
        run(body, good | {"X-Slack-Request-Timestamp": "yesterday"})
    assert refused.value.reason == "stale"
    with pytest.raises(SlackRefusedError) as refused:
        run(body, good | {"X-Slack-Signature": good["X-Slack-Signature"].replace("v0=", "v1=")})
    assert refused.value.reason == "bad_signature"


def test_header_names_are_read_without_regard_to_case() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "x", "channel": "C1"}
    )
    lowered = {k.lower(): v for k, v in sign(body).items()}
    assert run(body, lowered).kind == "event"


def test_a_connector_without_a_signing_secret_accepts_nothing() -> None:
    body = b"{}"
    with pytest.raises(ConfigurationError):
        verify_signature("", body, sign(body, secret=""), now=NOW)


# ───────────────────────────── url_verification ─────────────────────────────


def test_a_url_verification_is_answered_once_signed() -> None:
    body = json.dumps(
        {"type": "url_verification", "challenge": "3eZbrw1aBm2rZgRNFdxV2595E9CY3gmdALWMmHkvFXO7tYXAYM8P"}
    ).encode()
    delivery = run(body)
    assert (delivery.kind, delivery.challenge) == (
        "challenge",
        "3eZbrw1aBm2rZgRNFdxV2595E9CY3gmdALWMmHkvFXO7tYXAYM8P",
    )
    assert delivery.event is None


def test_an_unsigned_url_verification_is_not_answered() -> None:
    body = json.dumps({"type": "url_verification", "challenge": "abc"}).encode()
    with pytest.raises(SlackRefusedError):
        run(body, {})
    with pytest.raises(SlackRefusedError):
        run(body, sign(body, secret="another-secret"))


# ───────────────────────────── the instance ─────────────────────────────


def test_a_delivery_for_another_workspace_is_refused() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": "T0OTHER9", "text": "x", "channel": "C1"},
        team_id="T0OTHER9",
    )
    with pytest.raises(SlackRefusedError) as refused:
        run(body)
    assert refused.value.reason == "foreign_instance"


# ───────────────────────────── normalisation ─────────────────────────────


def test_a_mention_of_the_app_is_addressed_to_its_author() -> None:
    event = event_of(
        callback(
            {
                "type": "app_mention",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0BOT> deploy <@U0OTHER2>'s branch",
                "channel": "C1",
                "thread_ts": "1700000000.000100",
            }
        )
    )
    assert (event.source, event.connector, event.instance, event.event_id) == (
        "slack",
        "slack-main",
        INSTANCE,
        "Ev0001",
    )
    assert event.kind == "mention"
    assert [(a.id, a.instance, a.why) for a in event.addressed] == [("U0AUTHOR", INSTANCE, "author")]
    assert (event.where.channel, event.where.thread) == ("C1", "1700000000.000100")
    assert event.ts.timestamp() == NOW


def test_a_direct_message_is_addressed_to_its_author() -> None:
    event = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "im",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "hello",
                "channel": "D1",
            }
        )
    )
    assert event.kind == "direct_message"
    assert [(a.id, a.why) for a in event.addressed] == [("U0AUTHOR", "author")]


def test_a_message_mentioning_members_is_addressed_to_each_of_them_once() -> None:
    event = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0ONE111> and <@U0TWO222|two> and again <@U0ONE111>, with <@U0BOT>",
                "channel": "C1",
            }
        )
    )
    assert event.kind == "mention"
    assert [(a.id, a.instance, a.why) for a in event.addressed] == [
        ("U0ONE111", INSTANCE, "mentioned"),
        ("U0TWO222", INSTANCE, "mentioned"),
    ], "the app itself is not a person; a name given twice is one addressee"
    assert event.actor.id == "U0AUTHOR"


def test_a_message_that_mentions_nobody_is_not_an_event() -> None:
    delivery = run(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "plain",
                "channel": "C1",
            }
        )
    )
    assert (delivery.kind, delivery.event) == ("ignored", None)


def test_a_global_shortcut_is_addressed_to_its_author() -> None:
    interaction = {
        "type": "shortcut",
        "callback_id": "tranibor_ask",
        "trigger_id": "13345224609.738474920.8088930838d88f008e0",
        "user": {"id": "U0AUTHOR", "team_id": TEAM},
        "team": {"id": TEAM},
    }
    body = urlencode({"payload": json.dumps(interaction)}).encode()
    event = event_of(body)
    assert event.kind == "shortcut"
    assert event.event_id == interaction["trigger_id"], (
        "an interaction has no event id: its trigger is its identity"
    )
    assert [(a.id, a.instance, a.why) for a in event.addressed] == [("U0AUTHOR", INSTANCE, "author")]


def test_a_message_shortcut_keeps_where_it_was_taken() -> None:
    interaction = {
        "type": "message_action",
        "callback_id": "tranibor_task",
        "trigger_id": "T1.2.3",
        "user": {"id": "U0AUTHOR", "team_id": TEAM},
        "team": {"id": TEAM},
        "channel": {"id": "C9"},
        "message": {"ts": "1700000001.000200", "text": "the message the person picked"},
    }
    event = event_of(urlencode({"payload": json.dumps(interaction)}).encode())
    assert event.where.channel == "C9"
    assert event.where.thread == "1700000001.000200"


def test_a_button_is_ignored_and_so_is_a_shortcut_of_another_workspace() -> None:
    button = {
        "type": "block_actions",
        "trigger_id": "T1.2.3",
        "user": {"id": "U0AUTHOR", "team_id": TEAM},
        "team": {"id": TEAM},
    }
    assert run(urlencode({"payload": json.dumps(button)}).encode()).kind == "ignored"
    foreign = {
        "type": "shortcut",
        "callback_id": "x",
        "trigger_id": "T1.2.3",
        "user": {"id": "U0AUTHOR", "team_id": "T0OTHER9"},
        "team": {"id": "T0OTHER9"},
    }
    with pytest.raises(SlackRefusedError) as refused:
        run(urlencode({"payload": json.dumps(foreign)}).encode())
    assert refused.value.reason == "foreign_instance"


def test_what_a_bot_wrote_and_what_is_not_a_new_message_is_ignored() -> None:
    """A bot's message carries a `user` as well as a `bot_id`: only the bot_id guard drops it."""
    for event in (
        {
            "type": "message",
            "channel_type": "im",
            "bot_id": "B1",
            "user": "U0BOTUSER",
            "text": "loop",
            "channel": "D1",
        },
        {
            "type": "message",
            "channel_type": "channel",
            "bot_id": "B1",
            "user": "U0BOTUSER",
            "user_team": TEAM,
            "text": "ping <@U0MEMBER>",
            "channel": "C1",
        },
        {"type": "message", "channel_type": "im", "bot_id": "B1", "text": "loop", "channel": "D1"},
        {
            "type": "message",
            "channel_type": "im",
            "subtype": "message_changed",
            "user": "U0AUTHOR",
            "channel": "D1",
        },
        {"type": "reaction_added", "user": "U0AUTHOR", "reaction": "eyes"},
    ):
        assert run(callback(event)).kind == "ignored", event


@pytest.mark.parametrize("subtype", ["thread_broadcast", "file_share"])
def test_a_thread_broadcast_and_a_file_share_are_still_a_person_writing(subtype: str) -> None:
    event = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "subtype": subtype,
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0MEMBER>",
                "channel": "C1",
            }
        )
    )
    assert [a.id for a in event.addressed] == ["U0MEMBER"]


def test_a_signed_url_verification_without_a_string_challenge_is_malformed() -> None:
    for payload in ({"type": "url_verification"}, {"type": "url_verification", "challenge": 12}):
        with pytest.raises(SlackRefusedError) as refused:
            run(json.dumps(payload).encode())
        assert refused.value.reason == "malformed", payload


def test_an_event_callback_without_an_event_id_is_malformed() -> None:
    body = json.dumps(
        {
            "team_id": TEAM,
            "type": "event_callback",
            "event": {"type": "app_mention", "user": "U0A", "text": "x", "channel": "C1"},
        }
    ).encode()
    with pytest.raises(SlackRefusedError) as refused:
        run(body)
    assert refused.value.reason == "malformed"


def _interaction(kind: str, **fields: Any) -> bytes:
    payload = {"type": kind, "trigger_id": "T1.2.3", "team": {"id": TEAM}} | fields
    return urlencode({"payload": json.dumps(payload)}).encode()


def test_a_button_of_another_workspace_is_refused() -> None:
    body = _interaction(
        "block_actions", user={"id": "U0AUTHOR", "team_id": "T0OTHER9"}, team={"id": "T0OTHER9"}
    )
    with pytest.raises(SlackRefusedError) as refused:
        run(body)
    assert refused.value.reason == "foreign_instance"
    # A button with no team at all is refused too, not waved through.
    with pytest.raises(SlackRefusedError):
        run(urlencode({"payload": json.dumps({"type": "block_actions"})}).encode())


def test_a_message_shortcuts_text_is_bounded() -> None:
    event = event_of(
        _interaction(
            "message_action",
            user={"id": "U0AUTHOR", "team_id": TEAM},
            channel={"id": "C9"},
            message={"ts": "1.2", "text": "z" * 5000},
        )
    )
    assert event.text is not None and len(event.text) == 4000


def test_a_shortcut_of_a_connect_guest_takes_the_guests_workspace() -> None:
    event = event_of(_interaction("shortcut", user={"id": "U0GUEST11", "team_id": "T0OTHER9"}))
    assert event.actor.instance == "https://slack.com/T0OTHER9"
    assert event.addressed[0].instance == "https://slack.com/T0OTHER9"
    assert event.instance == INSTANCE


def test_a_shortcut_without_user_team_is_ours_only_in_a_channel_that_is_not_shared() -> None:
    """The contract: a person's instance is never the connector's by default."""
    own = event_of(_interaction("message_action", user={"id": "U0A"}, channel={"id": "C9"}))
    assert own.actor.instance == INSTANCE
    for flagged in (
        {"channel": {"id": "C9", "is_ext_shared_channel": True}},
        {"channel": {"id": "C9"}, "is_ext_shared_channel": True},
    ):
        shared = event_of(_interaction("message_action", user={"id": "U0GUEST11"}, **flagged))
        assert shared.actor.instance is None, flagged
        assert shared.addressed[0].instance is None, flagged


def test_a_retry_is_reported_for_the_door_to_deduplicate() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "x", "channel": "C1"}
    )
    delivery = run(body, sign(body) | {"X-Slack-Retry-Num": "2"})
    assert delivery.retry_num == 2
    assert run(body).retry_num == 0


def test_a_text_is_bounded_at_four_thousand_characters() -> None:
    event = event_of(
        callback(
            {
                "type": "app_mention",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "y" * 9000,
                "channel": "C1",
            }
        )
    )
    assert event.text is not None and len(event.text) == 4000


def test_a_malformed_body_that_is_signed_is_refused_as_malformed() -> None:
    for body in (b"not json", b"[]", b'{"type": 3}'):
        with pytest.raises(SlackRefusedError) as refused:
            run(body)
        assert refused.value.reason == "malformed", body


# ───────────────────── who the event names: Slack Connect ─────────────────────


def test_user_team_decides_the_actors_instance() -> None:
    """The actor's workspace is the event's `user_team`, before the event's `team`, before the delivery's
    `team_id`: a person of a connected workspace writing in ours is not ours."""
    other = "T0OTHER9"
    # Delivered to our workspace (team_id), written by a person of another one.
    event = event_of(
        callback(
            {
                "type": "app_mention",
                "user": "U0GUEST11",
                "user_team": other,
                "team": TEAM,
                "text": "x",
                "channel": "C1",
            },
            is_ext_shared_channel=True,
        )
    )
    assert event.actor.instance == f"https://slack.com/{other}"
    assert event.instance == INSTANCE, "the connector's instance stays the connector's"
    assert event.addressed[0].instance == f"https://slack.com/{other}"
    # With no user_team, the event's team comes next, then the delivery's.
    only_team = event_of(
        callback({"type": "app_mention", "user": "U0A", "team": "T0EVENT7", "text": "x", "channel": "C1"})
    )
    assert only_team.actor.instance == "https://slack.com/T0EVENT7"
    neither = event_of(callback({"type": "app_mention", "user": "U0A", "text": "x", "channel": "C1"}))
    assert neither.actor.instance == INSTANCE


def test_a_guest_mentioned_in_a_slack_connect_channel_is_not_stamped_with_our_instance() -> None:
    """A Slack user id is only meaningful within its own workspace. In a channel shared with another
    workspace a mentioned id may be the other one's: the delivery does not say, so it is left unsaid."""
    shared = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0GUEST11> please review",
                "channel": "C1",
            },
            is_ext_shared_channel=True,
        )
    )
    assert [(a.id, a.instance) for a in shared.addressed] == [("U0GUEST11", None)]
    # The flag may sit on the event itself.
    on_event = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0GUEST11>",
                "channel": "C1",
                "is_ext_shared_channel": True,
            }
        )
    )
    assert on_event.addressed[0].instance is None
    # The same message in one of our own channels names our workspace.
    private = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0AUTHOR",
                "user_team": TEAM,
                "text": "<@U0GUEST11>",
                "channel": "C1",
            }
        )
    )
    assert private.addressed[0].instance == INSTANCE
    # A message written by a person of another workspace means the channel is shared, whatever the flag.
    by_guest = event_of(
        callback(
            {
                "type": "message",
                "channel_type": "channel",
                "user": "U0GUEST11",
                "user_team": "T0OTHER9",
                "text": "<@U0LOCAL22>",
                "channel": "C1",
            }
        )
    )
    assert by_guest.addressed[0].instance is None


def test_the_author_of_a_connect_message_without_user_team_is_not_assumed_ours() -> None:
    event = event_of(
        callback(
            {"type": "app_mention", "user": "U0GUEST11", "text": "x", "channel": "C1"},
            is_ext_shared_channel=True,
        )
    )
    assert event.actor.instance is None
    assert event.addressed[0].instance is None


# ───────────────────────────── no token ─────────────────────────────


def test_the_event_carries_neither_a_token_nor_a_header() -> None:
    body = callback(
        {"type": "app_mention", "user": "U0AUTHOR", "user_team": TEAM, "text": "hi", "channel": "C1"}
    )
    headers = sign(body)
    event = event_of(body, headers)
    dumped = event.model_dump_json()
    for secret in (BOT_TOKEN_LIKE, SECRET, headers["X-Slack-Signature"], "v0="):
        assert secret not in dumped
    assert not {k for k in event.model_dump() if "token" in k or "header" in k or "signature" in k}
