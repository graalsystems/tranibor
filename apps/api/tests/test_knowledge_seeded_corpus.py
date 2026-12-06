"""The seeded knowledge corpus (S88-04, ADR 0246 §11): its labels cannot drift from its text, it holds what
it says it holds, its near duplicates are near and nothing else is, and the fake judge answers from it."""

from __future__ import annotations

import itertools
import re
import shutil
from pathlib import Path

import pytest
from tranibor_testkit.knowledge_seeded import (
    CORPUS,
    PLANTED_KINDS,
    SeededCorpus,
    SeededJudge,
    jaccard,
    load,
    occurs,
    shingles,
)


@pytest.fixture(scope="module")
def corpus() -> SeededCorpus:
    return load()


def drifted(corpus: SeededCorpus) -> list[str]:
    """Each labelled side whose sentence does not occur exactly once, verbatim, in its document."""
    found = []
    for pair in corpus.pairs:
        for side in (pair.a, pair.b):
            document = corpus.documents.get(side.file)
            if document is None or document.text.count(side.sentence) != 1:
                found.append(f"{pair.id}: {side.file}: {side.sentence}")
    return found


def test_every_labelled_sentence_occurs_verbatim_in_its_document(corpus: SeededCorpus) -> None:
    assert drifted(corpus) == []


def test_a_sentence_edited_in_a_document_is_caught(tmp_path: Path) -> None:
    """The guard above on a copy of the corpus with one word of one labelled sentence changed."""
    copy = tmp_path / "corpus"
    shutil.copytree(CORPUS, copy)
    backup = copy / "backup-policy.md"
    text = backup.read_text(encoding="utf-8")
    assert "Daily backups are retained for 30 days." in text
    backup.write_text(text.replace("retained for 30 days.", "retained for 31 days."), encoding="utf-8")

    found = drifted(load(copy))

    assert found == ["figure-backup-retention: backup-policy.md: Daily backups are retained for 30 days."]


def test_the_documents_are_the_files_and_about_half_are_french(corpus: SeededCorpus) -> None:
    on_disk = {path.name for path in CORPUS.glob("*.md")}
    assert set(corpus.documents) == on_disk
    assert len(on_disk) == 30
    french = [name for name, document in corpus.documents.items() if document.lang == "fr"]
    assert 12 <= len(french) <= 18
    assert all(document.title for document in corpus.documents.values())


def test_counts_per_kind_are_as_stated(corpus: SeededCorpus) -> None:
    assert {kind: len(corpus.of_kind(kind)) for kind in PLANTED_KINDS} == dict.fromkeys(PLANTED_KINDS, 4)
    assert len(corpus.contradictions) == 20
    assert len(corpus.traps) == 10
    assert {pair.trap for pair in corpus.traps} == {"environment", "exception", "homonym"}
    assert all(pair.why for pair in corpus.traps)
    assert len(corpus.near_duplicates) == 3
    duplicated = {name for pair in corpus.near_duplicates for name in (pair.a, pair.b)}
    assert len(duplicated) == 6
    ids = [pair.id for pair in corpus.pairs] + [pair.id for pair in corpus.near_duplicates]
    assert len(ids) == len(set(ids))


def test_each_pair_spans_two_documents_of_the_corpus(corpus: SeededCorpus) -> None:
    for pair in corpus.pairs:
        assert pair.a.file != pair.b.file, pair.id
        assert {pair.a.file, pair.b.file} <= set(corpus.documents), pair.id


def test_each_side_of_a_version_pair_is_dated_or_versioned(corpus: SeededCorpus) -> None:
    marked = re.compile(r"\b(?:Version|version)\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b")
    for pair in corpus.of_kind("version"):
        for side in (pair.a, pair.b):
            header = corpus.documents[side.file].text.split("\n## ", 1)[0]
            assert marked.search(header), (pair.id, side.file)


def test_near_duplicates_are_near_and_no_other_pair_comes_close(corpus: SeededCorpus) -> None:
    signatures = {name: shingles(document.text) for name, document in corpus.documents.items()}
    duplicates = {frozenset((pair.a, pair.b)) for pair in corpus.near_duplicates}
    for pair in corpus.near_duplicates:
        assert jaccard(signatures[pair.a], signatures[pair.b]) >= 0.8, pair.id
        assert corpus.documents[pair.a].text != corpus.documents[pair.b].text, pair.id
    for first, second in itertools.combinations(sorted(signatures), 2):
        if frozenset((first, second)) not in duplicates:
            assert jaccard(signatures[first], signatures[second]) < 0.5, (first, second)


def test_no_labelled_sentence_sits_in_a_near_duplicate(corpus: SeededCorpus) -> None:
    """A planted sentence copied into a near duplicate would plant a conflict the labels do not name."""
    duplicated = {name for pair in corpus.near_duplicates for name in (pair.a, pair.b)}
    for pair in corpus.pairs:
        for side in (pair.a, pair.b):
            assert side.file not in duplicated, pair.id
            for name in duplicated:
                assert side.sentence not in corpus.documents[name].text, (pair.id, name)


def test_the_text_leaves_out_the_language_escape_and_the_raw_file_keeps_it(corpus: SeededCorpus) -> None:
    french = corpus.documents["fr-personal-data.md"]
    assert "lang: fr-ok" in french.raw
    assert "lang: fr-ok" not in french.text
    assert french.title == "Protection des données personnelles"  # lang: fr-ok
    assert corpus.documents["backup-policy.md"].text == corpus.documents["backup-policy.md"].raw


def test_shingles_and_jaccard() -> None:
    assert shingles("One two three four") == frozenset()
    assert shingles("One two three four five six") == {
        ("one", "two", "three", "four", "five"),
        ("two", "three", "four", "five", "six"),
    }
    assert jaccard({1, 2}, {2, 3}) == pytest.approx(1 / 3)
    assert jaccard(set(), set()) == 0.0


# ───────────────────────────────────────── the fake judge ─────────────────────────────────────────


def test_the_judge_finds_a_planted_contradiction_with_its_quotes_in_passage_order(
    corpus: SeededCorpus,
) -> None:
    judge = SeededJudge(corpus)
    backup = corpus.documents["backup-policy.md"].text
    retention = corpus.documents["data-retention.md"].text

    verdict = judge.judge(backup, retention)
    assert verdict.verdict == "contradiction"
    assert verdict.quote_a == "Daily backups are retained for 30 days."
    assert verdict.quote_b == "Daily backups are retained for 1 year before they are deleted."
    assert verdict.subject == "how long daily backups are retained"
    assert verdict.why

    swapped = judge.judge(retention, backup)
    assert (swapped.quote_a, swapped.quote_b) == (verdict.quote_b, verdict.quote_a)
    assert judge.calls == [(backup, retention), (retention, backup)]


def test_the_judge_answers_every_planted_pair_and_every_trap(corpus: SeededCorpus) -> None:
    judge = SeededJudge(corpus)
    for pair in corpus.pairs:
        verdict = judge.judge(f"Intro. {pair.a.sentence} More.", f"{pair.b.sentence}")
        expected = {"trap": "scope", "version": "outdated"}.get(pair.kind, "contradiction")
        assert verdict.verdict == expected, pair.id
        if pair.kind == "trap":
            assert (verdict.quote_a, verdict.quote_b) == ("", "")
            assert verdict.why == pair.why
        else:
            assert occurs(verdict.quote_a, pair.a.sentence) and occurs(verdict.quote_b, pair.b.sentence)


def test_the_judge_reads_whitespace_and_case_aside(corpus: SeededCorpus) -> None:
    pair = corpus.of_kind("deadline")[1]
    wrapped = pair.a.sentence.replace(" ", "\n", 3).upper()
    assert SeededJudge(corpus).judge(wrapped, pair.b.sentence).verdict == "contradiction"


def test_the_judge_says_compatible_without_both_sides(corpus: SeededCorpus) -> None:
    judge = SeededJudge(corpus)
    pair = corpus.contradictions[0]
    assert judge.judge(pair.a.sentence, "Nothing about backups here.").verdict == "compatible"
    assert judge.judge(pair.a.sentence + " " + pair.b.sentence, "Unrelated.").verdict == "compatible"
    near = corpus.near_duplicates[0]
    verdict = judge.judge(corpus.documents[near.a].text, corpus.documents[near.b].text)
    assert verdict.verdict == "compatible"
    assert (verdict.quote_a, verdict.quote_b, verdict.subject) == ("", "", "")
