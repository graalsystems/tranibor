# SPDX-License-Identifier: Apache-2.0
"""What the check writes: `findings.json`, the part of the contract's `RenderCheck` this program knows.

The platform adds the rest (`attempt`, `turn`, `checked_at`) when it records the document on the revision.
Everything here is bounded, so that a page that throws a thousand times still gives a short document.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final, Literal

Kind = Literal[
    "script_error", "policy_refusal", "overflow", "empty_chart", "low_contrast", "overlap", "render_failed"
]
Mode = Literal["light", "dark"]
OfficeFormat = Literal["pptx", "docx", "xlsx"]

#: The contract's bounds (`render-check.schema.json`).
MAX_FINDINGS: Final = 50
MAX_IMAGES: Final = 3
MESSAGE_MAX: Final = 300
TARGET_MAX: Final = 200
REASON_MAX: Final = 300
#: The file the program writes in its output directory.
OUTPUT_NAME: Final = "findings.json"
IMAGES_DIR: Final = "images"


def _cut(text: str, bound: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= bound else f"{text[: bound - 1]}…"


@dataclass(frozen=True)
class Finding:
    """One thing the check saw. `where` says in which render: a mode and a width, or a slide of an export."""

    kind: Kind
    message: str
    mode: Mode | None = None
    width: int | None = None
    slide: int | None = None
    format: OfficeFormat | None = None
    target: str | None = None
    measured: float | None = None
    expected: float | None = None

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "message": _cut(self.message, MESSAGE_MAX)}
        for name in ("mode", "width", "slide", "format", "measured", "expected"):
            value = getattr(self, name)
            if value is not None:
                out[name] = round(value, 2) if isinstance(value, float) else value
        if self.target:
            out["target"] = _cut(self.target, TARGET_MAX)
        return out


@dataclass(frozen=True)
class Image:
    """One image kept as evidence: a render of the page, or a page of an export."""

    name: str
    digest: str
    width: int
    height: int
    mode: Mode | None = None
    viewport: int | None = None
    slide: int | None = None
    format: OfficeFormat | None = None

    @classmethod
    def of(cls, path: Path, width: int, height: int, **where: Any) -> Image:
        digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        return cls(name=path.name, digest=digest, width=width, height=height, **where)

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "digest": self.digest,
            "width": self.width,
            "height": self.height,
        }
        for name in ("mode", "viewport", "slide", "format"):
            value = getattr(self, name)
            if value is not None:
                out[name] = value
        return out


@dataclass
class Report:
    """The findings of one check, as they are gathered; `document` is what is written."""

    findings: list[Finding] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    #: Set when nothing could be checked at all (an input the program does not understand).
    reason: str | None = None

    def add(self, finding: Finding) -> None:
        """Kept once, and at most `MAX_FINDINGS`: the same finding seen in another render is the one already
        kept, whose `mode` or `width` becomes null, "in every mode" or "at every width" the check opened."""
        for at, kept in enumerate(self.findings):
            if (kept.kind, kept.message, kept.target, kept.slide, kept.format) == (
                finding.kind,
                finding.message,
                finding.target,
                finding.slide,
                finding.format,
            ):
                self.findings[at] = replace(
                    kept,
                    mode=kept.mode if kept.mode == finding.mode else None,
                    width=kept.width if kept.width == finding.width else None,
                )
                return
        if len(self.findings) < MAX_FINDINGS:
            self.findings.append(finding)

    def keep(self, image: Image) -> None:
        if len(self.images) < MAX_IMAGES:
            self.images.append(image)

    def document(self) -> dict[str, Any]:
        if self.reason is not None:
            return {
                "status": "not_checked",
                "reason": _cut(self.reason, REASON_MAX),
                "findings": [],
                "images": [],
            }
        return {
            "status": "failed" if self.findings else "passed",
            "findings": [f.as_json() for f in self.findings],
            "images": [i.as_json() for i in self.images],
        }

    def write(self, out: Path) -> Path:
        out.mkdir(parents=True, exist_ok=True)
        path = out / OUTPUT_NAME
        path.write_text(json.dumps(self.document(), ensure_ascii=False, indent=1), encoding="utf-8")
        return path


__all__ = [
    "IMAGES_DIR",
    "MAX_FINDINGS",
    "MAX_IMAGES",
    "OUTPUT_NAME",
    "Finding",
    "Image",
    "Kind",
    "Mode",
    "OfficeFormat",
    "Report",
]
