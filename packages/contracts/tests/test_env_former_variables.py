"""ADR 0176 R4 closed in 0.32.0: a `CHOREGOS_*` variable is no longer read, and a process says so.

From 0.27.17 to 0.31.x each `CHOREGOS_X` was adopted as `TRANIBOR_X` when a package was imported. Now
nothing is adopted: the value of a former variable reaches no setting, and one warning per variable names
the one to set instead. Kubernetes service links (#2057, #2084) have the former prefix without being
settings, and are not reported.
"""

from __future__ import annotations

import logging

import pytest
from tranibor_contracts import env

#: What the kubelet wrote in an API pod of 0.27.17 for the `choregos-pg` and `choregos-api` Services.
LINKS = {
    "CHOREGOS_PG_SERVICE_HOST": "10.43.12.7",  # compat-ok
    "CHOREGOS_PG_SERVICE_PORT": "5432",  # compat-ok
    "CHOREGOS_PG_SERVICE_PORT_POSTGRES": "5432",  # compat-ok
    "CHOREGOS_PG_PORT": "tcp://10.43.12.7:5432",  # compat-ok
    "CHOREGOS_PG_PORT_5432_TCP": "tcp://10.43.12.7:5432",  # compat-ok
    "CHOREGOS_PG_PORT_5432_TCP_PROTO": "tcp",  # compat-ok
    "CHOREGOS_PG_PORT_5432_TCP_PORT": "5432",  # compat-ok
    "CHOREGOS_API_PORT_8000_TCP_ADDR": "10.43.0.4",  # compat-ok
    "CHOREGOS_EGRESS_PORT": "tcp://10.43.0.9:3128",  # compat-ok
}


#: A setting, and a `.env` entry, under the former prefix.
DATABASE = "CHOREGOS_DATABASE_URL"  # compat-ok
LOG_LEVEL = "CHOREGOS_LOG_LEVEL"  # compat-ok


def test_a_former_variable_is_reported_once_with_the_name_to_set(caplog: pytest.LogCaptureFixture) -> None:
    environ = {DATABASE: "postgresql://secret@db/x", "TRANIBOR_FAKES": "1"}
    env._reported.discard(DATABASE)
    with caplog.at_level(logging.WARNING, logger="tranibor.env"):
        assert env.report_former_variables(environ, dotenv={}) == [DATABASE]
        assert env.report_former_variables(environ, dotenv={}) == [], "once per process"
    assert "set TRANIBOR_DATABASE_URL instead" in caplog.text
    assert "secret" not in caplog.text, "the value is never said"
    assert environ == {DATABASE: "postgresql://secret@db/x", "TRANIBOR_FAKES": "1"}, "nothing adopted"


def test_a_former_variable_of_the_dotenv_is_reported_too() -> None:
    env._reported.discard(LOG_LEVEL)
    assert env.report_former_variables({}, dotenv={LOG_LEVEL: "debug"}) == [LOG_LEVEL]


@pytest.mark.parametrize(("name", "value"), sorted(LINKS.items()))
def test_a_service_link_is_recognised(name: str, value: str) -> None:
    assert env.is_service_link(name, value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHOREGOS_DATABASE_URL", "postgresql://db/x"),  # compat-ok
        ("CHOREGOS_EGRESS_PORT", "3128"),  # compat-ok
        ("CHOREGOS_API_PORT_LIMIT", "8000"),  # compat-ok
    ],
)
def test_a_setting_is_not_a_service_link(name: str, value: str) -> None:
    assert not env.is_service_link(name, value)


def test_service_links_are_not_reported(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="tranibor.env"):
        assert env.report_former_variables(dict(LINKS), dotenv={}) == []
    assert not caplog.records


def test_the_window_s_helpers_are_gone() -> None:
    """Nothing adopts a former variable or writes one beside the new name any more."""
    for helper in ("adopt_legacy_environment", "adopted", "with_legacy", "with_legacy_entries"):
        assert not hasattr(env, helper), helper
