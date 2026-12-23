# SPDX-License-Identifier: Apache-2.0
"""The two settings of an MCP connector's own interfaces (ADR 0353): off unless said, and domains a
content policy can name exactly."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_adapters import specs
from tranibor_adapters.errors import ConfigurationError

URL = {"url": "https://orders.test/mcp"}


def test_domains_are_https_hosts_or_wildcards_of_one() -> None:
    specs._mcp_check(
        {**URL, "interfaces": True, "interface_domains": ["https://cdn.example.com", "https://*.example.com"]}
    )


@pytest.mark.parametrize(
    "domain",
    [
        "http://cdn.example.com",
        "https://cdn.example.com/path",
        "https://cdn.example.com; script-src *",
        "https://cdn.example.com\n",
        "https://*",
        "https://*.com:443",
        "https://CDN.example.com",
        "https://10.0.0.1",
        "cdn.example.com",
        "*",
        "data:",
        7,
    ],
)
def test_a_domain_a_policy_would_read_otherwise_is_refused(domain: Any) -> None:
    with pytest.raises(ConfigurationError, match="interface_domains"):
        specs._mcp_check({**URL, "interface_domains": [domain]})


@pytest.mark.parametrize(
    "said", [{"interfaces": "yes"}, {"interface_domains": "https://a.example.com"},
             {"interface_domains": ["https://a.example.com"] * 33}]
)  # fmt: skip
def test_a_setting_of_another_shape_is_refused(said: dict[str, Any]) -> None:
    with pytest.raises(ConfigurationError, match="interface"):
        specs._mcp_check({**URL, **said})
