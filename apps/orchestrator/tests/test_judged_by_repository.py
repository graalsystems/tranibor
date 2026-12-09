# SPDX-License-Identifier: Apache-2.0
"""The commit the gates judged, per repository (S58-12, ADR 0275 §6, ADR 0171).

A work item that changes several repositories has one judged commit in each: the record becomes a map by
repository as soon as a second one is judged in the same state, and the merge of each member names its
own. A work item judged on one repository keeps the single record it always had, and a single record
written before ADR 0275 is still read.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tranibor_orchestrator.activities.judged import JUDGED_KEY, judged_commit, judged_commits, record_judged


def _item(state: str = "reviewed", documents: dict[str, Any] | None = None) -> Any:
    return SimpleNamespace(state=state, documents=documents)


def test_one_repository_keeps_the_single_record() -> None:
    item = _item()
    record_judged(item, repository="acme/api", branch="feat/1", sha="a1")
    assert item.documents[JUDGED_KEY] == {
        "sha": "a1",
        "repository": "acme/api",
        "branch": "feat/1",
        "state": "reviewed",
    }
    assert judged_commit(item, "acme/api") == "a1" and judged_commit(item, "acme/client") is None


def test_two_repositories_judged_in_one_state_are_a_map_and_each_merge_names_its_own() -> None:
    item = _item()
    record_judged(item, repository="acme/api", branch="feat/1", sha="a1")
    record_judged(item, repository="acme/client", branch="feat/1", sha="c1")
    assert item.documents[JUDGED_KEY] == {
        "acme/api": {"sha": "a1", "branch": "feat/1", "state": "reviewed"},
        "acme/client": {"sha": "c1", "branch": "feat/1", "state": "reviewed"},
    }
    assert judged_commit(item, "acme/api") == "a1" and judged_commit(item, "acme/client") == "c1"
    assert judged_commits(item) == {"acme/api": "a1", "acme/client": "c1"}

    record_judged(item, repository="acme/client", branch="feat/1", sha="c2")  # a new head, re-judged
    assert judged_commits(item) == {"acme/api": "a1", "acme/client": "c2"}
    written = item.documents
    record_judged(item, repository="acme/client", branch="feat/1", sha="c2")
    assert item.documents is written, "judging the same commit again writes nothing"


def test_a_verdict_of_an_earlier_state_is_not_this_one_s() -> None:
    item = _item()
    record_judged(item, repository="acme/api", branch="feat/1", sha="a1")
    record_judged(item, repository="acme/client", branch="feat/1", sha="c1")
    item.state = "approved"
    assert judged_commits(item) == {}
    record_judged(item, repository="acme/client", branch="feat/1", sha="c3")
    assert item.documents[JUDGED_KEY] == {
        "sha": "c3",
        "repository": "acme/client",
        "branch": "feat/1",
        "state": "approved",
    }, "the earlier state's verdicts are dropped, one repository judged now is the single record"


def test_the_single_record_written_before_is_still_read() -> None:
    legacy = {"sha": "a0", "repository": "acme/api", "branch": "feat/1", "state": "reviewed"}
    item = _item(documents={JUDGED_KEY: legacy})
    assert judged_commit(item, "acme/api") == "a0" and judged_commits(item) == {"acme/api": "a0"}
    record_judged(item, repository="acme/client", branch="feat/1", sha="c1")
    assert judged_commits(item) == {"acme/api": "a0", "acme/client": "c1"}
