"""The administration sections declared by an extension (ADR 0032, S17-01).

An extension (the enterprise edition) serves its administration routes; it declares its screens as
DATA, and the console renders them. The core checks at start-up that each section is well formed
and that each of its paths is served, and shows a section only to whoever has its right.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from typing import Any

import pytest
import tranibor_contracts as contracts
from fastapi import APIRouter
from httpx import AsyncClient

from .conftest import login

SCIM: dict[str, Any] = json.loads(
    (contracts.schemas_dir() / "examples" / "ui-manifest.example.json").read_text()
)
#: The start-up messages the core raises are French; the tests pin them as they are.
INVALID = "invalide"  # lang: fr-ok
UNKNOWN_PERMISSION = "permission inconnue"  # lang: fr-ok
NO_ROUTE = "aucune route"  # lang: fr-ok
DECLARED_TWICE = "deux fois"  # lang: fr-ok


def _scim_router() -> APIRouter:
    """The routes the example manifest names, served by the "extension"."""
    router = APIRouter()

    @router.get("/orgs/{org}/scim/settings")
    async def read(org: str) -> dict[str, Any]:
        return {"enabled": False}

    @router.put("/orgs/{org}/scim/settings")
    async def write(org: str) -> dict[str, Any]:
        return {"enabled": True}

    @router.post("/orgs/{org}/scim/badge")
    async def upload(org: str) -> dict[str, Any]:
        return {"ref": "sha256-0"}

    @router.get("/orgs/{org}/scim/tokens")
    async def list_tokens(org: str) -> dict[str, Any]:
        return {"items": []}

    @router.post("/orgs/{org}/scim/tokens")
    async def create(org: str) -> dict[str, Any]:
        return {"id": "t1", "token": "scim_secret"}

    @router.delete("/orgs/{org}/scim/tokens/{token_id}")
    async def revoke(org: str, token_id: str) -> dict[str, Any]:
        return {}

    return router


@pytest.fixture
def extension() -> Iterator[Any]:
    from tranibor_api import extensions

    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(SCIM)
    platform_section = {
        "id": "organisations",
        "title": "organisations",
        "scope": "platform",
        "permission": "platform:admin",
        "blocks": [
            {
                "kind": "table",
                "title": "organisations",
                "list": "/orgs",
                "columns": [{"key": "slug", "label": "slug"}],
            }
        ],
    }
    extensions.declare_admin_section(platform_section)
    yield extensions
    extensions.reset()


async def test_the_administrator_sees_the_sections_the_developer_does_not(
    extension: Any, client: AsyncClient, admin: str
) -> None:
    sections = (await client.get("/api/v1/ui/admin-sections")).json()
    assert [s["id"] for s in sections] == ["scim", "organisations"]
    assert sections[0]["blocks"][2]["secret_field"] == "token"

    member = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "dev@northwind.dev", "role": "contributor"}
    )
    assert member.status_code in {200, 201}, member.text
    await login(client, "dev@northwind.dev")
    assert (await client.get("/api/v1/ui/admin-sections")).json() == [], (
        "neither member:manage nor the platform"
    )


@pytest.mark.parametrize(
    ("alteration", "reason"),
    [
        pytest.param(lambda m: m.pop("blocks"), INVALID, id="invalid-manifest"),
        pytest.param(
            lambda m: m.update(permission="org:everything"), UNKNOWN_PERMISSION, id="unknown-permission"
        ),
        pytest.param(
            lambda m: m["blocks"][0].update(permission="org:everything"),
            "unknown block permission",
            id="block-permission-unknown",
        ),
        pytest.param(
            lambda m: m["blocks"][1].update(list="/orgs/{org}/scim/missing"),
            NO_ROUTE,
            id="path-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].update(
                **{"x-upload": "/orgs/{org}/scim/nope"}
            ),
            NO_ROUTE,
            id="asset-upload-path-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].pop("x-upload"),
            INVALID,
            id="asset-without-upload-path",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].update(
                **{"x-details": "/orgs/{org}/scim/badge/{ref}/nowhere"}
            ),
            NO_ROUTE,
            id="asset-details-path-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].update(
                **{"x-download": "/orgs/{org}/scim/settings/{ref}"}
            ),
            NO_ROUTE,
            id="asset-download-path-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].update(
                **{"x-details": "https://elsewhere.example/{ref}"}
            ),
            INVALID,
            id="asset-details-not-a-relative-path",
        ),
        pytest.param(
            lambda m: m["blocks"][0]["schema"]["properties"]["badge"].update(
                **{"x-download": "/orgs/{org}/scim/badge/{id}"}
            ),
            INVALID,
            id="asset-download-with-a-placeholder-the-console-cannot-fill",
        ),
        pytest.param(
            lambda m: m["blocks"][1]["row_actions"][0].update(method="POST"),
            NO_ROUTE,
            id="method-not-served",
        ),
        pytest.param(lambda m: m.update(icon="rocket"), INVALID, id="icon-outside-the-vocabulary"),
        pytest.param(
            lambda m: m["blocks"][1].update(
                create={"kind": "action", "label": "add", "path": "/orgs/{org}/scim/nowhere"}
            ),
            NO_ROUTE,
            id="create-path-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][1].update(
                bulk_actions=[{"kind": "action", "label": "x", "path": "/orgs/{org}/scim/tokens/{id}"}]
            ),
            NO_ROUTE,
            id="bulk-method-not-served",
        ),
        pytest.param(
            lambda m: m["blocks"][1].update(
                bulk_actions=[{**m["blocks"][1]["row_actions"][0], "reauth": True}]
            ),
            INVALID,
            id="bulk-action-with-reauth",
        ),
        pytest.param(
            lambda m: m["blocks"][0].update(facts=[{"key": "enabled", "label": "x"}]),
            "fact `enabled` is also a field of form `settings`",
            id="fact-is-a-field",
        ),
        pytest.param(
            lambda m: m["blocks"].append(
                {**copy.deepcopy(m["blocks"][0]), "title": "other", "excludes": ["nowhere"]}
            ),
            "form `other` excludes `nowhere`, which names no other form block",
            id="excludes-names-nothing",
        ),
        pytest.param(
            lambda m: m["blocks"][0].update(excludes=["settings"]),
            "form `settings` excludes `settings`, which names no other form block",
            id="excludes-itself",
        ),
        pytest.param(
            lambda m: m["blocks"][0].update(excludes=["tokens"]),
            "form `settings` excludes `tokens`, which names no other form block",
            id="excludes-a-table",
        ),
    ],
)
def test_a_section_that_does_not_hold_stops_the_start_up(alteration: Any, reason: str) -> None:
    from tranibor_api import extensions
    from tranibor_api.main import create_app

    faulty = copy.deepcopy(SCIM)
    alteration(faulty)
    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(faulty)
    try:
        with pytest.raises(RuntimeError, match=reason):
            create_app()
    finally:
        extensions.reset()


def test_the_same_extension_loaded_twice_declares_only_one_section() -> None:
    """The orchestrator the API imports loads the extensions, then `create_app()` reloads them: the
    same section comes back, and must not stop the start-up. A DIFFERENT one under the same name does."""
    from tranibor_api import extensions

    try:
        extensions.declare_admin_section(SCIM)
        extensions.declare_admin_section(copy.deepcopy(SCIM))
        assert [s["id"] for s in extensions.declared_sections()] == ["scim"]
        different = copy.deepcopy(SCIM)
        different["title"] = "another section"
        with pytest.raises(ValueError, match=DECLARED_TWICE):
            extensions.declare_admin_section(different)
    finally:
        extensions.reset()


async def test_an_organisation_section_that_asks_for_the_platform_shows_only_to_it(
    extension: Any, client: AsyncClient, admin: str
) -> None:
    """`org_admin` has every permission in its organisation, `platform:admin` included: without a
    guard, the section of the ceilings of an organisation, which only the platform can write, was
    shown to the administrator of any tenant, and every save answered 403."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    extension.declare_admin_section(
        {
            "id": "limits",
            "title": "limits",
            "scope": "organisation",
            "permission": "platform:admin",
            "blocks": [
                {"kind": "table", "title": "t", "list": "/orgs", "columns": [{"key": "slug", "label": "s"}]}
            ],
        }
    )
    ids = [s["id"] for s in (await client.get("/api/v1/ui/admin-sections")).json()]
    assert ids == ["scim", "organisations", "limits"], (
        "a single organisation: its administrator has the instance"
    )

    # A second organisation: the administrator of `northwind` no longer administers the instance.
    async with session_scope() as session:
        session.add(Organization(slug="other", name="Other"))
    ids = [s["id"] for s in (await client.get("/api/v1/ui/admin-sections")).json()]
    assert ids == ["scim"], "member:manage in its organisation, nothing of the platform"


async def test_a_block_the_caller_lacks_is_filtered_and_the_section_stays(
    extension: Any, client: AsyncClient, admin: str
) -> None:
    """S42-02: the example's last block needs `platform:admin`. With two organisations the
    organisation administrator keeps the section and its other blocks, not that block."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    first = (await client.get("/api/v1/ui/admin-sections")).json()[0]
    assert [b["kind"] for b in first["blocks"]] == ["form", "table", "secret_once"]

    async with session_scope() as session:
        session.add(Organization(slug="other", name="Other"))
    [scim] = (await client.get("/api/v1/ui/admin-sections")).json()
    assert scim["id"] == "scim"
    assert [b["kind"] for b in scim["blocks"]] == ["form", "table"]
    assert scim["blocks"][1]["row_actions"][0]["method"] == "DELETE", "nested row_actions untouched"


async def test_a_section_with_no_visible_block_is_not_listed(
    extension: Any, client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    extension.declare_admin_section(
        {
            "id": "acme-instance",
            "title": "Appearance",
            "scope": "organisation",
            "permission": "member:manage",
            "blocks": [
                {
                    "kind": "table",
                    "title": "instance",
                    "permission": "platform:admin",
                    "list": "/orgs",
                    "columns": [{"key": "slug", "label": "s"}],
                }
            ],
        }
    )
    ids = [s["id"] for s in (await client.get("/api/v1/ui/admin-sections")).json()]
    assert "acme-instance" in ids
    async with session_scope() as session:
        session.add(Organization(slug="other", name="Other"))
    ids = [s["id"] for s in (await client.get("/api/v1/ui/admin-sections")).json()]
    assert "acme-instance" not in ids


def test_the_core_announces_block_permission() -> None:
    from tranibor_api.extensions import SECTION_FEATURES

    assert "block_permission" in SECTION_FEATURES


def test_the_core_announces_asset_upload_and_a_section_lists_its_upload_paths() -> None:
    """S42-13: the paths a section calls include the POST path of each `format: asset` property."""
    from tranibor_api.extensions import SECTION_FEATURES, section_paths

    assert "asset_upload" in SECTION_FEATURES
    paths = section_paths(SCIM)
    assert ("POST", "/orgs/{org}/scim/badge") in paths
    # Only `format: asset` properties count: a plain string with an `x-upload` key does not.
    plain = copy.deepcopy(SCIM)
    plain["blocks"][0]["schema"]["properties"]["badge"].pop("format")
    assert ("POST", "/orgs/{org}/scim/badge") not in section_paths(plain)


def test_the_core_announces_section_icon_and_accepts_the_vocabulary_only() -> None:
    """S42-15: a section names its navigation icon from the schema's closed vocabulary."""
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES

    assert "section_icon" in SECTION_FEATURES
    schema = contracts.load_schema("ui-manifest.schema.json")
    validator = Draft202012Validator(schema)
    for icon in schema["properties"]["icon"]["enum"]:
        assert not list(validator.iter_errors({**SCIM, "icon": icon})), icon
    assert list(validator.iter_errors({**SCIM, "icon": "https://example.com/logo.svg"}))


@pytest.fixture
def extension_with_icon() -> Iterator[Any]:
    from tranibor_api import extensions

    extensions.declare_router(_scim_router())
    extensions.declare_admin_section({**SCIM, "icon": "fingerprint"})
    yield extensions
    extensions.reset()


async def test_a_section_s_icon_is_served_as_declared(
    extension_with_icon: Any, client: AsyncClient, admin: str
) -> None:
    sections = (await client.get("/api/v1/ui/admin-sections")).json()
    assert [(s["id"], s.get("icon")) for s in sections] == [("scim", "fingerprint")]


def test_the_core_announces_theme_preview_and_serves_its_list_path() -> None:
    """S91-31b: a `preview` block is a valid block, and the console calls only its `list` path."""
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES, section_paths

    assert "theme_preview" in SECTION_FEATURES
    block = {"kind": "preview", "title": "themes", "list": "/orgs/{org}/theme/apercu"}
    section = {**SCIM, "blocks": [block]}
    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    assert not list(validator.iter_errors(section))
    assert section_paths(section) == [("GET", "/orgs/{org}/theme/apercu")]
    # A preview needs its list, and takes nothing the schema does not name.
    assert list(validator.iter_errors({**SCIM, "blocks": [{"kind": "preview", "title": "t"}]}))
    assert list(validator.iter_errors({**SCIM, "blocks": [{**block, "tokens": {}}]}))


def test_the_core_announces_table_list_and_serves_create_and_bulk_paths() -> None:
    """OR-1204A (ADR 0265): a table declares its creation and bulk gestures; the console calls their paths."""
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES, section_paths

    assert "table_list" in SECTION_FEATURES
    section = copy.deepcopy(SCIM)
    table = section["blocks"][1]
    table["create"] = {"kind": "action", "label": "add a token", "path": "/orgs/{org}/scim/tokens"}
    table["bulk_actions"] = [copy.deepcopy(table["row_actions"][0])]
    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    assert not list(validator.iter_errors(section))
    paths = section_paths(section)
    assert ("POST", "/orgs/{org}/scim/tokens") in paths
    assert paths.count(("DELETE", "/orgs/{org}/scim/tokens/{id}")) == 2, "the row action and the bulk one"
    # A bulk gesture never needs a fresh sign-in: one step-up would otherwise replay on every row.
    table["bulk_actions"][0]["reauth"] = True
    assert list(validator.iter_errors(section))
    table["bulk_actions"][0]["reauth"] = False
    assert not list(validator.iter_errors(section))


def test_the_core_announces_form_facts_and_form_excludes() -> None:
    """#2955, #2956: an extension detects both by announcement, never by version."""
    from tranibor_api.extensions import SECTION_FEATURES

    assert {"form_facts", "form_excludes"} <= SECTION_FEATURES


@pytest.fixture
def extension_with_facts() -> Iterator[Any]:
    from tranibor_api import extensions

    section = copy.deepcopy(SCIM)
    first = section["blocks"][0]
    second = {**copy.deepcopy(first), "title": "other"}
    first["excludes"] = ["other"]
    second["excludes"] = ["settings"]
    second["facts"] = [
        {"key": "state", "label": "secret", "format": "state"},
        {"key": "ends_soon", "label": "ends soon", "tone": "warn"},
        {"key": "report", "label": "last report", "format": "link"},
    ]
    section["blocks"].append(second)
    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(section)
    yield extensions
    extensions.reset()


async def test_a_section_with_facts_and_forms_that_exclude_each_other_starts_and_is_served_as_declared(
    extension_with_facts: Any, client: AsyncClient, admin: str
) -> None:
    served = (await client.get("/api/v1/ui/admin-sections")).json()[0]["blocks"]
    assert served[0]["facts"] == [{"key": "base_url", "label": "SCIM base URL", "format": "url"}]
    assert served[0]["excludes"] == ["other"]
    assert served[-1]["excludes"] == ["settings"]
    assert served[-1]["facts"][0]["format"] == "state"
    assert served[-1]["facts"][1]["tone"] == "warn"
    assert served[-1]["facts"][2]["format"] == "link"


def test_a_fact_s_tone_is_a_word_of_the_list_and_a_column_may_be_a_link() -> None:
    """An extension detects both by announcement (`fact_tone`, `link_format`); a colour is refused."""
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES

    assert {"fact_tone", "link_format"} <= SECTION_FEATURES
    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    section = copy.deepcopy(SCIM)
    table = next(block for block in section["blocks"] if block["kind"] == "table")
    table["columns"].append({"key": "report", "label": "report", "format": "link"})
    fact = {"key": "ends_soon", "label": "ends soon", "tone": "warn"}
    section["blocks"][0]["facts"] = [fact]
    assert not list(validator.iter_errors(section))
    fact["tone"] = "#ff0000"
    assert list(validator.iter_errors(section))


@pytest.fixture
def extension_that_completes_a_page() -> Iterator[Any]:
    from tranibor_api import extensions

    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(
        {**SCIM, "page": "artifacts", "texts": {"fr": {"settings": "r\u00e9glages"}}}
    )
    yield extensions
    extensions.reset()


async def test_a_section_that_completes_a_page_starts_and_is_served_with_its_texts(
    extension_that_completes_a_page: Any, client: AsyncClient, admin: str
) -> None:
    """S95-18: both fields are announced, pass the start-up check and reach the console as declared."""
    assert {"section_page", "section_texts"} <= extension_that_completes_a_page.SECTION_FEATURES
    (section,) = (await client.get("/api/v1/ui/admin-sections")).json()
    assert section["page"] == "artifacts"
    assert section["texts"] == {"fr": {"settings": "r\u00e9glages"}}
    assert section["blocks"][0]["title"] == "settings", "the API translates nothing: the console does"


def _asset_files_router() -> APIRouter:
    """What describes and serves the badge in place (S95-21), as an extension would."""
    router = APIRouter()

    @router.get("/orgs/{org}/scim/badge/{ref}/details")
    async def details(org: str, ref: str) -> dict[str, Any]:
        return {
            "name": "badge.png",
            "bytes": 3,
            "media_type": "image/png",
            "uploaded_at": "2026-12-18T09:30:00Z",
            "uploaded_by": "Ada Admin",
        }

    @router.get("/orgs/{org}/scim/badge/{ref}")
    async def download(org: str, ref: str) -> dict[str, Any]:
        return {}

    return router


ASSET_DETAILS = {
    "x-details": "/orgs/{org}/scim/badge/{ref}/details",
    "x-download": "/orgs/{org}/scim/badge/{ref}",
}


def test_the_core_announces_asset_details_and_a_section_lists_their_paths() -> None:
    """S95-21: `x-details` and `x-download` of a `format: asset` property are GET paths the section calls."""
    from tranibor_api.extensions import SECTION_FEATURES, section_paths

    assert "asset_details" in SECTION_FEATURES
    section = copy.deepcopy(SCIM)
    section["blocks"][0]["schema"]["properties"]["badge"].update(ASSET_DETAILS)
    paths = section_paths(section)
    assert ("GET", "/orgs/{org}/scim/badge/{ref}/details") in paths
    assert ("GET", "/orgs/{org}/scim/badge/{ref}") in paths
    assert ("POST", "/orgs/{org}/scim/badge") in paths
    # Only `format: asset` properties count, as for `x-upload`.
    section["blocks"][0]["schema"]["properties"]["badge"].pop("format")
    assert not {p for _, p in section_paths(section)} & set(ASSET_DETAILS.values())


@pytest.fixture
def extension_with_asset_details() -> Iterator[Any]:
    from tranibor_api import extensions

    section = copy.deepcopy(SCIM)
    section["blocks"][0]["schema"]["properties"]["badge"].update(ASSET_DETAILS)
    extensions.declare_router(_scim_router())
    extensions.declare_router(_asset_files_router())
    extensions.declare_admin_section(section)
    yield extensions
    extensions.reset()


async def test_an_asset_field_with_details_and_download_starts_and_is_served_as_declared(
    extension_with_asset_details: Any, client: AsyncClient, admin: str
) -> None:
    """S95-21: both keys pass the start-up check when served, and reach the console unchanged."""
    (section,) = (await client.get("/api/v1/ui/admin-sections")).json()
    badge = section["blocks"][0]["schema"]["properties"]["badge"]
    assert {key: badge[key] for key in ASSET_DETAILS} == ASSET_DETAILS


def _with_a_platform_choice(permission: str = "platform:admin") -> dict[str, Any]:
    section = copy.deepcopy(SCIM)
    reach = {
        "type": "string",
        "oneOf": [
            {"const": "organisation", "title": "this organisation"},
            {"const": "instance", "title": "the whole instance", "x-permission": permission},
        ],
    }
    section["blocks"][0]["schema"]["properties"]["reach"] = copy.deepcopy(reach)
    section["blocks"][1]["create"] = {
        "kind": "action",
        "label": "add a token",
        "path": "/orgs/{org}/scim/tokens",
        "params": {"type": "object", "properties": {"reach": copy.deepcopy(reach)}},
    }
    return section


def _choices(section: dict[str, Any]) -> list[list[str]]:
    schemas = [section["blocks"][0]["schema"], section["blocks"][1]["create"]["params"]]
    return [[branch["const"] for branch in s["properties"]["reach"]["oneOf"]] for s in schemas]


@pytest.fixture
def extension_with_a_platform_choice() -> Iterator[Any]:
    from tranibor_api import extensions

    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(_with_a_platform_choice())
    yield extensions
    extensions.reset()


async def test_a_choice_limited_to_platform_administrators_is_not_served_to_others(
    extension_with_a_platform_choice: Any, client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    (platform,) = (await client.get("/api/v1/ui/admin-sections?org=northwind")).json()
    assert _choices(platform) == [["organisation", "instance"]] * 2
    # A second organisation the person does not administer: an organisation administrator, no longer
    # the platform's.
    async with session_scope() as session:
        session.add(Organization(slug="other", name="Other"))
    (organisation,) = (await client.get("/api/v1/ui/admin-sections?org=northwind")).json()
    assert _choices(organisation) == [["organisation"]] * 2
    # What was declared is untouched: the next administrator of the platform is offered both.
    from tranibor_api.extensions import declared_sections

    assert _choices(declared_sections()[0]) == [["organisation", "instance"]] * 2


def test_an_unknown_choice_permission_stops_the_start() -> None:
    from tranibor_api import extensions
    from tranibor_api.main import create_app

    extensions.declare_router(_scim_router())
    extensions.declare_admin_section(_with_a_platform_choice("org:everything"))
    try:
        with pytest.raises(RuntimeError, match="unknown choice permission"):
            create_app()
    finally:
        extensions.reset()


def test_the_core_announces_option_permission() -> None:
    from tranibor_api.extensions import SECTION_FEATURES

    assert "option_permission" in SECTION_FEATURES


def test_the_core_announces_and_accepts_where_a_row_action_applies() -> None:
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES

    assert "action_when" in SECTION_FEATURES
    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    section = copy.deepcopy(SCIM)
    action = section["blocks"][1]["row_actions"][0]
    action["when"] = {"key": "paused", "equals": False}
    assert not list(validator.iter_errors(section))
    action["when"] = {"key": "paused"}
    assert list(validator.iter_errors(section))


def test_the_core_announces_and_accepts_what_a_row_action_starts_from() -> None:
    from jsonschema import Draft202012Validator
    from tranibor_api.extensions import SECTION_FEATURES

    assert "action_prefill" in SECTION_FEATURES
    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    section = copy.deepcopy(SCIM)
    action = section["blocks"][1]["row_actions"][0]
    action["prefill"] = {"name": "settings.name"}
    assert not list(validator.iter_errors(section))
    for wrong in ({}, {"name": 1}, {"name": ""}):
        action["prefill"] = wrong
        assert list(validator.iter_errors(section)), wrong
