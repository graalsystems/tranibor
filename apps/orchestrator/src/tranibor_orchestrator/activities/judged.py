# SPDX-License-Identifier: Apache-2.0
"""The commit a work item's gates judged (ADR 0171): read once by the evaluation, named by the merge.

A gate evaluation reads the head of the work item's branch once and rules on that commit. It leaves
the commit on the work item, with the state the work item was in, and the merge names it: a pull
request whose head has moved since is refused by the forge, and nothing unjudged is merged.

The record lives in `documents`, under a key of the platform's, like the repository a work item is
fixed to (ADR 0124): written by the orchestrator only. A run cannot write it — its events and its
result are its own word, and the merge reads neither.

A work item that changes several repositories (ADR 0275 §6) has one judged commit per repository: the
record becomes a map, `{"<owner/name>": {"sha", "branch", "state"}}`, as soon as a second repository is
judged in the same state. A work item judged on one repository keeps the single record it always had,
`{"sha", "repository", "branch", "state"}`, and that record is still read.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The `documents` key that holds the commit(s) the work item's gates last judged.
JUDGED_KEY = "judged_commit"


def _is_single(record: Mapping[str, Any]) -> bool:
    """A record of one repository (the shape before ADR 0275), not a map by repository."""
    return "sha" in record and isinstance(record.get("repository"), str)


def _by_repository(record: Any) -> dict[str, dict[str, Any]]:
    """The judged commits a record holds, by repository, whichever its shape."""
    if not isinstance(record, Mapping):
        return {}
    if _is_single(record):
        return {str(record["repository"]): {k: v for k, v in record.items() if k != "repository"}}
    return {str(repo): dict(entry) for repo, entry in record.items() if isinstance(entry, Mapping)}


def record_judged(item: Any, *, repository: str, branch: str, sha: str) -> None:
    """Leave on the work item the commit its gates just ruled on, on `repository`. Judging the same commit
    again in the same state records the same thing, and writes nothing.

    One repository judged in the work item's state is the single record; a second one judged in that
    same state turns it into a map by repository, which keeps every verdict of the state."""
    documents = dict(item.documents or {})
    current = documents.get(JUDGED_KEY)
    single = {"sha": sha, "repository": repository, "branch": branch, "state": item.state}
    others = {
        repo: entry
        for repo, entry in _by_repository(current).items()
        if repo != repository and entry.get("state") == item.state
    }
    if not others:
        record: dict[str, Any] = single
    else:
        record = {**others, repository: {"sha": sha, "branch": branch, "state": item.state}}
        record = dict(sorted(record.items()))
    if current != record:
        item.documents = {**documents, JUDGED_KEY: record}


def judged_commits(item: Any) -> dict[str, str]:
    """Every commit the gates judged in the state the work item is in now, by repository (`owner/name`)."""
    found: dict[str, str] = {}
    for repo, entry in _by_repository((item.documents or {}).get(JUDGED_KEY)).items():
        sha = entry.get("sha")
        if entry.get("state") == item.state and isinstance(sha, str) and sha:
            found[repo] = sha
    return found


def judged_commit(item: Any, repository: str) -> str | None:
    """The commit the gates judged in the state the work item is in now, on `repository`.

    `None` when no gate ruled there: a merge transition that carries no gate, whose evaluation never
    ran. A verdict given in an earlier state is not this one's: a step may have written since.
    """
    return judged_commits(item).get(repository)


__all__ = ["JUDGED_KEY", "judged_commit", "judged_commits", "record_judged"]
