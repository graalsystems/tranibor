"""The catalogue's logos: what an icon may be made of, where it is looked for, and that the files
committed are the ones recorded (ADR 0065, `tools/catalogues/mcp_icons.py`)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from tools.catalogues import mcp_icons as mi


def _png(width: int, height: int, alpha: int = 255) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", (width, height), (200, 30, 30, alpha)).save(out, format="PNG")
    return out.getvalue()


def test_an_svg_keeps_its_drawing_and_loses_everything_that_runs_or_reaches_out() -> None:
    hostile = b"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
      viewBox="0 0 24 24" onload="alert(1)">
      <script>alert(2)</script>
      <style>@import url(https://evil.example/x.css);</style>
      <foreignObject><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject>
      <image href="https://evil.example/track.png"/>
      <defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/></linearGradient></defs>
      <a href="javascript:alert(3)"><path d="M0 0h1"/></a>
      <path d="M0 0h24v24H0z" fill="url(#g)" onclick="alert(4)"/>
      <rect width="4" height="4" fill="url(https://evil.example/p)"/>
      <use xlink:href="https://evil.example/s.svg#a"/>
      <use href="#g"/>
    </svg>"""
    clean = mi.sanitize_svg(hostile).decode()
    gone_words = ["onload", "onclick", "script", "style", "foreignObject", "<image", "evil.example"]
    gone_words.append("javascript")
    for gone in gone_words:
        assert gone not in clean, gone
    assert 'fill="url(#g)"' in clean and 'href="#g"' in clean
    assert 'viewBox="0 0 24 24"' in clean
    assert "<rect" in clean  # the element stays, its outside reference does not


def test_an_svg_entity_is_never_expanded() -> None:
    xxe = b"""<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><title>&x;</title><path d="M0 0"/></svg>"""
    assert b"root:" not in mi.sanitize_svg(xxe)


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"<html><body>404</body></html>", "the root is not <svg>"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'><path d='M0 0'/></svg>", "neither viewBox nor size"),
        (b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'><script/></svg>", "draws nothing"),
        (b"<svg" + b" " * (70 * 1024), "over 64 KiB"),
    ],
)
def test_an_svg_that_is_no_icon_is_refused(content: bytes, reason: str) -> None:
    with pytest.raises(mi.IconRefusedError, match=reason):
        mi.sanitize_svg(content)


def test_a_raster_is_fitted_into_a_transparent_64_square() -> None:
    out = Image.open(io.BytesIO(mi.raster_to_png(_png(180, 90))))
    assert out.size == (64, 64) and out.mode == "RGBA"
    assert out.getpixel((32, 2))[3] == 0  # letterboxed, not stretched
    assert out.getpixel((32, 32))[3] == 255


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (_png(16, 16), "too small"),
        (_png(64, 64, alpha=0), "fully transparent"),
        (b"GIF89a-not", "not an image"),
    ],
)
def test_a_raster_that_is_no_icon_is_refused(content: bytes, reason: str) -> None:
    with pytest.raises(mi.IconRefusedError, match=reason):
        mi.raster_to_png(content)


def test_the_logo_is_looked_for_at_the_vendor_first_and_on_github_for_an_official_entry_only() -> None:
    record = {
        "server": {
            "icons": [
                {"src": "https://cdn.vendor.com/white.svg", "mimeType": "image/svg+xml", "theme": "dark"},
                {"src": "https://cdn.vendor.com/small.png", "mimeType": "image/png", "sizes": ["48x48"]},
                {"src": "https://cdn.vendor.com/big.png", "mimeType": "image/png", "sizes": ["512x512"]},
                {"src": "http://cdn.vendor.com/plain.png", "mimeType": "image/png"},
            ]
        }
    }
    vendor = {"domains": ["vendor.com"]}
    official = {"id": "v", "official": True, "repo": "https://github.com/vendor-org/mcp"}
    urls = mi.candidate_urls(official, record, vendor)
    assert urls[:3] == [
        "https://cdn.vendor.com/big.png",
        "https://cdn.vendor.com/small.png",
        "https://cdn.vendor.com/white.svg",
    ]
    assert "http://cdn.vendor.com/plain.png" not in urls
    assert urls[3] == "https://vendor.com/apple-touch-icon.png"
    assert urls[-1] == "https://github.com/vendor-org.png?size=128"
    community = {"id": "c", "official": False, "reference": False, "repo": "https://github.com/someone/mcp"}
    assert not any("github.com/someone" in u for u in mi.candidate_urls(community, None, None))
    assert mi.vendor_domains({"domains": ["googleapis.com"], "icon_domain": "cloud.google.com"}) == [
        "cloud.google.com",
        "googleapis.com",
    ]


def test_a_home_page_offers_its_linked_icons_largest_first() -> None:
    html = """<html><head>
      <link rel="icon" href="/favicon-16.png" sizes="16x16">
      <link rel="apple-touch-icon" href="/touch.png" sizes="180x180">
      <link rel="shortcut icon" href="http://plain.example/x.ico">
      <link rel="icon" type="image/svg+xml" href="/logo.svg">
      <link rel="stylesheet" href="/site.css">
    </head></html>"""
    assert mi.linked_icons(html, "https://vendor.com/") == [
        "https://vendor.com/logo.svg",
        "https://vendor.com/touch.png",
        "https://vendor.com/favicon-16.png",
    ]


def test_the_check_names_what_differs_from_the_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mi, "ICON_DIR", tmp_path)
    (tmp_path / "alpha.png").write_bytes(b"alpha")
    (tmp_path / "beta.svg").write_bytes(b"changed")
    (tmp_path / "orphan.png").write_bytes(b"o")
    import hashlib

    lock = {
        "alpha": {"file": "alpha.png", "sha256": hashlib.sha256(b"alpha").hexdigest(), "source": "s"},
        "beta": {"file": "beta.svg", "sha256": hashlib.sha256(b"beta").hexdigest(), "source": "s"},
        "gamma": {"file": "gamma.png", "sha256": "0", "source": "s"},
        "delta": {"file": "github.png", "sha256": "0", "source": "s"},
    }
    problems = mi.check_files(lock, {"alpha", "beta", "gamma"})
    assert "beta.svg: differs from its recorded digest" in problems
    assert "gamma.png: missing" in problems
    assert "orphan.png: not in icons.lock.yaml" in problems
    assert "github.png: no entry `delta` in the catalogue" in problems
    assert "github.png: an icon is named after its entry" in problems
    assert not any(p.startswith("alpha.png") for p in problems)


def test_the_shipped_logos_are_the_recorded_ones() -> None:
    from tranibor_core import mcp_catalogue

    ids = {e.id for e in mcp_catalogue.load().entries}
    lock = mi.read_lock()
    assert mi.check_files(lock, ids) == []
    assert len(lock) >= 0.8 * len(ids), "most entries have a logo"
