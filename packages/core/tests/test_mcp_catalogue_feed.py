# SPDX-License-Identifier: Apache-2.0
"""The MCP catalogue's signed feed (ADR 0263): what a deployment accepts, and what it refuses.

Each refusal keeps the bundled catalogue served; a bundle is accepted only when its signature verifies
under the key, its members are a catalogue and icons, the catalogue honours this code's schema, and it
is newer than the image's file. The keys here are drawn per test: no private key lives in the repository.
"""

from __future__ import annotations

import base64
import copy
import io
import tarfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from tranibor_core import mcp_catalogue
from tranibor_core.catalogues import read_catalogue
from tranibor_core.mcp_catalogue import feed


@pytest.fixture(autouse=True)
def _bundled_again() -> Iterator[None]:
    mcp_catalogue.use_feed(None)
    yield
    mcp_catalogue.use_feed(None)


def _key() -> tuple[bytes, str]:
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    return pem, feed.public_key_of(pem)


def _raw(**changes: Any) -> dict[str, Any]:
    raw = copy.deepcopy(read_catalogue(mcp_catalogue.CATALOGUE_PATH, mcp_catalogue.SCHEMA_PATH))
    raw.update(catalogue_version="2099.1.0", generated_at="2099-01-01T00:00:00Z")
    raw.update(changes)
    return raw


def _signed(raw: dict[str, Any], icons: dict[str, bytes] | None = None) -> tuple[bytes, bytes, str]:
    pem, public = _key()
    bundle = feed.build_bundle(raw, icons)
    return bundle, feed.sign(bundle, pem), public


def test_a_signed_newer_bundle_is_taken_kept_and_served(tmp_path: Path) -> None:
    raw = _raw()
    raw["entries"][0]["description"] = "A description only the feed carries."
    bundle, signature, public = _signed(raw, {"github.svg": b"<svg/>"})
    when = datetime(2099, 1, 2, tzinfo=UTC)
    taken = feed.take(bundle, signature, tmp_path, public_key=public, fetched_at=when)
    assert taken.meta.origin == "feed" and taken.meta.fetched_at == when
    assert taken.meta.catalogue_version == "2099.1.0"
    mcp_catalogue.use_feed(taken, feed.icons_of(tmp_path))
    assert mcp_catalogue.load().entries[0].description == "A description only the feed carries."
    assert mcp_catalogue.load_with_site(None).meta.origin == "feed"
    assert (mcp_catalogue.icons_dir() / "github.svg").read_bytes() == b"<svg/>"
    # Read back after a restart: verified again, the same catalogue, the time it was fetched.
    kept = feed.kept(tmp_path, public_key=public)
    assert kept is not None and kept.meta.fetched_at == when and kept.entries == taken.entries
    mcp_catalogue.use_feed(None)
    assert mcp_catalogue.load().meta.origin == "bundled"
    assert mcp_catalogue.icons_dir() == mcp_catalogue.ICONS_DIR


def test_the_bundle_is_deterministic() -> None:
    raw = _raw()
    assert feed.build_bundle(raw, {"a.svg": b"1"}) == feed.build_bundle(copy.deepcopy(raw), {"a.svg": b"1"})


def test_a_forged_signature_or_another_key_is_refused(tmp_path: Path) -> None:
    bundle, signature, public = _signed(_raw())
    _, other = _key()
    with pytest.raises(feed.FeedError, match="signature"):
        feed.take(bundle, signature, tmp_path, public_key=other)
    forged = base64.b64encode(b"\0" * 64)
    with pytest.raises(feed.FeedError, match="signature"):
        feed.take(bundle, forged, tmp_path, public_key=public)
    with pytest.raises(feed.FeedError, match="signature"):
        feed.take(bundle + b"x", signature, tmp_path, public_key=public)
    assert not any(tmp_path.iterdir())


def test_the_pinned_key_is_the_default_and_refuses_a_bundle_signed_elsewhere(tmp_path: Path) -> None:
    bundle, signature, _ = _signed(_raw())
    with pytest.raises(feed.FeedError, match="signature"):
        feed.take(bundle, signature, tmp_path)
    assert len(base64.b64decode(feed.PINNED_PUBLIC_KEY)) == 32


def test_a_truncated_bundle_is_refused_even_when_signed(tmp_path: Path) -> None:
    pem, public = _key()
    truncated = feed.build_bundle(_raw())[:200]
    with pytest.raises(feed.FeedError, match="readable"):
        feed.take(truncated, feed.sign(truncated, pem), tmp_path, public_key=public)


def _tar(members: dict[str, bytes], *, link: str | None = None) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link)
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            archive.addfile(info)
    return out.getvalue()


@pytest.mark.parametrize(
    ("members", "link", "reason"),
    [
        ({"../catalogue.json": b"{}"}, None, "no place"),
        ({"catalogue.json": b"{}", "icons/../../x.svg": b""}, None, "no place"),
        ({"catalogue.json": b"{}", "run.sh": b""}, None, "no place"),
        ({"catalogue.json": b"{}"}, "icons/a.svg", "not a regular file"),
        ({"icons/a.svg": b""}, None, "no catalogue.json"),
        ({"catalogue.json": b"not json"}, None, "not JSON"),
        ({"catalogue.json": b"{}", "icons/a.svg": b"x" * (feed.MAX_ICON_BYTES + 1)}, None, "too large"),
    ],
)
def test_members_other_than_a_catalogue_and_icons_are_refused(
    tmp_path: Path, members: dict[str, bytes], link: str | None, reason: str
) -> None:
    pem, public = _key()
    bundle = _tar(members, link=link)
    with pytest.raises(feed.FeedError, match=reason):
        feed.take(bundle, feed.sign(bundle, pem), tmp_path, public_key=public)


def test_an_older_or_equal_catalogue_is_not_taken(tmp_path: Path) -> None:
    shipped = mcp_catalogue.bundled().meta
    same = _raw(catalogue_version=shipped.catalogue_version, generated_at=shipped.generated_at.isoformat())
    for raw in (_raw(catalogue_version="2020.1.0", generated_at="2099-01-01T00:00:00Z"), same):
        bundle, signature, public = _signed(raw)
        with pytest.raises(feed.FeedError, match="not newer"):
            feed.take(bundle, signature, tmp_path, public_key=public)
    # The same version generated later is newer: a refresh that did not bump the CalVer still flows.
    later = _raw(catalogue_version=shipped.catalogue_version, generated_at="2099-01-01T00:00:00Z")
    bundle, signature, public = _signed(later)
    assert feed.take(bundle, signature, tmp_path, public_key=public).meta.origin == "feed"


def test_another_schema_version_is_refused_and_says_to_upgrade(tmp_path: Path) -> None:
    bundle, signature, public = _signed(_raw(schema_version=2))
    with pytest.raises(feed.FeedError, match="upgrade"):
        feed.take(bundle, signature, tmp_path, public_key=public)


def test_a_catalogue_that_breaks_the_schema_is_refused(tmp_path: Path) -> None:
    raw = _raw()
    raw["entries"][0]["remote"] = {"url": "http://plain.example/mcp", "protocol": "streamable-http"}
    bundle, signature, public = _signed(raw)
    with pytest.raises(feed.FeedError, match="schema"):
        feed.take(bundle, signature, tmp_path, public_key=public)
    raw = _raw()
    raw["entries"].append(copy.deepcopy(raw["entries"][0]))
    bundle, signature, public = _signed(raw)
    with pytest.raises(feed.FeedError, match="duplicate"):
        feed.take(bundle, signature, tmp_path, public_key=public)
    bundle, signature, public = _signed(_raw(catalogue_version="next"))
    with pytest.raises(feed.FeedError):
        feed.take(bundle, signature, tmp_path, public_key=public)


def test_a_feed_entry_whose_settings_do_not_fill_its_template_is_refused(tmp_path: Path) -> None:
    """The schema cannot say that each setting fills one placeholder (finding #953): the model does, and a
    feed that breaks it is refused before it is served, as the schema's own errors are."""
    template = {
        "transport": "remote",
        "remote": None,
        "remote_template": {"url": "{base_url}/mcp", "protocol": "streamable-http"},
        "required_settings": [{"name": "base_url", "title": "Your instance", "kind": "url"}],
    }
    raw = _raw()
    raw["entries"][0].update(copy.deepcopy(template))
    bundle, signature, public = _signed(raw)
    taken = feed.take(bundle, signature, tmp_path, public_key=public)
    assert taken.entries[0].install in ("installable", "needs_oauth")
    raw["entries"][0]["remote_template"]["url"] = "{base_url}/{tenant}/mcp"
    bundle, signature, public = _signed(raw)
    with pytest.raises(feed.FeedError, match="placeholders"):
        feed.take(bundle, signature, tmp_path / "again", public_key=public)


def test_an_entry_field_this_release_does_not_know_is_dropped_not_fatal(tmp_path: Path) -> None:
    raw = _raw()
    raw["entries"][0]["icon"] = "context7.svg"
    raw["entries"][0]["a_future_field"] = {"anything": True}
    bundle, signature, public = _signed(raw)
    taken = feed.take(bundle, signature, tmp_path, public_key=public)
    assert taken.entries[0].id == raw["entries"][0]["id"]
    # A field it knows is still checked: an unknown top-level key is refused.
    bundle, signature, public = _signed(_raw(surprise=True))
    with pytest.raises(feed.FeedError, match="schema"):
        feed.take(bundle, signature, tmp_path, public_key=public)


def test_a_kept_bundle_tampered_with_or_overtaken_by_the_image_is_not_served(tmp_path: Path) -> None:
    bundle, signature, public = _signed(_raw())
    feed.take(bundle, signature, tmp_path, public_key=public)
    (tmp_path / feed.BUNDLE_NAME).write_bytes(bundle + b"!")
    with pytest.raises(feed.FeedError, match="signature"):
        feed.kept(tmp_path, public_key=public)
    assert feed.kept(tmp_path / "nothing", public_key=public) is None
    older = _raw(catalogue_version="2026.1.0", generated_at="2026-01-01T00:00:00Z")
    bundle, signature, public = _signed(older)
    (tmp_path / feed.BUNDLE_NAME).write_bytes(bundle)
    (tmp_path / feed.SIGNATURE_NAME).write_bytes(signature)
    assert feed.kept(tmp_path, public_key=public) is None


def test_icons_are_replaced_whole(tmp_path: Path) -> None:
    bundle, signature, public = _signed(_raw(), {"a.svg": b"a", "b.png": b"b"})
    feed.take(bundle, signature, tmp_path, public_key=public)
    bundle, signature, public = _signed(_raw(), {"b.png": b"B"})
    feed.take(bundle, signature, tmp_path, public_key=public)
    assert sorted(p.name for p in feed.icons_of(tmp_path).iterdir()) == ["b.png"]
    assert (feed.icons_of(tmp_path) / "b.png").read_bytes() == b"B"
