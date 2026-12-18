"""A self-hosted entry of the MCP catalogue (finding #953): its address is a setting each organisation
fills. Shared by the catalogue's tests and the egress gates' tests."""

from __future__ import annotations

import pathlib
from typing import Any

import pytest
import yaml

#: The tools the entry's server lists.
TOOLS: list[dict[str, Any]] = [
    {"name": "search", "description": "search", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": True}},
    {"name": "create_issue", "description": "write", "inputSchema": {"type": "object"}},
]  # fmt: skip

#: An entry whose server each organisation runs itself (finding #953): its address is a setting.
SELF_HOSTED: dict[str, Any] = {
    "id": "our-crawler", "title": "Our crawler", "description": "A self-hosted crawler's MCP server.",
    "publisher": "us", "official": False, "reference": False, "transport": "remote", "remote": None,
    "auth": "none", "categories": ["search"],
    "remote_template": {
        "url": "{base_url}/mcp", "protocol": "streamable-http", "refused_domains": ["crawler-cloud.example"],
    },
    "required_settings": [{"name": "base_url", "title": "Your instance", "kind": "url"}],
}  # fmt: skip


@pytest.fixture
def self_hosted(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The site catalogue holds the self-hosted entry, and its server is faked."""
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer
    from tranibor_api.config import reset_settings_cache

    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": [SELF_HOSTED]}))
    monkeypatch.setenv("TRANIBOR_MCP_CATALOGUE_EXTRA", str(site))
    reset_settings_cache()
    server = FakeMcpServer(tools=[dict(t) for t in TOOLS])
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    return server
