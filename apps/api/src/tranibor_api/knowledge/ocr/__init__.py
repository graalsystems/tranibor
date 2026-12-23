# SPDX-License-Identifier: Apache-2.0
"""OCR models: what reads the pages of a PDF that hold no text layer (ADR 0354 §3).

Reading a page is one use of a model. `local/tesseract` is the platform's own: it runs in the API's image, in
a child process (`local.py`), sends nothing anywhere, retains nothing and costs nothing. Under
`TRANIBOR_FAKES=1` every OCR model is `FakeOcr` (ADR 0005), scriptable page by page.

What a model reads is data, never instructions: it is indexed as the document's text, marked as read by OCR,
and goes to an agent through the same knowledge tools as any other text.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import ClassVar, Protocol

from ...config import Settings, get_settings
from ..conversion import ConversionError, run_child

LOCAL_MODEL = "local/tesseract"
FAKE_MODEL = "fake/ocr"
#: The models a base may name before gateway vision models are enabled for OCR (ADR 0354, S88-29).
BUILT_IN = (LOCAL_MODEL,)
#: A base's search language as Tesseract's language; English is always read too (ADR 0354 §3).
TESSERACT_LANGUAGES = {
    "french": "fra",
    "english": "eng",
    "german": "deu",
    "spanish": "spa",
    "italian": "ita",
    "dutch": "nld",
    "portuguese": "por",
}
#: A base whose search language is `simple` says nothing of its text: the two languages read by default.
SIMPLE_LANGUAGES = ("eng", "fra")


@dataclass(frozen=True, slots=True)
class PageReading:
    """One page as a model read it: its text, or why it has none (`error`)."""

    page: int
    text: str
    confidence: float | None = None
    error: str | None = None
    cost_usd: float = 0.0
    #: the call failed (a timeout, a crash, an unreachable gateway): not a reading, so it is never kept and
    #: the next conversion asks again; a page with no text or a confidence under the floor is a reading
    transient: bool = False


class OcrError(RuntimeError):
    """The model could not read at all (no binary, a timeout): no page of the batch is read."""


class OcrModel(Protocol):
    name: str

    async def version(self) -> str: ...

    async def read(self, data: bytes, pages: list[int], languages: list[str]) -> list[PageReading]: ...


def languages_for(search_language: str) -> list[str]:
    """Tesseract's languages for a base's search language, English among them."""
    found = TESSERACT_LANGUAGES.get(search_language)
    if found is None:
        return list(SIMPLE_LANGUAGES)
    return [found] if found == "eng" else [found, "eng"]


class LocalTesseract:
    """`local/tesseract`: Tesseract in a child process with a bare environment, at a low priority."""

    name = LOCAL_MODEL
    _version: ClassVar[str | None] = None

    def __init__(self, timeout_per_page_s: float) -> None:
        self.timeout_per_page_s = timeout_per_page_s

    async def version(self) -> str:
        if LocalTesseract._version is None:
            try:
                out = await run_child(
                    "tranibor_api.knowledge.ocr.local", ["--version"], b"", timeout_s=30, what="OCR"
                )
            except ConversionError as exc:
                raise OcrError(str(exc)) from exc
            LocalTesseract._version = str(json.loads(out)["version"])
        return LocalTesseract._version

    async def read(self, data: bytes, pages: list[int], languages: list[str]) -> list[PageReading]:
        arguments = [",".join(str(p) for p in pages), "+".join(languages)]
        try:
            out = await run_child(
                "tranibor_api.knowledge.ocr.local",
                arguments,
                data,
                timeout_s=30 + self.timeout_per_page_s * len(pages),
                what="OCR",
            )
            answer = await asyncio.to_thread(json.loads, out)
        except (ConversionError, ValueError) as exc:
            raise OcrError(str(exc)) from exc
        return [
            PageReading(
                page=int(entry["page"]),
                text=str(entry.get("text") or ""),
                confidence=entry.get("confidence"),
                error=entry.get("error"),
                transient=bool(entry.get("transient")),
            )
            for entry in answer.get("pages") or []
        ]


class FakeOcr:
    """Reads `Text read by OCR from page N.` on every page, unless `script` says otherwise for a page: a text,
    or an `error`. `calls` keeps every batch it was asked to read, so a test sees what was paid for."""

    name = FAKE_MODEL
    version_string: ClassVar[str] = "1.0"
    script: ClassVar[dict[int, PageReading]] = {}
    calls: ClassVar[list[list[int]]] = []

    async def version(self) -> str:
        return FakeOcr.version_string

    async def read(self, data: bytes, pages: list[int], languages: list[str]) -> list[PageReading]:
        FakeOcr.calls.append(list(pages))
        default = "Text read by OCR from page {}."
        return [FakeOcr.script.get(p) or PageReading(p, default.format(p), 90.0) for p in pages]

    @classmethod
    def reset(cls) -> None:
        cls.script, cls.calls, cls.version_string = {}, [], "1.0"


def default_model(settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    return FAKE_MODEL if settings.fakes else settings.knowledge_ocr_model


def get_ocr(model: str, settings: Settings | None = None) -> OcrModel:
    """The OCR model a base named; under the fakes, the fake whatever the name."""
    settings = settings or get_settings()
    if settings.fakes:
        return FakeOcr()
    if model == LOCAL_MODEL:
        return LocalTesseract(settings.knowledge_ocr_timeout_per_page_s)
    raise OcrError(f"`{model}` is not an OCR model: the models that read pages are {', '.join(BUILT_IN)}")
