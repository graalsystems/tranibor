"""S88-05 and S88-12: the tool that measures the audit's judge on the seeded corpus and probes a real base's
export, with nothing reported as measured that was not."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import knowledge_audit


def test_the_labelled_judge_scores_the_pipeline_whole(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The seeded judge answers from the labels: precision and recall 1.0, no trap taken. Anything less is a
    defect of the pipeline (pairing, the quote check, the scoring), not of a judge."""
    out = tmp_path / "report.json"
    assert knowledge_audit.main(["seeded", "--judge", "seeded", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert (report["precision"], report["recall"], report["traps_taken"]) == (1.0, 1.0, 0)
    assert set(report["per_kind"]) == {"figure", "deadline", "normative", "definition", "version"}
    assert report["model"] == "fake/seeded" and report["at"]


def test_the_platforms_fake_judge_is_measured_too(tmp_path: Path) -> None:
    """The fakes' judge (figures that never agree) finds figure contradictions and little else: measured."""
    out = tmp_path / "report.json"
    assert knowledge_audit.main(["seeded", "--judge", "fake", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["per_kind"]["figure"]["found"] >= 1
    assert report["per_kind"]["definition"]["found"] == 0, "no figure, no finding: a rule, not a reader"


def test_without_a_gateway_key_nothing_is_reported_as_measured(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_master_key", "")
    assert knowledge_audit.main(["seeded", "--judge", "gateway"]) == 0
    assert "nothing measured" in capsys.readouterr().out


def test_a_probe_hands_over_verdicts_to_label_and_counts_without_text(tmp_path: Path) -> None:
    bundle = tmp_path / "base.okf.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("base/index.md", "---\nokf_version: '0.2'\n---\n# Base\n")
        archive.writestr(
            "base/a.md",
            "---\ntype: Document\n---\n# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        )
        archive.writestr(
            "base/b.md",
            "---\ntype: Document\n---\n# B\n\n## Retention\n\nApplication logs are kept one year.\n",
        )
        archive.writestr(
            "base/old.md", "---\ntype: Document\nstatus: deprecated\n---\n# Old\n\nLogs are kept 7 days.\n"
        )
    out = tmp_path / "probe"
    assert knowledge_audit.main(["probe", str(bundle), "--judge", "fake", "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text())
    assert (summary["documents"], summary["conflicts"]) == (3, 1)
    assert "kept 30 days" not in json.dumps(summary), "the summary holds counts, never the base's text"
    rows = (out / "verdicts.csv").read_text().splitlines()
    assert rows[0].startswith("label,verdict,subject") and len(rows) == 2
    labelled = rows[0] + "\n" + "conflict" + rows[1] + "\n"
    assert knowledge_audit.precision_of(labelled) == {"labelled": 1, "conflicts": 1, "precision": 1.0}


def test_the_precision_of_a_labelled_file_ignores_rows_nobody_labelled() -> None:
    text = io.StringIO()
    text.write("label,verdict\nconflict,contradiction\nnot,contradiction\n,contradiction\n")
    assert knowledge_audit.precision_of(text.getvalue()) == {"labelled": 2, "conflicts": 1, "precision": 0.5}


async def test_an_answer_over_a_disputed_pair_counts_only_when_it_cites_both_documents() -> None:
    """S88-13's evals case, checked by its citations: an answer naming both files counts, one naming a
    single side does not; every planted contradiction of the seeded corpus is asked."""

    async def careful(question: str, hits: str) -> str:
        files = [line.split("**")[1] for line in hits.splitlines() if line.startswith("[")]
        return f"The sources disagree: {files[0]} and {files[1]} say different things."

    async def hasty(question: str, hits: str) -> str:
        return "It is " + hits.splitlines()[0].split("**")[1]

    assert await knowledge_audit.disputed(careful) == {"cases": 20, "cites_both": 20, "rate": 1.0}
    assert (await knowledge_audit.disputed(hasty))["cites_both"] == 0


def test_the_disputed_case_measures_nothing_without_a_gateway(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_master_key", "")
    assert knowledge_audit.main(["disputed"]) == 0
    assert "nothing measured" in capsys.readouterr().out
