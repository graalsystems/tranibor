# SPDX-License-Identifier: Apache-2.0
"""The GitLab ScmAdapter: branches, commits, merge requests, reviewers, auto-merge, compare (ADR 0104).

A run never receives the configured token (Maintainer, `api`): `mint_token` creates a project access
token limited to `write_repository` that GitLab expires the next day. GitLab expires tokens on a
date, so a day is the finest lifetime there is. A token minted for a run is named after it, and
`revoke_run_token` deletes it when the run ends (#1289); a run token whose revocation failed, or
minted for no run, is cleaned up at the next mint once expired.
"""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import structlog
from tranibor_adapters.errors import ConfigurationError, HeadMovedError, MergeConflictError, UpstreamError
from tranibor_adapters.http import RestClient
from tranibor_adapters.tracker.gitlab_events import parse_gitlab_event
from tranibor_adapters.tracker.gitlab_instance import check_instance
from tranibor_contracts import InboundEvent
from tranibor_core.domain import (
    CheckRun,
    CodeEntry,
    CodeFile,
    CodeMatch,
    DiffFile,
    DiffSummary,
    PrRef,
    PrState,
)

from ..base import MergeMessageRefusedError, RepoVisibility, readable, visibility_of
from ..builds import GITLAB_JOB_RUN as _JOB_RUN

log = structlog.get_logger(__name__)

RUN_TOKEN_PREFIX = "choregos-run-"  # noqa: S105 - a name prefix, not a secret
#: The role of the run token: Developer. Its scope, not its role, keeps it to repository writes.
DEVELOPER_ACCESS_LEVEL = 30
#: Expired run tokens deleted per mint, so one call never turns into a long loop.
CLEANUP_LIMIT = 20
DRAFT_PREFIX = "Draft: "


class GitLabScm:
    """SCM on one GitLab project. The `repo` argument of the protocol is the configured project."""

    #: A merge names its commit: `sha` on the merge request's merge.
    capabilities: frozenset[str] = frozenset(
        {"merge_at_commit", "read_code", "search_code", "revoke_run_token"}
    )

    def __init__(self, client: RestClient, project: str, default_branch: str = "main") -> None:
        if not project:
            raise ConfigurationError("scm/gitlab: `project` is required")
        self.client = client
        self.project = project
        self.default_branch = default_branch

    @property
    def _base(self) -> str:
        return f"/api/v4/projects/{quote(self.project, safe='')}"

    def _mr(self, ref: PrRef) -> str:
        return f"{self._base}/merge_requests/{ref.number}"

    async def mint_token(self, repo: str, ttl_s: int, scopes: list[str], *, run_id: str | None = None) -> str:
        """A project access token for one run: `write_repository` only, expiring tomorrow (UTC).

        The lifetime and the scopes asked by the caller are not honoured on purpose: GitLab counts
        in days, and the runner only ever needs to write the repository. `run_id` names the token
        after its run, so that `revoke_run_token` finds it when the run ends.
        """
        await self._delete_expired_run_tokens()
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)
        created = await self.client.request(
            "POST",
            f"{self._base}/access_tokens",
            json={
                "name": run_token_name(run_id) if run_id else f"{RUN_TOKEN_PREFIX}{uuid.uuid4().hex[:8]}",
                "scopes": ["write_repository"],
                "access_level": DEVELOPER_ACCESS_LEVEL,
                "expires_at": tomorrow.isoformat(),
            },
        )
        token = str((created or {}).get("token") or "")
        if not token:
            raise UpstreamError("gitlab", "the project access token answer carries no token")
        return token

    async def revoke_run_token(self, repo: str, run_id: str) -> int:
        """Deletes the project access tokens minted for `run_id` (#1289), how many were deleted.

        Idempotent: a token already deleted is no longer listed as active, and nothing is asked twice.
        GitLab answers an error as it is: the caller decides whether a cleanup may fail."""
        name = run_token_name(run_id)
        tokens = await self.client.request("GET", f"{self._base}/access_tokens", params={"per_page": 100})
        mine = [
            t
            for t in (tokens if isinstance(tokens, list) else [])
            if t.get("name") == name and t.get("active", True) and not t.get("revoked", False)
        ]
        for token in mine:
            await self.client.request("DELETE", f"{self._base}/access_tokens/{token['id']}")
        return len(mine)

    async def _delete_expired_run_tokens(self) -> None:
        """Best effort: a failure here must never keep a run from getting its token."""
        try:
            tokens = await self.client.request("GET", f"{self._base}/access_tokens", params={"per_page": 100})
            today = datetime.now(UTC).date()
            expired = [
                t
                for t in (tokens if isinstance(tokens, list) else [])
                if str(t.get("name", "")).startswith(RUN_TOKEN_PREFIX)
                and _expired(t.get("expires_at"), today)
            ]
            for old in expired[:CLEANUP_LIMIT]:
                await self.client.request("DELETE", f"{self._base}/access_tokens/{old['id']}")
        except Exception as exc:  # cleanup is best effort, minting goes on
            log.warning("gitlab_run_token_cleanup_failed", error=str(exc))

    async def ensure_branch(self, repo: str, name: str, base: str) -> None:
        try:
            await self.client.request(
                "POST", f"{self._base}/repository/branches", json={"branch": name, "ref": base}
            )
        except UpstreamError as exc:
            # GitLab answers 400 (not 409) when the branch exists.
            if exc.status_code == 400 and "already exists" in str(exc):
                return
            raise

    def _page(self, path: str) -> str:
        return f"{self.client.base_url}/{self.project}/-/blob/HEAD/{quote(path)}"

    async def read_code(self, repo: str, path: str) -> CodeFile | None:
        try:
            found = await self.client.request(
                "GET", f"{self._base}/repository/files/{quote(path, safe='')}", params={"ref": "HEAD"}
            )
        except UpstreamError as exc:
            if exc.status_code == 404:
                return None
            raise
        return CodeFile(
            path=path, text=readable(base64.b64decode(found.get("content") or "")), url=self._page(path)
        )

    async def list_code(self, repo: str, path: str) -> list[CodeEntry] | None:
        try:
            found = await self.client.paginate(
                f"{self._base}/repository/tree", params={"path": path, "ref": "HEAD"}
            )
        except UpstreamError as exc:
            if exc.status_code == 404:
                return None
            raise
        # An older GitLab answers an empty list for a directory that does not exist; git keeps no empty one.
        return [CodeEntry(path=str(e["path"]), directory=e.get("type") == "tree") for e in found] or None

    async def search_code(self, repo: str, text: str, path: str) -> list[CodeMatch]:
        found = await self.client.request(
            "GET", f"{self._base}/search", params={"scope": "blobs", "search": text, "per_page": 50}
        )
        matches: dict[str, CodeMatch] = {}
        for item in found if isinstance(found, list) else []:
            where = str(item["path"])
            if path and where != path and not where.startswith(f"{path}/"):
                continue
            match = matches.setdefault(where, CodeMatch(path=where, url=self._page(where)))
            match.excerpts.append(str(item.get("data") or ""))
        return list(matches.values())

    async def branch_exists(self, repo: str, name: str) -> bool:
        """Only a 404 means absent: any other error is raised, an outage is not an absence."""
        try:
            await self.client.request("GET", f"{self._base}/repository/branches/{quote(name, safe='')}")
        except UpstreamError as exc:
            if exc.status_code == 404:
                return False
            raise
        return True

    async def repo_visibility(self, repo: str) -> RepoVisibility:
        """Whether the project is public (TRANIBOR-1); `internal` answers private. `unknown` on any error."""
        try:
            found = await self.client.request("GET", self._base)
        except (UpstreamError, httpx.HTTPError):
            return "unknown"
        return visibility_of((found or {}).get("visibility")) if isinstance(found, dict) else "unknown"

    async def head_of(self, repo: str, branch: str) -> str | None:
        """The commit `branch` points at now, `None` when there is no such branch (ADR 0171). Any
        other error is raised: an outage is not an absence."""
        try:
            found = await self.client.request(
                "GET", f"{self._base}/repository/branches/{quote(branch, safe='')}"
            )
        except UpstreamError as exc:
            if exc.status_code == 404:
                return None
            raise
        sha = ((found or {}).get("commit") or {}).get("id")
        if not sha:
            raise UpstreamError("gitlab", f"the branch `{branch}` names no commit")
        return str(sha)

    async def commit_files(self, repo: str, branch: str, files: dict[str, str], message: str) -> str:
        """One commit for all the files: `create` or `update` per file. Idempotent: files already
        identical on the branch are left out, and nothing is committed (empty sha) if none differs."""
        actions: list[dict[str, str]] = []
        for path, content in sorted(files.items()):
            url = f"{self._base}/repository/files/{quote(path, safe='')}"
            try:
                current = await self.client.request("GET", url, params={"ref": branch})
            except UpstreamError as exc:
                if exc.status_code != 404:
                    raise
                actions.append({"action": "create", "file_path": path, "content": content})
                continue
            if (
                current.get("encoding") == "base64"
                and base64.b64decode(current.get("content", "")) == content.encode()
            ):
                continue
            actions.append({"action": "update", "file_path": path, "content": content})
        if not actions:
            return ""
        commit = await self.client.request(
            "POST",
            f"{self._base}/repository/commits",
            json={"branch": branch, "commit_message": message, "actions": actions},
        )
        return str(commit.get("id", ""))

    async def open_pr(self, repo: str, head: str, base: str, title: str, body: str, draft: bool) -> PrRef:
        existing = await self.client.request(
            "GET",
            f"{self._base}/merge_requests",
            params={"source_branch": head, "state": "opened"},
        )
        if isinstance(existing, list) and existing:
            mr = existing[0]
        else:
            mr = await self.client.request(
                "POST",
                f"{self._base}/merge_requests",
                json={
                    "source_branch": head,
                    "target_branch": base,
                    "title": _titled(title, draft),
                    "description": body,
                },
            )
        return PrRef(repo=self.project, number=int(mr["iid"]), url=mr.get("web_url"), head=head, base=base)

    async def update_pr(self, ref: PrRef, body: str | None, draft: bool | None) -> None:
        payload: dict[str, Any] = {}
        if body is not None:
            payload["description"] = body
        if draft is not None:
            mr = await self.client.request("GET", self._mr(ref))
            payload["title"] = _titled(_untitled(str(mr.get("title", ""))), draft)
        if payload:
            await self.client.request("PUT", self._mr(ref), json=payload)

    async def comment_pr(self, ref: PrRef, body: str) -> str:
        note = await self.client.request("POST", f"{self._mr(ref)}/notes", json={"body": body})
        mr = await self.client.request("GET", self._mr(ref))
        # A note has no URL of its own: it is an anchor in the merge request's page.
        return f"{mr.get('web_url', '')}#note_{(note or {}).get('id', '')}"

    async def get_pr(self, ref: PrRef) -> PrState:
        mr = await self.client.request("GET", self._mr(ref))
        pipelines = await self.client.request("GET", f"{self._mr(ref)}/pipelines")
        diffs = await self.client.paginate(f"{self._mr(ref)}/diffs")
        checks: list[CheckRun] = []
        if isinstance(pipelines, list) and pipelines:
            latest = pipelines[0]  # newest first
            status, conclusion = _JOB_RUN.get(str(latest.get("status", "")), ("in_progress", None))
            checks.append(
                CheckRun(
                    name=f"pipeline #{latest.get('id', '')}",
                    status=status,
                    conclusion=conclusion,
                    url=latest.get("web_url"),
                )
            )
        detailed = mr.get("detailed_merge_status")
        mergeable: bool | None = None
        if detailed is not None:
            mergeable = detailed == "mergeable"
        elif mr.get("has_conflicts") is not None:
            mergeable = not mr["has_conflicts"]
        return PrState(
            ref=PrRef(
                repo=self.project,
                number=ref.number,
                url=mr.get("web_url"),
                head=mr.get("source_branch"),
                base=mr.get("target_branch"),
            ),
            title=str(mr.get("title", "")),
            body=mr.get("description") or "",
            draft=bool(mr.get("draft") or mr.get("work_in_progress")),
            merged=mr.get("state") == "merged",
            mergeable=mergeable,
            head_sha=mr.get("sha"),
            checks=checks,
            files=[str(d.get("new_path") or d.get("old_path")) for d in diffs],
            labels=[str(label) for label in mr.get("labels", [])],
        )

    async def request_review(self, ref: PrRef, reviewers: list[str]) -> None:
        ids: list[int] = []
        for username in reviewers:
            if "/" in username:  # a team: GitLab reviewers are users
                continue
            users = await self.client.request("GET", "/api/v4/users", params={"username": username})
            if isinstance(users, list) and users:
                ids.append(int(users[0]["id"]))
        if ids:
            await self.client.request("PUT", self._mr(ref), json={"reviewer_ids": ids})

    async def enqueue_merge(self, ref: PrRef, sha: str, *, message: str | None = None) -> None:
        """Merge the merge request at `sha`, the commit the gates judged (ADR 0171), when the
        pipeline succeeds. Recent GitLab reads `auto_merge`, older reads
        `merge_when_pipeline_succeeds`: both are sent, with the `sha` its head must be at.

        A head that is elsewhere is a `HeadMovedError` and nothing is merged; a merge request
        already merged at `sha` is left as it is, so a replayed merge is not a second one."""
        if message is not None:
            raise MergeMessageRefusedError(
                f"the {self.__class__.__name__} connector declares no `merge_sign_off`: "
                "it does not merge with a message"
            )
        mr = await self.client.request("GET", self._mr(ref))
        head = str((mr or {}).get("sha") or "")
        if head != sha:
            raise HeadMovedError("gitlab", expected=sha, actual=head or None)
        if mr.get("state") == "merged":
            return
        if mr.get("has_conflicts") is True or mr.get("detailed_merge_status") == "conflict":
            raise MergeConflictError("gitlab", base=str(mr.get("target_branch") or "") or None)
        try:
            await self.client.request(
                "PUT",
                f"{self._mr(ref)}/merge",
                json={"sha": sha, "auto_merge": True, "merge_when_pipeline_succeeds": True},
            )
        except UpstreamError as exc:
            # 409: "SHA does not match HEAD of source branch" (GitLab's API reference).
            if exc.status_code == 409:
                raise HeadMovedError("gitlab", expected=sha) from exc
            raise

    async def compare(self, repo: str, base: str, head: str) -> DiffSummary:
        payload = await self.client.request(
            "GET", f"{self._base}/repository/compare", params={"from": base, "to": head}
        )
        return DiffSummary(
            base=base,
            head=head,
            files=[
                DiffFile(
                    path=str(d.get("new_path") or d.get("old_path")),
                    status=_status(d),
                    additions=_count(d.get("diff", ""), "+"),
                    deletions=_count(d.get("diff", ""), "-"),
                    patch=d.get("diff"),
                    old_path=d.get("old_path") if d.get("renamed_file") else None,
                )
                for d in (payload or {}).get("diffs", [])
            ],
        )

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> list[InboundEvent]:
        event = headers.get("X-Gitlab-Event", headers.get("x-gitlab-event", ""))
        delivery = headers.get("X-Gitlab-Event-UUID", headers.get("x-gitlab-event-uuid", ""))
        return parse_gitlab_event(event, delivery, json.loads(body or b"{}"))

    async def test(self) -> dict[str, Any]:
        verdict = await check_instance(self.client)
        if not verdict["ok"]:
            return verdict
        project = await self.client.request("GET", self._base)
        return {"ok": bool(project), "project": self.project, "version": verdict["version"]}


def run_token_name(run_id: str) -> str:
    """The name of the project access token minted for one run."""
    return f"{RUN_TOKEN_PREFIX}{run_id}"


def _expired(expires_at: Any, today: date) -> bool:
    try:
        return date.fromisoformat(str(expires_at)) < today
    except ValueError:
        return False  # no date, or an unreadable one: keep the token


def _titled(title: str, draft: bool) -> str:
    return DRAFT_PREFIX + title if draft and not title.startswith(DRAFT_PREFIX) else title


def _untitled(title: str) -> str:
    return title.removeprefix(DRAFT_PREFIX)


def _status(diff: dict[str, Any]) -> Any:
    if diff.get("new_file"):
        return "added"
    if diff.get("deleted_file"):
        return "removed"
    if diff.get("renamed_file"):
        return "renamed"
    return "modified"


def _count(patch: str, marker: str) -> int:
    """GitLab diffs hold hunks only (no `---`/`+++` header), so each marked line is a change."""
    return sum(1 for line in str(patch).splitlines() if line.startswith(marker))
