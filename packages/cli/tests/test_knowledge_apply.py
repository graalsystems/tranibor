"""`tranibor knowledge apply` (S39-18c): a manifest makes a knowledge base, idempotently."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from httpx import Response
from typer.testing import CliRunner

API = "http://api.test"
KB = f"{API}/api/v1/orgs/acme/knowledge"

MANIFEST = """apiVersion: tranibor/v1
kind: KnowledgeBase
slug: acme
name: Acme
description: About Acme
serving_mode: index
sources:
  - name: website
    kind: web
    config: {url: "https://example.com/", exclude: ["/fr/*"]}
    interval_minutes: 1440
  - name: handbook
    kind: git
    config: {url: "https://github.com/acme/handbook.git", paths: ["docs/*.md"]}
uploads:
  - corpus/*.md
eval:
  - {question: "What does Acme sell?", expected: [offers.md]}
"""


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_url": API, "token": "chg_x", "org": "acme"}))
    import tranibor_cli.client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", path)


@pytest.fixture
def manifest(tmp_path: Path) -> Path:
    root = tmp_path / "kb"
    (root / "corpus").mkdir(parents=True)
    (root / "corpus" / "offers.md").write_text("# Offers\n")
    (root / "corpus" / "about.md").write_text("# About\n")
    (root / "kb.yaml").write_text(MANIFEST)
    return root / "kb.yaml"


def _run(*args: str) -> Any:
    from tranibor_cli.main import app

    return CliRunner().invoke(app, list(args))


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _existing(**override: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "slug": "acme", "name": "Acme", "description": "About Acme", "scope": "org", "projects": [],
        "groups": [], "serving_mode": "index",
        "sources": [
            {"id": "s1", "kind": "web", "name": "website", "connector": None, "interval_minutes": 1440,
             "config": {"url": "https://example.com/", "max_depth": 2, "exclude": ["/fr/*"]}},
            {"id": "s2", "kind": "git", "name": "handbook", "connector": None, "interval_minutes": 60,
             "config": {"url": "https://github.com/acme/handbook.git", "ref": "main",
                        "paths": ["docs/*.md"]}},
        ],
        "documents": [
            {"id": "d1", "filename": "offers.md", "source": "upload", "digest": _digest("# Offers\n")},
            {"id": "d2", "filename": "about.md", "source": "upload", "digest": _digest("# About\n")},
        ],
        "eval_set": [{"question": "What does Acme sell?", "expected": ["offers.md"]}],
    }  # fmt: skip
    return {**base, **override}


def _serve(mock: respx.MockRouter, existing: dict[str, Any]) -> None:
    """The base as the API answers it, and its documents on their own paged route (ADR 0206). The base's
    inline `documents` is left out, so a CLI that still read it would see an empty base."""
    base = {key: value for key, value in existing.items() if key != "documents"}
    mock.get(KB + "/acme").mock(return_value=Response(200, json=base))
    page = {"items": existing["documents"], "meta": {"has_more": False, "next_cursor": None}}
    mock.get(KB + "/acme/documents").mock(return_value=Response(200, json=page))


def _mutations(mock: respx.MockRouter) -> list[tuple[str, str]]:
    return [(c.request.method, c.request.url.path) for c in mock.calls if c.request.method != "GET"]


def test_a_first_apply_on_an_empty_org_creates_everything(manifest: Path) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(KB + "/acme").mock(return_value=Response(404, json={"detail": "not found"}))
        mock.post(KB).mock(return_value=Response(201, json={}))
        mock.post(KB + "/acme/sources").mock(return_value=Response(201, json={}))
        mock.post(KB + "/acme/documents").mock(return_value=Response(202, json={}))
        mock.put(KB + "/acme/eval").mock(return_value=Response(200, json={}))
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == [
            ("POST", "/api/v1/orgs/acme/knowledge"),
            ("POST", "/api/v1/orgs/acme/knowledge/acme/sources"),
            ("POST", "/api/v1/orgs/acme/knowledge/acme/sources"),
            ("POST", "/api/v1/orgs/acme/knowledge/acme/documents"),
            ("POST", "/api/v1/orgs/acme/knowledge/acme/documents"),
            ("PUT", "/api/v1/orgs/acme/knowledge/acme/eval"),
        ]
        created = json.loads(mock.calls[1].request.content)
        assert created["slug"] == "acme" and created["serving_mode"] == "index"
    assert "+ source website" in result.output and "+ upload offers.md" in result.output


def test_a_second_apply_changes_nothing(manifest: Path) -> None:
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, _existing())
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == []
    assert "= 6 unchanged" in result.output and "0 change" in result.output


def test_the_uploads_already_there_are_read_on_every_page_of_the_documents(manifest: Path) -> None:
    """A document on the second page is there: a CLI that read only the first would upload it again."""
    first, second = _existing()["documents"]
    pages = [
        {"items": [first], "meta": {"has_more": True, "next_cursor": "c1"}},
        {"items": [second], "meta": {"has_more": False, "next_cursor": None}},
    ]
    with respx.mock(assert_all_called=False) as mock:
        base = {k: v for k, v in _existing().items() if k != "documents"}
        mock.get(KB + "/acme").mock(return_value=Response(200, json=base))
        listed = mock.get(KB + "/acme/documents").mock(
            side_effect=lambda request: Response(200, json=pages[1 if "cursor" in request.url.params else 0])
        )
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == []
        assert [call.request.url.params.get("cursor") for call in listed.calls] == [None, "c1"]
    assert "= 6 unchanged" in result.output


def test_an_api_without_the_documents_route_is_read_from_the_base(manifest: Path) -> None:
    """An API older than the paged route answers its path 405; its base still lists them inline."""
    with respx.mock(assert_all_called=False) as mock:
        mock.get(KB + "/acme").mock(return_value=Response(200, json=_existing()))
        mock.get(KB + "/acme/documents").mock(
            return_value=Response(405, json={"detail": "Method Not Allowed"})
        )
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == []


def test_another_refusal_of_the_documents_route_stops_the_plan(manifest: Path) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(KB + "/acme").mock(return_value=Response(200, json=_existing()))
        mock.get(KB + "/acme/documents").mock(return_value=Response(403, json={"detail": "forbidden"}))
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code != 0
        assert _mutations(mock) == []


def test_an_eval_case_names_its_section_and_a_second_apply_still_changes_nothing(manifest: Path) -> None:
    section = "Offers > Pricing"
    text = manifest.read_text().replace(
        "expected: [offers.md]}", f"expected: [offers.md], section: {section}}}"
    )
    manifest.write_text(text)
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, _existing())
        mock.put(KB + "/acme/eval").mock(return_value=Response(200, json={}))
        changed = _run("knowledge", "apply", "-f", str(manifest))
        assert changed.exit_code == 0, changed.output
        assert _mutations(mock) == [("PUT", "/api/v1/orgs/acme/knowledge/acme/eval")]
        assert json.loads(mock.calls[-1].request.content)["cases"][0]["section"] == section
    stored = [{"question": "What does Acme sell?", "expected": ["offers.md"], "section": section}]
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, _existing(eval_set=stored))
        again = _run("knowledge", "apply", "-f", str(manifest))
        assert again.exit_code == 0 and _mutations(mock) == []


def test_a_changed_corpus_file_replaces_its_document(manifest: Path) -> None:
    (manifest.parent / "corpus" / "offers.md").write_text("# Offers, revised\n")
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, _existing())
        mock.delete(KB + "/acme/documents/d1").mock(return_value=Response(204))
        mock.post(KB + "/acme/documents").mock(return_value=Response(202, json={}))
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == [
            ("DELETE", "/api/v1/orgs/acme/knowledge/acme/documents/d1"),
            ("POST", "/api/v1/orgs/acme/knowledge/acme/documents"),
        ]
    assert "~ upload offers.md" in result.output


def test_a_dry_run_prints_the_plan_and_calls_nothing(manifest: Path) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(KB + "/acme").mock(return_value=Response(404, json={"detail": "no"}))
        result = _run("knowledge", "apply", "-f", str(manifest), "--dry-run")
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == []
    assert "+ knowledge base acme" in result.output and "dry run" in result.output


def test_prune_removes_what_the_manifest_does_not_declare(manifest: Path) -> None:
    extra = {"id": "s9", "kind": "web", "name": "old-site", "connector": None, "interval_minutes": 60,
             "config": {"url": "https://old.example.com/"}}  # fmt: skip
    existing = _existing()
    existing["sources"].append(extra)
    existing["documents"].append(
        {"id": "d9", "filename": "stale.md", "source": "upload", "digest": "sha256:0"}
    )
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, existing)
        mock.delete(KB + "/acme/sources/s9").mock(return_value=Response(204))
        mock.delete(KB + "/acme/documents/d9").mock(return_value=Response(204))
        kept = _run("knowledge", "apply", "-f", str(manifest))
        assert _mutations(mock) == [] and "use --prune" in kept.output
        pruned = _run("knowledge", "apply", "-f", str(manifest), "--prune")
        assert pruned.exit_code == 0, pruned.output
        assert sorted(_mutations(mock)) == [
            ("DELETE", "/api/v1/orgs/acme/knowledge/acme/documents/d9"),
            ("DELETE", "/api/v1/orgs/acme/knowledge/acme/sources/s9"),
        ]


def test_a_changed_source_is_patched(manifest: Path) -> None:
    existing = _existing()
    existing["sources"][0]["config"]["exclude"] = []
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, existing)
        mock.patch(KB + "/acme/sources/s1").mock(return_value=Response(200, json={}))
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == [("PATCH", "/api/v1/orgs/acme/knowledge/acme/sources/s1")]


def test_a_manifest_that_is_wrong_fails_before_any_call(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(MANIFEST.replace('{url: "https://example.com/", exclude: ["/fr/*"]}', "{}"))
    with respx.mock(assert_all_called=False) as mock:
        result = _run("knowledge", "apply", "-f", str(bad))
        assert result.exit_code == 1
        assert mock.calls.call_count == 0
    assert "is not a valid knowledge base manifest" in " ".join(result.output.split())


def test_an_upload_pattern_that_matches_nothing_fails_before_any_call(tmp_path: Path) -> None:
    lonely = tmp_path / "kb.yaml"
    lonely.write_text(MANIFEST)
    with respx.mock(assert_all_called=False) as mock:
        result = _run("knowledge", "apply", "-f", str(lonely))
        assert result.exit_code == 1 and mock.calls.call_count == 0
    assert "matches no file" in " ".join(result.output.split())


def test_a_url_upload_is_downloaded_over_https_with_a_cap(tmp_path: Path) -> None:
    from tranibor_cli.knowledge import ManifestError, collect_uploads, load_manifest

    path = tmp_path / "kb.yaml"
    path.write_text(
        MANIFEST.replace("  - corpus/*.md", "  - url: https://cdn.example.com/files/brochure.pdf")
    )
    manifest = load_manifest(path)
    ok = httpx.MockTransport(lambda request: Response(200, content=b"%PDF-1.4"))
    (upload,) = collect_uploads(manifest, tmp_path, transport=ok)
    assert upload.filename == "brochure.pdf" and upload.data == b"%PDF-1.4"
    huge = httpx.MockTransport(lambda request: Response(200, content=b"x" * (20 * 1024 * 1024 + 1)))
    with pytest.raises(ManifestError, match="larger than 20 MiB"):
        collect_uploads(manifest, tmp_path, transport=huge)
    path.write_text(MANIFEST.replace("  - corpus/*.md", "  - url: http://cdn.example.com/a.pdf"))
    with pytest.raises(ManifestError, match="https"):
        load_manifest(path)


def test_sync_and_eval_call_the_endpoints() -> None:
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, _existing())
        mock.post(KB + "/acme/sources/s1/sync").mock(return_value=Response(202, json={}))
        mock.post(KB + "/acme/sources/s2/sync").mock(return_value=Response(202, json={}))
        mock.post(KB + "/acme/eval/run").mock(
            return_value=Response(
                200,
                json={"eval_result": {"k": 5, "recall": 0.5, "hit_at_1": 0.5, "section_recall": 0.0,
                    "mode": "hybrid", "cases": [
                    {"question": "q1", "expected": ["a"], "found": ["a"]},
                    {"question": "q2", "expected": ["b"], "found": [],
                     "section": "S > T", "section_found": False},
                ]}},
            )
        )  # fmt: skip
        synced = _run("knowledge", "sync", "acme")
        assert synced.exit_code == 0 and synced.output.count("sync requested") == 2
        evaluated = _run("knowledge", "eval", "acme")
        assert evaluated.exit_code == 0
    assert "recall@5 = 0.5" in evaluated.output and "✗ q2" in evaluated.output
    assert "hit@1 = 0.5" in evaluated.output and "section recall = 0.0" in evaluated.output
    assert "§ S > T (not found)" in evaluated.output


def test_the_shipped_example_is_a_valid_manifest_once_its_api_version_is_the_new_one(tmp_path: Path) -> None:
    """The example of `trials/` is a record, written under the former `apiVersion` (history, never rewritten).
    The CLI refuses that name since 0.34.0 (ADR 0226, R7); the rest of the example stays a valid manifest."""
    import shutil

    from tranibor_cli.knowledge import ManifestError, collect_uploads, load_manifest

    example = Path(__file__).parents[3] / "trials" / "knowledge" / "example-kb.yaml"
    with pytest.raises(ManifestError, match="tranibor/v1"):
        load_manifest(example)
    copy = tmp_path / "kb"
    shutil.copytree(example.parent, copy)
    rewritten = copy / example.name
    text = rewritten.read_text(encoding="utf-8")
    rewritten.write_text(text.replace("apiVersion: choregos/v1", "apiVersion: tranibor/v1"), encoding="utf-8")
    manifest = load_manifest(rewritten)
    assert {u.filename for u in collect_uploads(manifest, copy)} == {"offers.md", "about.md"}


def test_eval_says_indexing_is_in_progress_instead_of_a_bare_score() -> None:
    def answer(indexing: dict[str, Any]) -> Response:
        return Response(
            200,
            json={
                "eval_result": {"k": 5, "recall": 0.0, "mode": "hybrid", "cases": [], "indexing": indexing}
            },
        )

    with respx.mock(assert_all_called=False) as mock:
        mock.post(KB + "/acme/eval/run").mock(
            side_effect=[
                answer({"in_progress": True, "pending": 1, "converting": 2}),
                answer({"in_progress": False, "pending": 0, "converting": 0}),
            ]
        )
        waiting = _run("knowledge", "eval", "acme")
        settled = _run("knowledge", "eval", "acme")
    assert waiting.exit_code == 0
    assert "indexing in progress: 3 document(s)" in waiting.output and "recall@5 = 0.0" in waiting.output
    assert settled.exit_code == 0 and "indexing in progress" not in settled.output


def test_apply_shows_a_document_the_index_refused_instead_of_calling_it_unchanged(manifest: Path) -> None:
    """#3370: the file is there, but its indexing failed: it answers nothing, so it is not `unchanged`."""
    existing = _existing()
    existing["documents"][0] = {
        **existing["documents"][0],
        "status": "index_failed",
        "error": "the model `platform/embed` is not enabled for the usage `embed`",
    }
    existing["index"] = {"embedding_refusal": "the model `platform/embed` is not enabled for `embed`"}
    with respx.mock(assert_all_called=False) as mock:
        _serve(mock, existing)
        result = _run("knowledge", "apply", "-f", str(manifest))
        assert result.exit_code == 0, result.output
        assert _mutations(mock) == []
    assert "upload offers.md is not searchable: indexing failed" in result.output
    assert "not enabled for the usage" in result.output and "= 5 unchanged" in result.output
    assert "its embedding model cannot embed" in result.output


def test_eval_says_a_base_has_no_passages_instead_of_printing_zero() -> None:
    def answer(passages: int, failed: int) -> Response:
        result = {"k": 5, "recall": 0.0, "mode": "hybrid", "cases": [], "passages": passages}
        return Response(200, json={"eval_result": {**result, "index_failed": failed}})

    with respx.mock(assert_all_called=False) as mock:
        mock.post(KB + "/acme/eval/run").mock(side_effect=[answer(0, 2), answer(0, 0), answer(4, 0)])
        refused, empty, indexed = (_run("knowledge", "eval", "acme") for _ in range(3))
    assert "the base has no passages" in refused.output and "2 document(s) failed to index" in refused.output
    assert "recall@5" not in refused.output
    assert "no document is indexed yet" in " ".join(empty.output.lower().split())
    assert "recall@5 = 0.0" in indexed.output and "no passages" not in indexed.output
