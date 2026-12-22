# SPDX-License-Identifier: Apache-2.0
"""The local OCR model `local/tesseract`, in a child process (ADR 0354 §3):
`python -m tranibor_api.knowledge.ocr.local <pages> <languages>`, or `--version` alone, or `--render <pages>`
(the pages as PNG images, for a gateway vision model to read, `gateway.py`), or `--census` (the pages without
a text layer, `{"total", "without_text"}`, for the estimate of a PDF converted before OCR).

The PDF's bytes come on stdin. `<pages>` are the 1-based numbers of the pages to read (`2,5,6`) and
`<languages>` are Tesseract's (`fra+eng`). A JSON object goes to stdout:
`{"version": "5.3.0", "pages": [{"page", "text", "confidence", "words", "error"?}]}`. Like the converter, the
process sees none of the API's secrets (`conversion.run_child` gives it a bare environment) and is stopped
past its timeout.

Each page is rendered twice with PDFium. The **fine** pass (150 dpi, the long edge capped at 4,000 px) reads
body text. The **coarse** pass (36 dpi) reads what is too large for the fine one: on the measured slides,
Tesseract read no display title at 150 or 72 dpi and every one at 36 dpi (ADR 0354, measurements §3). A
confident coarse line is kept where the fine pass kept nothing, or kept only fragments (`C | | | a`).

A word under `WORD_FLOOR` (Tesseract's 0-100 confidence) is dropped: on the measured pages those are the
decorations (`O` for a circled number, `[2]`). A page whose words average under `PAGE_FLOOR` (every word with
a letter or a digit, kept or not) is reported with its confidence and no text: the measured clean pages
average 89 to 94 and a damaged fax 52, whose words are garbage that would be indexed as text.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

#: Words under this confidence are dropped (Tesseract's scale, 0-100).
WORD_FLOOR = 50.0
#: A page whose kept words average under this is not read: its text would be garbage (ADR 0354 §3).
PAGE_FLOOR = 70.0
#: A coarse-pass word must be at least this confident to add a line the fine pass missed.
COARSE_FLOOR = 80.0
FINE_DPI, COARSE_DPI, MAX_EDGE_PX = 150, 36, 4000
#: How long one Tesseract call may take before the page counts as unread.
TESSERACT_TIMEOUT_S = 60
_USAGE = (
    "usage: python -m tranibor_api.knowledge.ocr.local"
    " (<pages> <languages> | --render <pages> | --version | --census) < a.pdf\n"
)
_VERSION = re.compile(r"tesseract\s+v?(\d+(?:\.\d+)*)")


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    confidence: float
    block: int
    paragraph: int
    line: int
    left: float
    top: float
    width: float
    height: float

    def overlaps(self, other: Word) -> bool:
        return not (
            self.left + self.width <= other.left
            or other.left + other.width <= self.left
            or self.top + self.height <= other.top
            or other.top + other.height <= self.top
        )


def parse_tsv(tsv: str, scale: float = 1.0) -> list[Word]:
    """The words of Tesseract's TSV output, their boxes divided by `scale` (to page points)."""
    words: list[Word] = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        try:
            words.append(
                Word(
                    text=text,
                    confidence=float(row["conf"]),
                    block=int(row["block_num"]),
                    paragraph=int(row["par_num"]),
                    line=int(row["line_num"]),
                    left=float(row["left"]) / scale,
                    top=float(row["top"]) / scale,
                    width=float(row["width"]) / scale,
                    height=float(row["height"]) / scale,
                )
            )
        except (KeyError, ValueError):
            continue
    return words


def _lines(words: list[Word]) -> list[tuple[tuple[int, int], float, list[Word]]]:
    """Words grouped by (block, paragraph, line), in Tesseract's order: ((block, paragraph), top, words)."""
    grouped: dict[tuple[int, int, int], list[Word]] = {}
    for word in words:
        grouped.setdefault((word.block, word.paragraph, word.line), []).append(word)
    return [((b, p), min(w.top for w in ws), ws) for (b, p, _), ws in grouped.items()]


def _letters(word: Word) -> int:
    return sum(ch.isalnum() for ch in word.text)


def _junk(words: list[Word]) -> bool:
    """Fragments, not words: what the fine pass makes of a glyph too large for it (`C | | | a`)."""
    return bool(words) and sum(_letters(w) for w in words) / len(words) < 2.5


def page_text(fine: list[Word], coarse: list[Word]) -> tuple[str, float | None, int]:
    """The page's text, the mean confidence of every word the fine pass saw (`None` when it saw none), and
    how many words the text holds."""
    seen = [w for w in fine if _letters(w)]
    confidence = sum(w.confidence for w in seen) / len(seen) if seen else None
    kept = [w for w in seen if w.confidence >= WORD_FLOOR]
    added: list[tuple[tuple[int, int], float, list[Word]]] = []
    for key, top, ws in _lines([w for w in coarse if w.confidence >= COARSE_FLOOR and _letters(w)]):
        under = [k for k in kept if any(c.overlaps(k) for c in ws)]
        # A coarse line replaces what the fine pass made of the same place only when that is fragments.
        if not under or _junk(under):
            kept = [k for k in kept if k not in under]
            added.append((key, top, ws))
    ordered: list[tuple[tuple[int, int], list[Word]]] = []
    pending = sorted(added, key=lambda line: line[1])
    for key, top, ws in _lines(kept):
        while pending and pending[0][1] < top:
            ckey, _, cws = pending.pop(0)
            ordered.append(((-1, ckey[0] * 1000 + ckey[1]), cws))
        ordered.append((key, ws))
    ordered.extend(((-1, k[0] * 1000 + k[1]), ws) for k, _, ws in pending)
    out: list[str] = []
    previous: tuple[int, int] | None = None
    for key, ws in ordered:
        if previous is not None and key != previous:
            out.append("")
        out.append(" ".join(w.text for w in ws))
        previous = key
    return "\n".join(out).strip(), confidence, sum(len(ws) for _, ws in ordered)


def _binary() -> str:
    found = shutil.which("tesseract")
    if found is None:
        raise RuntimeError("the local OCR model needs the `tesseract` binary, which this image does not hold")
    return found


def tesseract_version() -> str:
    found = subprocess.run(  # noqa: S603 - a fixed argv
        [_binary(), "--version"], capture_output=True, text=True, timeout=30, check=False
    )
    match = _VERSION.search(found.stdout + found.stderr)
    return match.group(1) if match else "unknown"


def _tesseract(png: bytes, languages: str) -> str:
    done = subprocess.run(  # noqa: S603 - the languages are checked by `main`
        [_binary(), "stdin", "stdout", "-l", languages, "--psm", "3", "tsv"],
        input=png,
        capture_output=True,
        timeout=TESSERACT_TIMEOUT_S,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[:500] or "tesseract failed")
    return done.stdout.decode("utf-8", "replace")


def _png(page: object, scale: float) -> bytes:
    image = page.render(scale=scale).to_pil().convert("L")  # type: ignore[attr-defined]
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _unread(number: int, why: str, *, transient: bool = False) -> dict[str, object]:
    return {"page": number, "text": "", "confidence": None, "words": 0, "error": why, "transient": transient}


def read(data: bytes, pages: list[int], languages: str) -> dict[str, object]:
    """Reads `pages` of the PDF `data`; a page that cannot be read says why instead of failing the others."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    out: list[dict[str, object]] = []
    try:
        for number in pages:
            if not 1 <= number <= len(document):
                out.append(_unread(number, "no such page"))
                continue
            page = document[number - 1]
            try:
                width, height = page.get_size()
                fine_scale = min(FINE_DPI / 72, MAX_EDGE_PX / max(width, height, 1))
                coarse_scale = COARSE_DPI / 72
                fine = parse_tsv(_tesseract(_png(page, fine_scale), languages), fine_scale)
                coarse = parse_tsv(_tesseract(_png(page, coarse_scale), languages), coarse_scale)
                text, confidence, words = page_text(fine, coarse)
                entry: dict[str, object] = {"page": number, "confidence": confidence, "words": words}
                if confidence is not None and confidence < PAGE_FLOOR:
                    entry.update(text="", error=f"read with a mean confidence of {confidence:.0f} out of 100")
                else:
                    entry["text"] = text
                out.append(entry)
            except Exception as exc:  # one page's failure is that page's, and the next conversion tries again
                out.append(_unread(number, str(exc)[:300], transient=True))
            finally:
                page.close()
    finally:
        document.close()
    return {"version": tesseract_version(), "pages": out}


#: A page sent to a vision model: its long edge, in pixels (more costs tokens and reads no better).
RENDER_EDGE_PX = 1568


def render(data: bytes, pages: list[int]) -> dict[str, object]:
    """The pages of `data` as grayscale PNG images in base64, the long edge `RENDER_EDGE_PX` at most."""
    import base64

    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    out: list[dict[str, object]] = []
    try:
        for number in pages:
            if not 1 <= number <= len(document):
                out.append({"page": number, "error": "no such page"})
                continue
            page = document[number - 1]
            try:
                width, height = page.get_size()
                scale = min(FINE_DPI / 72, RENDER_EDGE_PX / max(width, height, 1))
                out.append({"page": number, "png": base64.b64encode(_png(page, scale)).decode("ascii")})
            except Exception as exc:  # one page's failure is that page's
                out.append({"page": number, "error": str(exc)[:300]})
            finally:
                page.close()
    finally:
        document.close()
    return {"pages": out}


def main(argv: list[str]) -> int:
    pages_ok = len(argv) == 3 and re.fullmatch(r"\d+(,\d+)*", argv[2 if argv[1] == "--render" else 1])
    readable = pages_ok and (argv[1] == "--render" or re.fullmatch(r"[a-z_]+(\+[a-z_]+)*", argv[2]))
    if argv[1:] not in (["--version"], ["--census"]) and not readable:
        sys.stderr.write(_USAGE)
        return 2
    try:
        if argv[1] == "--census":
            from ..pdf_pages import census

            found = census(sys.stdin.buffer.read())
            if found is None:
                raise ValueError("PDFium cannot open the file")
            sys.stdout.write(json.dumps({"total": found.total, "without_text": list(found.without_text)}))
            return 0
        if argv[1] == "--render":
            pages = [int(p) for p in argv[2].split(",")]
            sys.stdout.write(json.dumps(render(sys.stdin.buffer.read(), pages)))
            return 0
        if argv[1] == "--version":
            sys.stdout.write(json.dumps({"version": tesseract_version()}))
            return 0
        _binary()
        result = read(sys.stdin.buffer.read(), [int(p) for p in argv[1].split(",")], argv[2])
    except Exception as exc:  # no binary, or a PDF that cannot be opened
        sys.stderr.write(f"{type(exc).__name__}: {exc}"[:2000])
        return 1
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
