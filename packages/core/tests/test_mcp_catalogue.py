"""The shipped MCP catalogue honours its schema and the rules that make it safe to offer (ADR 0065)."""

from __future__ import annotations

import copy
import json
import pathlib
from collections import Counter
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml
from tranibor_core import mcp_catalogue
from tranibor_core.catalogues import CatalogueError, read_catalogue
from tranibor_core.mcp_catalogue import McpEntry, install_kind

ROOT = pathlib.Path(__file__).resolve().parents[3]
EXCLUSIONS = yaml.safe_load((ROOT / "tools/catalogues/mcp/exclusions.yaml").read_text("utf-8"))
OVERRIDES = yaml.safe_load((ROOT / "tools/catalogues/mcp/overrides.yaml").read_text("utf-8"))


def _host_matches(host: str, pattern: str) -> bool:
    if pattern.startswith("*."):
        return host == pattern[2:] or host.endswith("." + pattern[2:])
    return host == pattern


def test_the_file_validates_and_ids_are_unique() -> None:
    catalogue = mcp_catalogue.load()
    ids = [e.id for e in catalogue.entries]
    assert len(ids) == len(set(ids))
    assert catalogue.meta.catalogue_version == OVERRIDES["catalogue_version"]


def test_the_catalogue_holds_well_known_servers_not_the_whole_registry() -> None:
    assert 150 <= len(mcp_catalogue.load().entries) <= 400


def test_every_installable_entry_has_an_https_remote_and_its_egress_host() -> None:
    installable = [e for e in mcp_catalogue.load().entries if e.install == "installable"]
    assert len(installable) >= 15
    for e in installable:
        assert e.remote is not None, e.id
        parsed = urlparse(e.remote.url)
        assert parsed.scheme == "https", e.id
        assert e.remote.protocol == "streamable-http", e.id
        assert e.egress_hosts == [parsed.hostname], e.id
        assert e.auth in {"none", "bearer"} or e.auth.startswith("header:"), e.id


def test_no_entry_sits_on_an_excluded_host() -> None:
    for e in mcp_catalogue.load().entries:
        for host in e.egress_hosts:
            for rule in EXCLUSIONS["hosts"]:
                assert not _host_matches(host, rule["pattern"]), f"{e.id}: {host} ({rule['reason']})"


def test_an_official_entry_has_a_vendor_in_the_map() -> None:
    official = [e for e in mcp_catalogue.load().entries if e.official]
    assert official
    for e in official:
        assert e.id in OVERRIDES["vendors"], f"{e.id} is official but names no vendor"


def test_stars_always_carry_their_date() -> None:
    for e in mcp_catalogue.load().entries:
        assert (e.stars is None) == (e.stars_as_of is None), e.id


def test_a_stdio_entry_names_what_to_run_and_an_open_licence() -> None:
    stdio = [e for e in mcp_catalogue.load().entries if e.transport == "stdio"]
    assert stdio
    for e in stdio:
        assert e.hosting is not None and e.hosting.package, e.id
        assert e.remote is None, e.id
        assert e.licence is not None, e.id


def test_nothing_in_the_file_enables_anything() -> None:
    """An entry is an offer: no field of the file can switch a connector or an operation on."""
    forbidden = {"enabled", "operations", "policy", "install", "state", "default"}
    assert forbidden.isdisjoint(McpEntry.model_fields)
    raw = yaml.safe_load(mcp_catalogue.CATALOGUE_PATH.read_text("utf-8"))
    for entry in raw["entries"]:
        assert forbidden.isdisjoint(entry), entry["id"]


def test_install_is_computed_from_the_code_not_stored() -> None:
    entry = copy.deepcopy(mcp_catalogue.load().by_id("notion"))
    assert entry is not None and entry.install == "needs_oauth"
    assert install_kind(entry.model_copy(update={"auth": "bearer"})) == "installable"
    assert install_kind(entry.model_copy(update={"transport": "stdio", "remote": None})) == "needs_hosting"
    sse = entry.model_copy(update={"remote": entry.remote.model_copy(update={"protocol": "sse"})})  # type: ignore[union-attr]
    assert install_kind(sse) == "needs_hosting"


def test_the_three_kinds_are_all_present() -> None:
    assert set(Counter(e.install for e in mcp_catalogue.load().entries)) == {
        "installable",
        "needs_oauth",
        "needs_hosting",
    }


def _write(tmp_path: pathlib.Path, mutate: Any) -> pathlib.Path:
    raw = yaml.safe_load(mcp_catalogue.CATALOGUE_PATH.read_text("utf-8"))
    mutate(raw)
    path = tmp_path / "catalogue.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), "utf-8")
    return path


def test_a_duplicate_id_is_refused(tmp_path: pathlib.Path) -> None:
    path = _write(tmp_path, lambda raw: raw["entries"].append(copy.deepcopy(raw["entries"][0])))
    with pytest.raises(CatalogueError, match="duplicate id"):
        read_catalogue(path, mcp_catalogue.SCHEMA_PATH)


def test_an_unknown_category_an_http_remote_or_a_long_description_is_refused(tmp_path: pathlib.Path) -> None:
    def break_it(raw: dict[str, Any]) -> None:
        raw["entries"][0]["categories"] = ["not-a-category"]
        raw["entries"][1]["remote"] = {"url": "http://insecure.example/mcp", "protocol": "streamable-http"}
        raw["entries"][2]["description"] = "x" * 301
        raw["entries"][3]["unexpected"] = True

    with pytest.raises(CatalogueError) as excinfo:
        read_catalogue(_write(tmp_path, break_it), mcp_catalogue.SCHEMA_PATH)
    message = str(excinfo.value)
    assert (
        "categories" in message
        and "remote" in message
        and "description" in message
        and "unexpected" in message
    )


def test_a_catalogue_version_must_be_a_calver(tmp_path: pathlib.Path) -> None:
    path = _write(tmp_path, lambda raw: raw.update(catalogue_version="latest"))
    with pytest.raises(CatalogueError, match="CalVer"):
        read_catalogue(path, mcp_catalogue.SCHEMA_PATH)


def test_an_entry_logo_is_its_own_file_and_never_an_operator_s() -> None:
    shipped = mcp_catalogue.load()
    github = shipped.by_id("github")
    assert github is not None and github.icon is not None
    path = mcp_catalogue.icon_file(github)
    assert path is not None and path.parent == mcp_catalogue.ICONS_DIR and path.stem == "github"
    assert mcp_catalogue.icon_file(github.model_copy(update={"icon": "gitlab.png"})) is None
    assert mcp_catalogue.icon_file(github.model_copy(update={"icon": "../catalogue.yaml"})) is None
    assert mcp_catalogue.icon_file(github.model_copy(update={"origin": "site"})) is None
    assert mcp_catalogue.icon_file(github.model_copy(update={"icon": None})) is None
    assert len(mcp_catalogue.icon_digest(path)) == 16


def test_a_site_entry_carries_no_logo(tmp_path: pathlib.Path) -> None:
    entry = {
        "id": "our-erp", "title": "Our ERP", "description": "x", "publisher": "us", "official": False,
        "reference": False, "transport": "remote", "auth": "bearer", "categories": ["data"],
        "remote": {"url": "https://erp.internal.example/mcp", "protocol": "streamable-http"},
        "icon": "our-erp.png",
    }  # fmt: skip
    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": [entry]}), encoding="utf-8")
    loaded = mcp_catalogue.load_with_site(str(site))
    ours = loaded.by_id("our-erp")
    assert ours is not None and ours.icon is None and mcp_catalogue.icon_file(ours) is None


def test_a_served_feed_s_logos_are_the_ones_served(tmp_path: pathlib.Path) -> None:
    shipped = mcp_catalogue.bundled()
    github = shipped.by_id("github")
    assert github is not None and github.icon is not None
    (tmp_path / github.icon).write_bytes(b"the feed's logo")
    mcp_catalogue.use_feed(shipped, tmp_path)
    try:
        assert mcp_catalogue.icon_file(github) == tmp_path / github.icon
        gitlab = shipped.by_id("gitlab")
        assert gitlab is not None and mcp_catalogue.icon_file(gitlab) is None  # not in the feed's icons
    finally:
        mcp_catalogue.use_feed(None)
    assert mcp_catalogue.icon_file(github) == mcp_catalogue.ICONS_DIR / github.icon


def test_probed_at_is_a_day_on_a_remote_entry_only(tmp_path: pathlib.Path) -> None:
    shipped = yaml.safe_load(mcp_catalogue.CATALOGUE_PATH.read_text("utf-8"))["entries"]
    remote = next(i for i, e in enumerate(shipped) if e["transport"] == "remote")
    stdio = next(i for i, e in enumerate(shipped) if e["transport"] == "stdio")

    def probed(raw: dict[str, Any]) -> None:
        raw["entries"][remote]["probed_at"] = "2026-12-02"

    ok = read_catalogue(_write(tmp_path, probed), mcp_catalogue.SCHEMA_PATH)
    assert ok["entries"][remote]["probed_at"] == "2026-12-02"
    assert McpEntry.model_validate(ok["entries"][remote]).probed_at is not None
    assert McpEntry.model_validate(shipped[stdio]).probed_at is None, "optional: an old file has none"

    for bad in ("2026-12", "02/12/2026", "yesterday", None, 20261202):
        with pytest.raises(CatalogueError, match="probed_at"):
            read_catalogue(
                _write(tmp_path, lambda raw, bad=bad: raw["entries"][remote].update(probed_at=bad)),
                mcp_catalogue.SCHEMA_PATH,
            )
    with pytest.raises(CatalogueError, match="probed_at"):
        read_catalogue(
            _write(tmp_path, lambda raw: raw["entries"][stdio].update(probed_at="2026-12-02")),
            mcp_catalogue.SCHEMA_PATH,
        )


def test_the_shipped_probe_days_are_real_days_not_after_the_recording() -> None:
    meta = json.loads((ROOT / "tests/fixtures/catalogues/mcp/meta.json").read_text("utf-8"))
    probed = [e for e in mcp_catalogue.load().entries if e.probed_at]
    assert probed
    assert all(
        e.transport == "remote" and e.probed_at.isoformat() <= meta["recorded_at"]
        for e in probed
        if e.probed_at
    )


# ───────────── a server whose address the organisation gives at install (finding #953) ─────────────

#: A self-hosted product's server: its base address is the organisation's, its vendor's cloud is refused.
SELF_HOSTED: dict[str, Any] = {
    "id": "our-crawler", "title": "Our crawler", "description": "A self-hosted crawler.", "publisher": "us",
    "official": False, "reference": False, "transport": "remote", "remote": None, "auth": "none",
    "categories": ["search"],
    "remote_template": {
        "url": "{base_url}/t/{tenant}/mcp", "protocol": "streamable-http",
        "refused_domains": ["crawler-cloud.example"],
    },
    "required_settings": [
        {"name": "base_url", "title": "Your instance", "kind": "url"},
        {"name": "tenant", "title": "Tenant", "description": "Your tenant.", "kind": "string"},
    ],
}  # fmt: skip


def _site(tmp_path: pathlib.Path, *entries: dict[str, Any]) -> str:
    site = tmp_path / "site.yaml"
    site.write_text(yaml.safe_dump({"entries": list(entries)}), encoding="utf-8")
    mcp_catalogue.load_with_site.cache_clear()
    return str(site)


def test_a_template_entry_is_installable_and_its_settings_form_the_address(tmp_path: pathlib.Path) -> None:
    entry = mcp_catalogue.load_with_site(_site(tmp_path, SELF_HOSTED)).by_id("our-crawler")
    assert entry is not None and entry.install == "installable"
    assert [s.name for s in entry.required_settings] == ["base_url", "tenant"]
    values = {"base_url": " https://crawl.acme.example/ ", "tenant": "acme"}
    assert mcp_catalogue.resolved_url(entry, values) == "https://crawl.acme.example/t/acme/mcp"


@pytest.mark.parametrize(
    ("values", "code", "name"),
    [
        ({"tenant": "acme"}, mcp_catalogue.SETTING_REQUIRED, "base_url"),
        (
            {"base_url": "https://crawl.acme.example", "tenant": "  "},
            mcp_catalogue.SETTING_REQUIRED,
            "tenant",
        ),
        (
            {"base_url": "https://a.example", "tenant": "t", "region": "eu"},
            mcp_catalogue.SETTING_INVALID,
            "region",
        ),
        ({"base_url": "http://crawl.acme.example", "tenant": "t"}, mcp_catalogue.SETTING_INVALID, "base_url"),
        (
            {"base_url": "https://someone@crawl.acme.example", "tenant": "t"},
            mcp_catalogue.SETTING_INVALID,
            "base_url",
        ),
        (
            {"base_url": "https://crawl.acme.example?x=1", "tenant": "t"},
            mcp_catalogue.SETTING_INVALID,
            "base_url",
        ),
        ({"base_url": "crawl.acme.example", "tenant": "t"}, mcp_catalogue.SETTING_INVALID, "base_url"),
        (
            {"base_url": "https://crawl.acme.example", "tenant": "../admin"},
            mcp_catalogue.SETTING_INVALID,
            "tenant",
        ),
        (
            {"base_url": "https://crawler-cloud.example", "tenant": "t"},
            mcp_catalogue.SETTING_INVALID,
            "base_url",
        ),
        (
            {"base_url": "https://api.Crawler-Cloud.example", "tenant": "t"},
            mcp_catalogue.SETTING_INVALID,
            "base_url",
        ),
    ],
)
def test_a_missing_malformed_or_refused_setting_is_named(
    tmp_path: pathlib.Path, values: dict[str, str], code: str, name: str
) -> None:
    entry = mcp_catalogue.load_with_site(_site(tmp_path, SELF_HOSTED)).by_id("our-crawler")
    assert entry is not None
    with pytest.raises(mcp_catalogue.SettingRefusedError) as refused:
        mcp_catalogue.resolved_url(entry, values)
    assert (refused.value.code, refused.value.name) == (code, name), str(refused.value)


def test_an_entry_with_a_fixed_address_takes_no_setting() -> None:
    github = mcp_catalogue.load().by_id("github")
    assert github is not None and github.remote is not None
    assert mcp_catalogue.resolved_url(github, {}) == github.remote.url
    with pytest.raises(mcp_catalogue.SettingRefusedError, match="takes no setting"):
        mcp_catalogue.resolved_url(github, {"base_url": "https://x.example"})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e["required_settings"].pop(),  # a placeholder no setting fills
        lambda e: e["required_settings"].append({"name": "region", "title": "Region", "kind": "string"}),
        lambda e: e["remote_template"].update(url="https://x.example/{base_url}/{tenant}"),  # a url mid-way
        lambda e: e["remote_template"].update(url="{tenant}.x.example/{base_url}"),
        lambda e: e.update(remote={"url": "https://x.example/mcp", "protocol": "streamable-http"}),
        lambda e: e.pop("remote_template"),  # settings that fill nothing
        lambda e: e.update(transport="stdio"),
    ],
)
def test_the_settings_fill_the_template_exactly(tmp_path: pathlib.Path, mutate: Any) -> None:
    entry = copy.deepcopy(SELF_HOSTED)
    mutate(entry)
    with pytest.raises(CatalogueError, match="our-crawler"):
        mcp_catalogue.load_with_site(_site(tmp_path, entry))


def test_a_release_that_does_not_know_the_template_never_offers_the_entry_without_its_settings() -> None:
    """A release older than the field drops it from a newer feed (ADR 0263): `remote` is null, so it lists
    the entry as `needs_hosting`, never as a server it could install with no address."""
    older = {k: v for k, v in SELF_HOSTED.items() if k not in ("remote_template", "required_settings")}
    schema = json.loads(mcp_catalogue.SCHEMA_PATH.read_text("utf-8"))
    from jsonschema import Draft202012Validator

    entry_schema = {"$ref": "#/$defs/entry", "$defs": schema["$defs"]}
    assert not list(Draft202012Validator(entry_schema).iter_errors(older))
    assert install_kind(McpEntry.model_validate(older)) == "needs_hosting"


def test_the_search_providers_declare_their_data_handling_as_unknown_and_name_their_host() -> None:
    """Finding #787: a ceiling cannot bound a provider that says nothing. Their terms were not reviewed, so
    every field is unknown (never written from memory), and the hosts the repository already names are set."""
    shipped = {e.id: e for e in mcp_catalogue.load().entries}
    for name in ("perplexity", "tavily", "brave-search", "kagi", "exa"):
        handling = shipped[name].data_handling
        assert handling is not None, name
        assert handling.model_dump() == {
            "query_retention_days": None, "query_reuse": None, "region": None, "terms_ref": None,
        }, name  # fmt: skip
    assert shipped["tavily"].egress_hosts == ["api.tavily.com"]
    assert shipped["brave-search"].egress_hosts == ["api.search.brave.com"]
    assert shipped["github"].data_handling is None


def test_a_data_handling_block_takes_the_declared_fields_and_nothing_else() -> None:
    import pytest
    from pydantic import ValidationError
    from tranibor_core.mcp_catalogue import McpDataHandling

    assert McpDataHandling(query_retention_days=0, query_reuse=False, region="eu").terms_ref is None
    with pytest.raises(ValidationError):
        McpDataHandling.model_validate({"retention": "none"})
    with pytest.raises(ValidationError):
        McpDataHandling.model_validate({"query_retention_days": -1})


def test_the_schema_accepts_the_block_and_refuses_another_one() -> None:
    from jsonschema import Draft202012Validator

    schema = json.loads(mcp_catalogue.SCHEMA_PATH.read_text("utf-8"))
    entry = {k: v for k, v in SELF_HOSTED.items() if k not in ("remote_template", "required_settings")}
    entry |= {"remote": None, "transport": "stdio", "hosting": {"package": "npm:x", "version": None}}
    validator = Draft202012Validator({"$ref": "#/$defs/entry", "$defs": schema["$defs"]})
    stated = {
        "query_retention_days": 0,
        "query_reuse": False,
        "region": None,
        "terms_ref": "https://x.test/t",
    }
    assert not list(validator.iter_errors(entry | {"data_handling": stated}))
    assert list(validator.iter_errors(entry | {"data_handling": {"retention": "none"}}))
    assert list(validator.iter_errors(entry | {"data_handling": {"terms_ref": "http://x.test/t"}}))
