# SPDX-License-Identifier: Apache-2.0
"""`tools/catalogues/build_feed.py` (ADR 0263): the bundle the workflow publishes, and its signature.

The build is byte-deterministic; signing refuses an empty key and a key that is not the pinned one (a
wrong repository secret fails in the workflow, not in every deployment); what it signs verifies as a
deployment verifies it; an entry naming an icon the directory does not hold is refused.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from tranibor_core import mcp_catalogue
from tranibor_core.catalogues import read_catalogue
from tranibor_core.mcp_catalogue import feed

from tools.catalogues import build_feed


def _pem() -> bytes:
    return Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())


def test_the_build_is_deterministic_and_holds_the_shipped_catalogue(tmp_path: Path) -> None:
    first = build_feed.build(tmp_path / "a").read_bytes()
    assert first == build_feed.build(tmp_path / "b").read_bytes()
    with tarfile.open(fileobj=io.BytesIO(first), mode="r:gz") as archive:
        # The catalogue, then every shipped logo, sorted (ADR 0065's logos, ADR 0263's bundle).
        icons = sorted(f"icons/{p.name}" for p in mcp_catalogue.ICONS_DIR.glob("*.*"))
        assert icons, "the image ships logos"
        assert archive.getnames() == ["catalogue.json", *icons]
        member = archive.extractfile("catalogue.json")
        assert member is not None
        shipped = read_catalogue(mcp_catalogue.CATALOGUE_PATH, mcp_catalogue.SCHEMA_PATH)
        assert member.read() == feed.catalogue_json(shipped)


def test_sign_then_verify_round_trips_under_the_pinned_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pem = _pem()
    monkeypatch.setattr(feed, "PINNED_PUBLIC_KEY", feed.public_key_of(pem))
    bundle = build_feed.build(tmp_path)
    monkeypatch.setenv(build_feed.KEY_ENV, pem.decode())
    signature = build_feed.sign(bundle)
    assert signature.name == "mcp-catalogue.tar.gz.sig"
    icons = len(list(mcp_catalogue.ICONS_DIR.glob("*.*")))
    assert build_feed.verify(bundle).endswith(f" {icons} icons")
    assert build_feed.main(["verify", str(bundle)]) == 0


def test_sign_refuses_no_key_and_a_key_that_is_not_pinned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = build_feed.build(tmp_path)
    monkeypatch.delenv(build_feed.KEY_ENV, raising=False)
    with pytest.raises(feed.FeedError, match="empty"):
        build_feed.sign(bundle)
    monkeypatch.setenv(build_feed.KEY_ENV, _pem().decode())
    with pytest.raises(feed.FeedError, match="pinned"):
        build_feed.sign(bundle)
    assert build_feed.main(["sign", str(bundle)]) == 1
    assert not bundle.with_name(bundle.name + ".sig").exists()


def test_an_icon_named_by_an_entry_must_be_in_the_directory(tmp_path: Path) -> None:
    (tmp_path / "github.svg").write_bytes(b"<svg/>")
    (tmp_path / "stray.svg").write_bytes(b"<svg/>")
    raw = {"entries": [{"id": "github", "icon": "github.svg"}, {"id": "exa", "icon": None}]}
    assert build_feed.icons(raw, tmp_path) == {"github.svg": b"<svg/>"}
    raw["entries"].append({"id": "notion", "icon": "notion.png"})
    with pytest.raises(feed.FeedError, match=r"notion\.png"):
        build_feed.icons(raw, tmp_path)
    assert build_feed.icons(raw, tmp_path / "absent") == {}
