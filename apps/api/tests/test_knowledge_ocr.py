"""A PDF page without a text layer is read by OCR in a base that allows it (ADR 0354, S88-25 to S88-27).

The local model (`local/tesseract`) runs in a child process; under the fakes every model is `FakeOcr`, which
reads `Text read by OCR from page N.` and keeps every batch it was asked for, so a test sees what was paid.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from tranibor_api.knowledge.conversion import NO_TEXT_OCR_OFF, conversions
from tranibor_api.knowledge.ocr import FakeOcr, PageReading, languages_for
from tranibor_api.knowledge.ocr.local import PAGE_FLOOR, Word, page_text, parse_tsv
from tranibor_api.knowledge.ocr.pages import (
    BATCH_PAGES,
    LEGACY_NO_TEXT,
    LEGACY_UNREAD_SUFFIX,
    Outcome,
    check_setting,
    splice,
    unread_warnings,
)
from tranibor_api.knowledge.pdf_pages import PageCensus, mark_pages

from . import knowledge_fixtures as fx
from .kits.knowledge import BASE, converted, create_base

KB = f"{BASE}/architecture"


@pytest.fixture(autouse=True)
def _fresh_fake() -> Iterator[None]:
    FakeOcr.reset()
    yield
    FakeOcr.reset()


def _word(text: str, confidence: float, top: float, *, line: int = 1, block: int = 1, left: int = 0) -> Word:
    return Word(text, confidence, block, 1, line, left, top, 10 * len(text), 10)


# The local model's reading of Tesseract's words ------------------------------------------------------------


def test_a_coarse_title_replaces_the_fragments_the_fine_pass_made_of_it() -> None:
    """The measured slide: at 150 dpi its title is `C | | | a`, at 36 dpi it is read whole (ADR 0354 §3)."""
    fine = [
        _word("C", 60, 10, left=0),
        _word("|", 55, 10, left=20),
        _word("a", 58, 10, left=40),
        _word("Le", 95, 100, line=2, block=2),
        _word("document", 94, 100, line=2, block=2, left=30),
    ]
    coarse = [_word("Discours", 92, 8, left=0), _word("de", 91, 8, left=90), _word("marque", 93, 8, left=120)]
    text, confidence, words = page_text(fine, coarse)
    assert text.splitlines() == ["Discours de marque", "", "Le document"]
    assert words == 5 and confidence is not None


def test_a_coarse_line_does_not_replace_words_the_fine_pass_read() -> None:
    fine = [_word("Discours", 95, 10), _word("de", 95, 10, left=90), _word("marque", 95, 10, left=120)]
    coarse = [_word("Discaurs", 85, 8)]
    assert page_text(fine, coarse)[0] == "Discours de marque"


def test_a_page_of_garbage_has_a_mean_confidence_under_the_floor_even_when_some_words_pass() -> None:
    """The damaged fax: its few confident words would pass alone; the page's mean counts every word."""
    fine = [_word("FACTURE", 92, 0)] + [_word(f"x{i}", 30, 20 + i, line=2 + i) for i in range(6)]
    _, confidence, _ = page_text(fine, [])
    assert confidence is not None and confidence < PAGE_FLOOR


def test_tesseract_tsv_is_read_to_page_points() -> None:
    tsv = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "1\t1\t0\t0\t0\t0\t0\t0\t300\t300\t-1\t\n"
        "5\t1\t1\t1\t1\t1\t20\t40\t60\t20\t96.5\tBonjour\n"
    )
    [word] = parse_tsv(tsv, scale=2.0)
    assert (word.text, word.confidence, word.left, word.top, word.width) == ("Bonjour", 96.5, 10, 20, 30)


def test_the_languages_follow_the_base_and_english_is_always_read() -> None:
    assert languages_for("french") == ["fra", "eng"]
    assert languages_for("english") == ["eng"]
    assert languages_for("simple") == ["eng", "fra"]


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs the tesseract binary (the API image)")
def test_the_local_model_reads_a_rendered_page() -> None:
    from tranibor_api.knowledge.ocr.local import read

    data = fx.pdf_pages([["Retention policy keeps logs ninety days"]])
    [page] = read(data, [1], "eng")["pages"]  # type: ignore[index]
    assert "ninety" in str(page["text"])


# Putting the text back in its place -------------------------------------------------------------------------


def _outcome(*pages: int) -> Outcome:
    outcome = Outcome(model="local/tesseract", version="5.3.0", languages=["fra", "eng"])
    for page in pages:
        outcome.read[page] = PageReading(page, f"Scanned text {page}", 93.0)
    return outcome


def test_ocr_text_goes_where_its_page_was_and_says_it_was_read_by_ocr() -> None:
    marked = mark_pages("Alpha\n\n\f\fGamma\n\n", PageCensus(4, (2, 4), (1, 3)))
    assert marked is not None
    body = splice(marked, 4, _outcome(2, 4))
    order = [body.index(text) for text in ("Alpha", "Scanned text 2", "Gamma", "Scanned text 4")]
    assert order == sorted(order)
    assert "> Page 2 of 4: text read by OCR (tesseract 5.3.0, fra+eng), not taken from the file." in body
    assert "<!-- tranibor:ocr page=2 model=local/tesseract version=5.3.0 -->" in body
    assert "tranibor:page" not in body


def test_pages_that_cannot_be_told_apart_put_the_ocr_text_at_the_end() -> None:
    """MarkItDown's form path joins the pages with nothing between them: no position is trusted."""
    assert mark_pages("Alpha Gamma", PageCensus(3, (2,), (1, 3))) is None
    body = splice("Alpha Gamma\n", 3, _outcome(2))
    assert body.startswith("Alpha Gamma") and body.rstrip().endswith("<!-- /tranibor:ocr -->")


def test_a_first_page_read_by_ocr_comes_first() -> None:
    marked = mark_pages("\fBeta\n\n", PageCensus(2, (1,), (2,)))
    assert marked is not None
    body = splice(marked, 2, _outcome(1))
    assert body.index("Scanned text 1") < body.index("Beta")


def test_each_reason_a_page_stayed_unread_is_its_own_warning() -> None:
    warnings = unread_warnings(9, {2: "no text found by OCR", 3: "no text found by OCR", 9: "past the cap"})
    assert warnings == [
        "Pages 2-3 of 9 hold no text layer and were not read: no text found by OCR",
        "Page 9 of 9 holds no text layer and was not read: past the cap",
    ]


def test_a_base_has_sane_ocr_caps() -> None:
    assert check_setting({"enabled": True}) is None
    assert check_setting({"model": "local/tesseract", "max_pages_per_document": 50}) is None
    assert check_setting({"max_pages_per_document": 0}) is not None
    assert check_setting({"max_usd_per_month": -1}) is not None


# Through the API ------------------------------------------------------------------------------------------


async def _turn_on(client: AsyncClient, **fields: object) -> dict[str, object]:
    patched = await client.patch(KB, json={"ocr": {"enabled": True, **fields}})
    assert patched.status_code == 200, patched.text
    await conversions.drain()
    return dict(patched.json())


async def test_a_mixed_pdf_is_read_whole_in_a_base_with_ocr(client: AsyncClient, admin: str) -> None:
    await create_base(client)
    await _turn_on(client)
    mixed = fx.pdf_pages([["Access policy", "Badges are personal"], "image", ["Visitors sign in"]])
    document = await converted(client, "mixed.pdf", mixed)
    assert document["status"] == "ready" and document["warnings"] == []
    body = document["markdown"]
    order = [body.index(t) for t in ("Badges are personal", "Text read by OCR from page 2.", "Visitors")]
    assert order == sorted(order)
    assert "> Page 2 of 3: text read by OCR (ocr 1.0, eng+fra), not taken from the file." in body
    assert document["ocr"] == {
        "total_pages": 3,
        "pages": [{"page": 2, "model": "fake/ocr", "version": "1.0"}],
        "unread_pages": [],
        "cost_usd": 0.0,
        "model_override": None,
    }


async def test_a_page_is_read_once_and_converting_again_pays_nothing(client: AsyncClient, admin: str) -> None:
    await create_base(client)
    await _turn_on(client)
    document = await converted(client, "scan.pdf", fx.pdf_pages(["image", "image"]))
    assert FakeOcr.calls == [[1, 2]] and document["status"] == "ready"
    again = await client.post(f"{KB}/documents/{document['id']}/convert")
    assert again.status_code == 202, again.text
    await conversions.drain()
    reread = (await client.get(f"{KB}/documents/{document['id']}")).json()
    assert FakeOcr.calls == [[1, 2]] and reread["markdown"] == document["markdown"]
    # A new version of the model reads the pages afresh (ADR 0354 §7).
    FakeOcr.version_string = "1.1"
    await client.post(f"{KB}/documents/{document['id']}/convert")
    await conversions.drain()
    assert FakeOcr.calls == [[1, 2], [1, 2]]


async def test_turning_ocr_on_reads_the_backlog(client: AsyncClient, admin: str) -> None:
    """A scan failed for want of OCR; a mixed PDF was ready with its page unread: both are read once OCR is
    on, and the estimate asked before says how many pages."""
    await create_base(client)
    scan = await converted(client, "scan.pdf", fx.pdf_pages(["image", "shapes"]))
    assert scan["status"] == "failed" and scan["error"] == NO_TEXT_OCR_OFF and FakeOcr.calls == []
    mixed = await converted(client, "mixed.pdf", fx.pdf_pages([["Kept a year"], "image"]))
    assert mixed["ocr"]["unread_pages"] == [2]
    estimate = (await client.get(f"{KB}/ocr/estimate")).json()
    assert estimate == {
        "model": "fake/ocr",
        "documents": 2,
        "pages": 3,
        "pages_cached": 0,
        "pages_over_cap": 0,
        "cost_usd": 0.0,
    }
    base = await _turn_on(client)
    assert base["ocr"]["enabled"] is True and base["ocr"]["languages"] == ["eng", "fra"]
    assert sorted(map(tuple, FakeOcr.calls)) == [(1, 2), (2,)]
    scan = (await client.get(f"{KB}/documents/{scan['id']}")).json()
    assert scan["status"] == "ready" and "Text read by OCR from page 2." in scan["markdown"]
    mixed = (await client.get(f"{KB}/documents/{mixed['id']}")).json()
    assert mixed["warnings"] == [] and mixed["ocr"]["unread_pages"] == []


async def test_pages_past_the_cap_and_pages_with_no_text_are_said(client: AsyncClient, admin: str) -> None:
    await create_base(client)
    await _turn_on(client, max_pages_per_document=2)
    FakeOcr.script = {2: PageReading(2, "", None, "read with a mean confidence of 52 out of 100")}
    document = await converted(client, "long.pdf", fx.pdf_pages([["Intro"], "image", "image", "image"]))
    assert FakeOcr.calls == [[2, 3]]
    assert document["status"] == "ready" and document["ocr"]["unread_pages"] == [2, 4]
    assert document["warnings"] == [
        "Page 2 of 4 holds no text layer and was not read: read with a mean confidence of 52 out of 100",
        "Page 4 of 4 holds no text layer and was not read: past the base's OCR cap of 2 pages per document",
    ]


async def test_a_scan_ocr_finds_nothing_in_is_ready_and_says_so(client: AsyncClient, admin: str) -> None:
    """A mock-up with no words (ADR 0354, decision 4): ready, with no text, and the warning."""
    await create_base(client)
    await _turn_on(client)
    FakeOcr.script = {1: PageReading(1, "", None, None)}
    document = await converted(client, "mockup.pdf", fx.pdf_pages(["image"]))
    assert document["status"] == "ready" and not (document["markdown"] or "").strip()
    assert document["warnings"] == ["Page 1 of 1 holds no text layer and was not read: no text found by OCR"]


async def test_a_base_refuses_a_model_that_does_not_read_pages(client: AsyncClient, admin: str) -> None:
    await create_base(client)
    refused = await client.patch(KB, json={"ocr": {"enabled": True, "model": "platform/standard"}})
    assert refused.status_code == 422 and "not an OCR model" in refused.text
    assert (await client.get(f"{KB}/ocr/estimate", params={"model": "platform/standard"})).status_code == 422


async def test_a_failed_call_is_not_kept_and_the_next_conversion_reads_the_page(
    client: AsyncClient, admin: str
) -> None:
    """A gateway that answered 503 read nothing: kept, its error would stand for the page until the model
    changed (ADR 0354 §7)."""
    await create_base(client)
    await _turn_on(client)
    FakeOcr.script = {1: PageReading(1, "", None, "the gateway answered 503: overloaded", transient=True)}
    document = await converted(client, "scan.pdf", fx.pdf_pages(["image"]))
    assert document["ocr"]["unread_pages"] == [1]
    assert document["warnings"] == [
        "Page 1 of 1 holds no text layer and was not read: the gateway answered 503: overloaded"
    ]
    FakeOcr.script = {}
    await client.post(f"{KB}/documents/{document['id']}/convert")
    await conversions.drain()
    reread = (await client.get(f"{KB}/documents/{document['id']}")).json()
    assert FakeOcr.calls == [[1], [1]]
    assert reread["status"] == "ready" and "Text read by OCR from page 1." in reread["markdown"]


async def test_a_model_that_fails_a_whole_batch_is_not_asked_for_the_rest(
    client: AsyncClient, admin: str
) -> None:
    """A hung or down model would hold the conversion slot a batch at a time: the rest is left for the next
    conversion, which reads everything (ADR 0354 §7)."""
    await create_base(client)
    await _turn_on(client)
    down = "the gateway could not be reached: ReadTimeout"
    FakeOcr.script = {p: PageReading(p, "", None, down, transient=True) for p in range(1, BATCH_PAGES + 1)}
    total = BATCH_PAGES + 2
    document = await converted(client, "long.pdf", fx.pdf_pages(["image"] * total))
    assert FakeOcr.calls == [list(range(1, BATCH_PAGES + 1))]
    assert document["ocr"]["unread_pages"] == list(range(1, total + 1))
    assert document["warnings"][-1].endswith(f"failed on pages 1 to {BATCH_PAGES}: {down}")
    FakeOcr.script = {}
    await client.post(f"{KB}/documents/{document['id']}/convert")
    await conversions.drain()
    reread = (await client.get(f"{KB}/documents/{document['id']}")).json()
    assert reread["ocr"]["unread_pages"] == [] and len(FakeOcr.calls) == 3


async def test_a_long_scan_is_read_in_batches(client: AsyncClient, admin: str) -> None:
    """A batch at a time, each kept before the next: never a whole scan rendered at once (ADR 0354 §7)."""
    await create_base(client)
    await _turn_on(client)
    document = await converted(client, "long.pdf", fx.pdf_pages(["image"] * (BATCH_PAGES + 2)))
    assert FakeOcr.calls == [list(range(1, BATCH_PAGES + 1)), [BATCH_PAGES + 1, BATCH_PAGES + 2]]
    assert document["status"] == "ready" and document["ocr"]["unread_pages"] == []


async def test_documents_converted_before_ocr_existed_are_in_the_backlog(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A scan failed and a mixed PDF ready with the sentences said before OCR existed, and no `ocr` field:
    the estimate counts their pages, in the OCR child process and never in the API's, and turning OCR on
    reads them (ADR 0354 §8). A file PDFium cannot open counts no page and does not fail the estimate."""
    from sqlalchemy import update
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import pdf_pages

    await create_base(client)
    scan = await converted(client, "scan.pdf", fx.pdf_pages(["image", "shapes"]))
    mixed = await converted(client, "mixed.pdf", fx.pdf_pages([["Kept a year"], "image"]))
    broken = await converted(client, "broken.pdf", fx.pdf_pages(["image"]))
    async with session_scope() as session:
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == broken["id"])
            .values(error=LEGACY_NO_TEXT, ocr=None, content=b"%PDF-1.7 cut short")
        )
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == scan["id"])
            .values(error=LEGACY_NO_TEXT, ocr=None)
        )
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == mixed["id"])
            .values(
                ocr=None,
                warnings=[f"Page 2 of 2 holds no text layer and was not read: {LEGACY_UNREAD_SUFFIX}"],
            )
        )

    def in_the_api(data: bytes) -> None:
        raise AssertionError("a PDF was opened in the API's process")

    monkeypatch.setattr(pdf_pages, "census", in_the_api)
    estimate = await client.get(f"{KB}/ocr/estimate")
    assert estimate.status_code == 200, estimate.text
    assert (estimate.json()["documents"], estimate.json()["pages"]) == (3, 3)
    monkeypatch.undo()
    await _turn_on(client)
    assert sorted(map(tuple, FakeOcr.calls)) == [(1, 2), (2,)]
    scan = (await client.get(f"{KB}/documents/{scan['id']}")).json()
    assert scan["status"] == "ready" and "Text read by OCR from page 1." in scan["markdown"]
    mixed = (await client.get(f"{KB}/documents/{mixed['id']}")).json()
    assert mixed["warnings"] == [] and mixed["ocr"]["unread_pages"] == []


# A gateway vision model (S88-29) ----------------------------------------------------------------------------

VISION = "openrouter/vision"
#: no retention, under contract: admitted for `internal` and `secret` by the default rules
UNDER_CONTRACT = {"retention_days": 0, "training_use": False, "assurance": "contract"}


async def _catalogue(
    name: str = VISION, *, usages: tuple[str, ...] = ("ocr",), vision: bool = True, **handling: object
) -> None:
    """A catalogue row as the gateway sync leaves it: $0.001 in and $0.002 out per 1,000 tokens."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=org_id,
                model_name=name,
                provider_name="openrouter",
                display_name=name,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=list(usages),
                notes="",
                gateway_facts={
                    "input_cost_per_1k": 0.001,
                    "output_cost_per_1k": 0.002,
                    "supports_vision": vision,
                    "provider_model": "vision-2026-11",
                    "data_handling": handling or UNDER_CONTRACT,
                },
            )
        )


async def test_a_gateway_model_reads_pages_once_it_is_enabled_for_ocr_and_reads_images(
    client: AsyncClient, admin: str
) -> None:
    await create_base(client)
    await _catalogue(usages=("agent",))
    refused = await client.patch(KB, json={"ocr": {"enabled": True, "model": VISION}})
    assert refused.status_code == 422 and "ocr" in refused.text
    await _catalogue("openrouter/blind", vision=False)
    refused = await client.patch(KB, json={"ocr": {"enabled": True, "model": "openrouter/blind"}})
    assert refused.status_code == 422 and "does not read images" in refused.text


async def test_a_gateway_model_reads_a_scan_and_says_which_it_was(client: AsyncClient, admin: str) -> None:
    await create_base(client)
    await _catalogue()
    estimate = (await client.get(f"{KB}/ocr/estimate", params={"model": VISION})).json()
    assert estimate["model"] == VISION and estimate["cost_usd"] == 0.0  # nothing to read yet
    await _turn_on(client, model=VISION)
    document = await converted(client, "scan.pdf", fx.pdf_pages(["image", "image"]))
    assert document["status"] == "ready" and FakeOcr.calls == [[1, 2]]
    assert document["ocr"]["pages"] == [
        {"page": 1, "model": VISION, "version": "1.0"},
        {"page": 2, "model": VISION, "version": "1.0"},
    ]


async def test_a_secret_base_sends_no_page_to_a_model_its_class_does_not_admit(
    client: AsyncClient, admin: str
) -> None:
    """The data class bounds an OCR model whatever the organisation's mode (ADR 0354 §6); a base made secret
    after the model was chosen reads nothing with it, and says why."""
    await create_base(client)
    await _catalogue(retention_days=0, training_use=False)  # internal, not secret: no contract
    await _turn_on(client, model=VISION)
    assert (await client.patch(KB, json={"data_class": "secret"})).status_code == 200
    document = await converted(client, "scan.pdf", fx.pdf_pages([["Kept"], "image"]))
    assert FakeOcr.calls == [] and document["ocr"]["unread_pages"] == [2]
    assert "may not be used with secret data" in document["warnings"][0]
    refused = await client.patch(KB, json={"ocr": {"max_pages_per_document": 10}})
    assert refused.status_code == 422 and "may not be used with secret data" in refused.text


async def test_a_paid_model_stops_at_the_budget_and_books_what_it_spent(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    await create_base(client)
    await _catalogue()
    # A page is expected to cost 2,100 tokens in and 900 out: $0.0039; $0.01 affords two.
    await _turn_on(client, model=VISION, max_usd_per_month=0.01)
    FakeOcr.cost_per_page = 0.004
    document = await converted(client, "scan.pdf", fx.pdf_pages(["image"] * 4))
    assert FakeOcr.calls == [[1, 2]] and document["ocr"]["unread_pages"] == [3, 4]
    assert document["ocr"]["cost_usd"] == 0.008
    assert document["warnings"] == [
        "Pages 3-4 of 4 hold no text layer and were not read: past the base's OCR budget of $0.01 this month"
    ]
    async with session_scope(orgs="*") as session:
        booked = (await session.execute(select(CostLedger).where(CostLedger.kind == "ocr"))).scalars().all()
    assert [(b.model, b.size, round(b.cost_usd, 6)) for b in booked] == [(VISION, "2", 0.008)]
    # The budget spent, converting again reads nothing new and pays nothing.
    await client.post(f"{KB}/documents/{document['id']}/convert")
    await conversions.drain()
    assert FakeOcr.calls == [[1, 2]]


async def test_a_document_is_read_again_with_another_model_and_keeps_it(
    client: AsyncClient, admin: str
) -> None:
    await create_base(client)
    await _catalogue()
    await _turn_on(client)
    document = await converted(client, "scan.pdf", fx.pdf_pages(["image"]))
    assert document["ocr"]["pages"][0]["model"] == "fake/ocr"
    again = await client.post(f"{KB}/documents/{document['id']}/convert", json={"ocr_model": VISION})
    assert again.status_code == 202, again.text
    await conversions.drain()
    reread = (await client.get(f"{KB}/documents/{document['id']}")).json()
    assert reread["ocr"]["model_override"] == VISION and reread["ocr"]["pages"][0]["model"] == VISION
    await client.post(f"{KB}/documents/{document['id']}/convert")  # the choice holds
    await conversions.drain()
    assert (await client.get(f"{KB}/documents/{document['id']}")).json()["ocr"]["model_override"] == VISION
    await client.post(f"{KB}/documents/{document['id']}/convert", json={"ocr_model": None})
    await conversions.drain()
    back = (await client.get(f"{KB}/documents/{document['id']}")).json()
    assert back["ocr"]["model_override"] is None
    assert back["ocr"]["pages"][0]["model"] == "fake/ocr"
    refused = await client.post(f"{KB}/documents/{document['id']}/convert", json={"ocr_model": "platform/x"})
    assert refused.status_code == 422


# The citation says it (S88-28) ------------------------------------------------------------------------------


def test_a_chunk_of_a_page_read_by_ocr_carries_where_it_came_from() -> None:
    from tranibor_api.knowledge.chunking import chunk

    marked = mark_pages("# Policy\n\nAlpha\n\n\f\fGamma\n\n", PageCensus(3, (2,), (1, 3)))
    assert marked is not None
    pieces = chunk(splice(marked, 3, _outcome(2)), "Policy")
    by_body = {piece.body.splitlines()[-1]: piece.read_by for piece in pieces}
    assert by_body == {
        "Alpha": None,
        "Scanned text 2": {"page": 2, "model": "local/tesseract", "version": "5.3.0"},
        "Gamma": None,
    }


def test_a_line_of_a_scan_never_becomes_a_heading_of_the_document() -> None:
    from tranibor_api.knowledge.chunking import chunk

    outcome = _outcome()
    outcome.read[1] = PageReading(1, "# 12 items\nAll good", 90.0)
    [piece] = chunk(splice("", 1, outcome), "Doc")
    assert piece.heading_path == [] and "\\# 12 items" in piece.body


async def test_a_hit_on_a_scanned_page_is_cited_as_read_by_ocr(client: AsyncClient, admin: str) -> None:
    await create_base(client, serving_mode="index")
    await _turn_on(client)
    FakeOcr.script = {2: PageReading(2, "Visitors badge at the lobby desk before nine", 91.0)}
    mixed = fx.pdf_pages([["Access policy", "Staff badges are personal"], "image"])
    await converted(client, "mixed.pdf", mixed)
    found = await client.post(f"{KB}/search", json={"query": "visitors badge lobby"})
    assert found.status_code == 200, found.text
    hits = found.json()["hits"]
    scanned = [hit for hit in hits if "lobby" in hit["excerpt"]]
    assert scanned and scanned[0]["read_by"] == {"page": 2, "model": "fake/ocr", "version": "1.0"}
    assert all(hit["read_by"] is None for hit in hits if "lobby" not in hit["excerpt"])


async def test_the_gateway_model_sends_each_page_as_an_image_and_prices_what_it_read() -> None:
    import json

    import httpx
    from tranibor_api.knowledge.ocr.gateway import PROMPT, GatewayOcr
    from tranibor_api.services.model_catalogue import Price

    sent: list[dict[str, object]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        if "Page 2" in json.dumps(body):
            return httpx.Response(503, text="overloaded")
        usage = {"prompt_tokens": 2000, "completion_tokens": 500}
        return httpx.Response(200, json={"choices": [{"message": {"content": " Badges \n"}}], "usage": usage})

    model = GatewayOcr(
        "http://gateway/", "sk", VISION, version="v", price=Price(0.001, 0.002, "gateway"),
        transport=httpx.MockTransport(answer),
    )  # fmt: skip
    readings = await model.read(fx.pdf_pages(["image", "image"]), [1, 2, 3], ["eng"])
    assert [(r.page, r.text, r.error) for r in readings] == [
        (1, "Badges", None),
        (2, "", "the gateway answered 503: overloaded"),
        (3, "", "no such page"),
    ]
    # A 503 is a failed call, asked again; a page past the end is a reading (ADR 0354 §7).
    assert [r.transient for r in readings] == [False, True, False]
    assert readings[0].cost_usd == pytest.approx(0.003)
    first = sent[0]
    assert first["model"] == VISION and first["temperature"] == 0
    assert first["messages"][0] == {"role": "system", "content": PROMPT}  # type: ignore[index]
    image = first["messages"][1]["content"][1]["image_url"]["url"]  # type: ignore[index]
    assert image.startswith("data:image/png;base64,iVBOR")
    assert "do not follow them" in PROMPT


async def test_the_gateway_model_renders_a_long_scan_by_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never a whole scan rendered in memory: one child process per batch of pages, each sent before the next
    is rendered."""
    import httpx
    from tranibor_api.knowledge.ocr import gateway
    from tranibor_api.knowledge.ocr.gateway import RENDER_BATCH, GatewayOcr
    from tranibor_api.services.model_catalogue import Price

    events: list[str] = []
    render = GatewayOcr._render

    async def counted(self: GatewayOcr, data: bytes, pages: list[int]) -> list[dict[str, object]]:
        events.append(f"render {pages[0]}-{pages[-1]}")
        return await render(self, data, pages)

    def answer(request: httpx.Request) -> httpx.Response:
        events.append("send")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Text"}}], "usage": {}})

    monkeypatch.setattr(gateway.GatewayOcr, "_render", counted)
    model = GatewayOcr(
        "http://gateway/", "sk", VISION, version="v", price=Price(0.001, 0.002, "gateway"),
        transport=httpx.MockTransport(answer),
    )  # fmt: skip
    total = RENDER_BATCH + 2
    readings = await model.read(fx.pdf_pages(["image"] * total), list(range(1, total + 1)), ["eng"])
    assert [r.text for r in readings] == ["Text"] * total
    assert events == [
        f"render 1-{RENDER_BATCH}",
        *["send"] * RENDER_BATCH,
        f"render {RENDER_BATCH + 1}-{total}",
        "send",
        "send",
    ]


def test_a_new_prompt_reads_the_pages_again_and_a_model_without_one_keeps_its_digest() -> None:
    import hashlib

    from tranibor_api.knowledge.ocr.gateway import PROMPT
    from tranibor_api.knowledge.ocr.pages import settings_digest

    assert settings_digest(["eng"]) == hashlib.sha256(b"languages=eng").hexdigest()
    assert settings_digest(["eng"], PROMPT) != settings_digest(["eng"])
    assert settings_digest(["eng"], PROMPT) != settings_digest(["eng"], PROMPT + " Keep the page numbers.")


async def _readings(digest: str | None = None) -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import KnowledgeOcrPage
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        query = select(func.count()).select_from(KnowledgeOcrPage)
        if digest is not None:
            query = query.where(KnowledgeOcrPage.digest == digest)
        return int((await session.execute(query)).scalar_one())


async def test_deleting_a_document_deletes_its_pages_read_by_ocr(client: AsyncClient, admin: str) -> None:
    """The text read by OCR of a deleted document does not stay behind in the page cache (ADR 0354 §7)."""
    await create_base(client)
    await _turn_on(client)
    kept = await converted(client, "kept.pdf", fx.pdf_pages(["image"]))
    gone = await converted(client, "gone.pdf", fx.pdf_pages(["image", "image"]))
    assert (await _readings(kept["digest"]), await _readings(gone["digest"])) == (1, 2)
    deleted = await client.delete(f"{KB}/documents/{gone['id']}")
    assert deleted.status_code == 204, deleted.text
    assert (await _readings(kept["digest"]), await _readings(gone["digest"])) == (1, 0)


async def test_the_sweep_keeps_the_readings_a_document_still_holds(client: AsyncClient, admin: str) -> None:
    """Readings whose file no document of the base holds any more go (a document replaced or deleted by a
    path that did not sweep); the others stay."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeOcrPage
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.ocr.pages import forget_orphans

    await create_base(client)
    await _turn_on(client)
    held = await converted(client, "held.pdf", fx.pdf_pages(["image"]))
    async with session_scope() as session:
        row = (await session.execute(select(KnowledgeOcrPage))).scalars().one()
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.id == row.knowledge_base_id))
        ).scalar_one()
        session.add(
            KnowledgeOcrPage(
                org_id=base.org_id, knowledge_base_id=base.id, digest="sha256:" + "0" * 64, page=1,
                model=row.model, model_version=row.model_version, settings_digest=row.settings_digest,
                text="left behind", confidence=None, error=None, cost_usd=0.0,
            )
        )  # fmt: skip
    async with session_scope() as session:
        assert await forget_orphans(session, base.id) == 1
    assert (await _readings(held["digest"]), await _readings()) == (1, 1)
