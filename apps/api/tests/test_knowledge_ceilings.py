"""The ceilings of a built-in knowledge base are settings, and a refusal for size says the way out (S93-04).

Every refusal for size names the limit, the setting that raises it, and that beyond it the corpus belongs in
an external index (`index_backend: external`, ADR 0291): the upload of a document past the document ceiling, a
file past the size ceiling (an upload, and a sync), a sync past the document ceiling, a Confluence space past
its page ceiling."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.config import Settings, reset_settings_cache

from .kits.knowledge_sources import sharepoint as _sharepoint
from .kits.knowledge_sources import sync as _sync

BASE = "/api/v1/orgs/northwind/knowledge"
WAY_OUT = "external index (`index_backend: external`, ADR 0291)"


def _says_the_way_out(message: str, setting: str) -> None:
    assert setting in message, message
    assert WAY_OUT in message, message
    assert "raise" in message, message


def test_the_ceilings_are_settings_with_the_documented_defaults() -> None:
    settings = Settings()
    assert settings.knowledge_max_documents == 5000
    assert settings.knowledge_confluence_max_pages == 5000
    assert settings.knowledge_graph_max_delta_pages == 200
    assert settings.knowledge_max_upload_mib == 20


async def test_an_upload_past_the_document_ceiling_names_it_the_setting_and_the_external_index(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS", "1")
    reset_settings_cache()
    assert (await client.post(BASE, json={"slug": "wiki", "name": "Wiki"})).status_code == 201
    first = await client.post(f"{BASE}/wiki/documents", files={"file": ("one.md", b"# One\n")})
    assert first.status_code == 202, first.text
    refused = await client.post(f"{BASE}/wiki/documents", files={"file": ("two.md", b"# Two\n")})
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    _says_the_way_out(detail, "TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS")
    assert "already holds 1 documents, the 1 its deployment allows" in detail
    assert "`wiki`" in detail


async def test_an_upload_past_the_size_ceiling_names_it_the_setting_and_the_external_index(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB", "1")
    reset_settings_cache()
    assert (await client.post(BASE, json={"slug": "wiki", "name": "Wiki"})).status_code == 201
    refused = await client.post(
        f"{BASE}/wiki/documents", files={"file": ("big.txt", b"a" * (1024 * 1024 + 1))}
    )
    assert refused.status_code == 413, refused.text
    detail = refused.json()["detail"]
    _says_the_way_out(detail, "TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB")
    assert "at most 1 MiB" in detail


async def test_a_sync_past_the_document_ceiling_says_so_in_its_summary(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.documents import fake_source

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS", "1")
    reset_settings_cache()
    source = await _sharepoint(client, monkeypatch)
    site = fake_source(source["id"])
    site.put("a", "a.md", b"# A\n")
    site.put("b", "b.md", b"# B\n")
    summary = await _sync(source["id"])
    assert (summary["added"], summary["skipped"]) == (1, 1), summary
    (reason,) = summary["skipped_reasons"]
    assert reason.startswith(("a.md: ", "b.md: ")), reason
    _says_the_way_out(reason, "TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS")


async def test_a_sync_of_a_file_past_the_size_ceiling_says_so_in_its_summary(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.documents import fake_source

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB", "1")
    reset_settings_cache()
    source = await _sharepoint(client, monkeypatch)
    fake_source(source["id"]).put("big", "big.md", b"# Big\n" + b"a" * (1024 * 1024))
    summary = await _sync(source["id"])
    assert (summary["added"], summary["skipped"]) == (0, 1), summary
    _says_the_way_out(summary["skipped_reasons"][0], "TRANIBOR_KNOWLEDGE_MAX_UPLOAD_MIB")
    assert "a file is at most 1 MiB" in summary["skipped_reasons"][0]


async def test_the_sync_hands_the_adapters_the_deployments_ceilings(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.knowledge.sync import _with_ceilings

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_CONFLUENCE_MAX_PAGES", "12")
    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_GRAPH_MAX_DELTA_PAGES", "34")
    reset_settings_cache()
    handed: dict[str, Any] = _with_ceilings({"base_url": "https://x.atlassian.net"})
    assert (handed["max_pages"], handed["max_delta_pages"]) == (12, 34)
    assert handed["base_url"] == "https://x.atlassian.net"
    _says_the_way_out(handed["ceiling_advice"], "TRANIBOR_KNOWLEDGE_CONFLUENCE_MAX_PAGES")


async def test_a_confluence_space_over_the_ceiling_is_refused_with_the_whole_way_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal a sync records for a source: built as the sync builds it, from the settings."""
    from tranibor_adapters.documents.base import SourceRefusedError
    from tranibor_adapters.documents.confluence import ConfluenceDocumentsConnector
    from tranibor_adapters.fakes.confluence import SITE_HOST, FakeConfluence
    from tranibor_api.knowledge.sync import _with_ceilings

    monkeypatch.setenv("TRANIBOR_KNOWLEDGE_CONFLUENCE_MAX_PAGES", "2")
    reset_settings_cache()
    site = FakeConfluence()
    site.add_space("ENG")
    for number in range(3):
        site.put_page("ENG", str(100 + number), f"Page {number}", "<p>x</p>")
    config = _with_ceilings(
        {"base_url": f"https://{SITE_HOST}", "email": site.email, "api_token": site.token}
    )
    source = ConfluenceDocumentsConnector(config).source({"space_key": "ENG"}, key="k")
    source._client._transport = site.transport()  # type: ignore[attr-defined]
    with pytest.raises(SourceRefusedError) as refused:
        await source.changes(None)
    message = str(refused.value)
    assert "3 pages, more than the 2 one sync keeps" in message
    _says_the_way_out(message, "TRANIBOR_KNOWLEDGE_CONFLUENCE_MAX_PAGES")
