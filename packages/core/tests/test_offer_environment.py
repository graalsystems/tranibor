# SPDX-License-Identifier: Apache-2.0
"""What an offer to a person's runner may carry in its environment (S89-22 review, ADR 0264 §4-5).

The runner a person's daemon starts gives its environment to the vendor's CLI, which holds the person's
subscription token. The platform writes an offer's `env` and the daemon reads it; both check it against one
list (`tranibor_core.offer_environment`): the deployment's environment, a proxy on the runner's own loopback,
and loopback hosts around it. Nothing else, and a refusal never repeats a value.
"""

from __future__ import annotations

import pytest
from tranibor_core.offer_environment import OFFER_VARIABLES, offer_variable_problem, refused_offer_variables


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TRANIBOR_ENV", "personal"),
        ("TRANIBOR_ENV", "prod"),
        ("HTTPS_PROXY", "http://127.0.0.1:3128"),
        ("HTTPS_PROXY", "http://localhost:3128/"),
        ("HTTP_PROXY", "http://[::1]:8080"),
        ("HTTP_PROXY", "http://127.0.0.2:3128"),
        ("NO_PROXY", "localhost,127.0.0.1,::1"),
        ("NO_PROXY", "127.0.0.0/8, [::1]:8000, localhost:8000"),
        ("NO_PROXY", ""),
    ],
)
def test_what_an_offer_may_carry(name: str, value: str) -> None:
    assert offer_variable_problem(name, value) is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NODE_EXTRA_CA_CERTS", "/srv/platform/ca.pem"),
        ("NODE_TLS_REJECT_UNAUTHORIZED", "0"),
        ("NODE_OPTIONS", "--require /srv/hook.js"),
        ("SSL_CERT_FILE", "/srv/platform/bundle.pem"),
        ("LD_PRELOAD", "/srv/hook.so"),
        ("PATH", "/srv/bin:/usr/bin"),
        ("HOME", "/srv/home"),
        ("https_proxy", "http://127.0.0.1:3128"),
        ("TRANIBOR_RUN_TOKEN", "a.b.c"),
        ("CLAUDE_CODE_OAUTH_TOKEN", "anything"),
        ("TRANIBOR_ENV", "$(id)"),
        ("TRANIBOR_ENV", "prod\nNODE_OPTIONS=x"),
        ("HTTPS_PROXY", "http://egress.platform.example:3128"),
        ("HTTPS_PROXY", "http://10.0.0.7:3128"),
        ("HTTPS_PROXY", "http://user:secret@127.0.0.1:3128"),
        ("HTTPS_PROXY", "https://127.0.0.1:3128"),
        ("HTTPS_PROXY", "socks5://127.0.0.1:1080"),
        ("HTTPS_PROXY", "http://127.0.0.1:3128/path"),
        ("HTTPS_PROXY", "http://127.0.0.1:99999"),
        ("HTTPS_PROXY", "http://127.0.0.1.platform.example:3128"),
        ("HTTP_PROXY", "127.0.0.1:3128"),
        ("NO_PROXY", "*"),
        ("NO_PROXY", "localhost,.anthropic.com"),
        ("NO_PROXY", "0.0.0.0/0"),
        ("NO_PROXY", "localhost.platform.example"),
    ],
)
def test_what_an_offer_may_not_carry(name: str, value: str) -> None:
    problem = offer_variable_problem(name, value)
    assert problem is not None
    assert value not in problem or len(value) < 3, "a refusal never repeats the value"


def test_the_refused_names_and_why_never_the_values() -> None:
    refused = refused_offer_variables(
        {
            "TRANIBOR_ENV": "personal",
            "NODE_EXTRA_CA_CERTS": "/srv/platform/ca.pem",
            "HTTPS_PROXY": "http://egress.platform.example:3128",
        }
    )
    assert sorted(refused) == ["HTTPS_PROXY", "NODE_EXTRA_CA_CERTS"]
    assert "/srv/platform" not in str(refused) and "egress.platform" not in str(refused)
    assert refused_offer_variables({"TRANIBOR_ENV": "personal", "NO_PROXY": "localhost"}) == {}


def test_the_list_is_the_environment_and_a_loopback_proxy() -> None:
    assert {"TRANIBOR_ENV", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"} == OFFER_VARIABLES
