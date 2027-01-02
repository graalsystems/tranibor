# SPDX-License-Identifier: Apache-2.0
"""The GitHub source control: branches, pull requests, checks, reviews, the merge queue, Tranibor's
check-runs. It builds on the core's `GitHubChanges` (branch, commit, pull request), which netops uses too."""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

import httpx
from tranibor_adapters.base import CodeNotIndexed
from tranibor_adapters.errors import HeadMovedError, MergeConflictError, UpstreamError
from tranibor_adapters.github.auth import RUNNER_PERMISSIONS
from tranibor_adapters.github.changes import GitHubChanges
from tranibor_adapters.github.client import GitHubClient
from tranibor_adapters.tracker.github_events import parse_github_event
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
    ReviewState,
)

from ..base import RepoVisibility, readable, visibility_of

MARK_READY = """
mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { clientMutationId } }
"""

ENABLE_AUTO_MERGE = """
mutation($pullRequestId: ID!, $method: PullRequestMergeMethod!, $expectedHeadOid: GitObjectID!) {
  enablePullRequestAutoMerge(
    input: {pullRequestId: $pullRequestId, mergeMethod: $method, expectedHeadOid: $expectedHeadOid}
  ) {
    pullRequest { id number }
  }
}
"""


#: What GitHub answers when auto-merge cannot be enabled, and a direct merge is the way (S59-12).
AUTO_MERGE_REFUSED = ("Auto merge is not allowed", "clean status")


class GitHubScm(GitHubChanges):
    """The GitHub source control, through its GitHub App."""

    #: A merge names its commit: `expectedHeadOid` on the merge queue, `sha` on a direct merge.
    capabilities: frozenset[str] = frozenset({"merge_at_commit", "read_code", "search_code"})

    def __init__(
        self,
        client: GitHubClient,
        *,
        default_repo: str = "",
        merge_method: str = "SQUASH",
        use_merge_queue: bool = True,
    ) -> None:
        super().__init__(client, default_repo=default_repo)
        self.merge_method = merge_method
        self.use_merge_queue = use_merge_queue

    async def mint_token(self, repo: str, ttl_s: int, scopes: list[str]) -> str:
        """A repository token, short TTL, minimal permissions: what the runner receives (§2.4)."""
        if self.client.auth is None:
            if self.client.static_token:
                return self.client.static_token
            raise UpstreamError("github", "no App configured to mint a token")
        permissions = {k: v for k, v in RUNNER_PERMISSIONS.items() if not scopes or k in scopes}
        token = await self.client.auth.token_for(
            self.client._client, repo, permissions=permissions or RUNNER_PERMISSIONS, ttl_s=ttl_s
        )
        return token.token

    async def _contents(self, repo: str, path: str) -> Any:
        """The Contents API on the default branch: a list for a directory, an object for a file."""
        try:
            return await self.client.request("GET", f"/repos/{repo}/contents/{quote(path)}", repo=repo)
        except UpstreamError as exc:
            if exc.status_code == 404:
                return None
            raise

    async def read_code(self, repo: str, path: str) -> CodeFile | None:
        found = await self._contents(repo, path)
        if not isinstance(found, dict) or found.get("type") != "file":
            return None
        # Past 1 MB GitHub answers `encoding: none` and no content.
        raw = base64.b64decode(found.get("content") or "") if found.get("encoding") == "base64" else None
        return CodeFile(path=path, text=readable(raw), url=str(found.get("html_url") or ""))

    async def list_code(self, repo: str, path: str) -> list[CodeEntry] | None:
        found = await self._contents(repo, path)
        if not isinstance(found, list):
            return None
        return [CodeEntry(path=str(e["path"]), directory=e.get("type") == "dir") for e in found]

    async def search_code(self, repo: str, text: str, path: str) -> list[CodeMatch]:
        """GitHub's code search, held to `repo`: the text goes quoted, so a `repo:` or an `org:` written in
        it is text, and a result of another repository is dropped.

        GitHub's REST search does not index every repository: for one it does not cover it answers no result
        with `incomplete_results`, whatever the text (seen on 2026-12-17 on two private repositories of the
        organisation, while a third answered). That is raised as `CodeNotIndexed`, with the repository's files
        from its tree (one call), so the reader is told the contents were not searched."""
        words = " ".join(text.replace('"', " ").replace("\\", " ").split())
        place = f' path:"{path}"' if path else ""
        found = await self.client.request(
            "GET",
            "/search/code",
            repo=repo,
            params={"q": f'"{words}" repo:{repo}{place}', "per_page": 20},
            accept="application/vnd.github.text-match+json",
        )
        items = (found or {}).get("items") or []
        if not items and (found or {}).get("incomplete_results"):
            raise await self._not_indexed(repo, path)
        return [
            CodeMatch(
                path=str(item["path"]),
                url=str(item.get("html_url") or ""),
                excerpts=[str(m.get("fragment") or "") for m in item.get("text_matches") or []],
            )
            for item in items
            if str((item.get("repository") or {}).get("full_name") or "").lower() == repo.lower()
        ]

    async def _not_indexed(self, repo: str, path: str) -> CodeNotIndexed:
        """The files of the default branch under `path`, from its recursive tree."""
        tree = await self.client.request(
            "GET", f"/repos/{repo}/git/trees/HEAD", repo=repo, params={"recursive": "1"}
        )
        prefix = f"{path.strip('/')}/" if path.strip("/") else ""
        paths = sorted(
            str(entry["path"])
            for entry in (tree or {}).get("tree") or []
            if entry.get("type") == "blob" and str(entry.get("path") or "").startswith(prefix)
        )
        return CodeNotIndexed(paths, truncated=bool((tree or {}).get("truncated")))

    async def branch_exists(self, repo: str, name: str) -> bool:
        """True when `name` is a branch of `repo`. Only a 404 means absent: any other error (403,
        5xx) is raised, because an outage is not an absence."""
        try:
            await self.client.request("GET", f"/repos/{repo}/git/ref/heads/{name}", repo=repo)
        except UpstreamError as exc:
            if exc.status_code == 404:
                return False
            raise
        return True

    async def head_of(self, repo: str, branch: str) -> str | None:
        """The commit `branch` points at now, `None` when there is no such branch (ADR 0171). Any
        other error is raised: an outage is not an absence."""
        try:
            ref = await self.client.request("GET", f"/repos/{repo}/git/ref/heads/{branch}", repo=repo)
        except UpstreamError as exc:
            if exc.status_code == 404:
                return None
            raise
        sha = ((ref or {}).get("object") or {}).get("sha")
        if not sha:
            raise UpstreamError("github", f"the ref of `{branch}` names no commit")
        return str(sha)

    async def repo_visibility(self, repo: str) -> RepoVisibility:
        """Whether `repo` is public (TRANIBOR-1): `unknown` on any error, never raised."""
        try:
            found = await self.client.request("GET", f"/repos/{repo}", repo=repo)
        except (UpstreamError, httpx.HTTPError):
            return "unknown"
        if not isinstance(found, dict):
            return "unknown"
        if isinstance(found.get("private"), bool):
            return "private" if found["private"] else visibility_of(found.get("visibility") or "public")
        return visibility_of(found.get("visibility"))

    async def update_pr(self, ref: PrRef, body: str | None, draft: bool | None) -> None:
        payload: dict[str, Any] = {}
        if body is not None:
            payload["body"] = body
        if payload:
            await self.client.request(
                "PATCH", f"/repos/{ref.repo}/pulls/{ref.number}", repo=ref.repo, json=payload
            )
        if draft is False:
            pr = await self.client.request("GET", f"/repos/{ref.repo}/pulls/{ref.number}", repo=ref.repo)
            await self.client.graphql(
                MARK_READY,
                {"id": pr["node_id"]},
                repo=ref.repo,
            )

    async def comment_pr(self, ref: PrRef, body: str) -> str:
        """Comments on a PR. This is how the Atlantis orders (`atlantis apply`) go through."""
        comment = await self.client.request(
            "POST",
            f"/repos/{ref.repo}/issues/{ref.number}/comments",
            repo=ref.repo,
            json={"body": body},
        )
        return str(comment.get("html_url", ""))

    async def _commit_statuses(self, repo: str, sha: str) -> list[CheckRun]:
        """The commit statuses of `sha` as checks (S59-09). A CI that reports through the Statuses API
        rather than the Checks API — Tekton's `github-app-status`, Jenkins, most CIs outside GitHub
        Actions — was invisible: `ci_green` saw no check and waited for one forever. GitHub's combined
        status keeps the latest status of each context; `pending` is a check still running, `error` and
        `failure` a failed one. Every page is read; a read short of the announced count adds a check in
        progress (`_unread`), so that the CI is not judged on part of the statuses."""
        # 404: no endpoint; 403: an App installed without `statuses: read`. Either way the PR's check
        # runs still decide, as before this read existed (page 1 only: a later failure is raised).
        statuses, total = await self.client.paginate_object(
            f"/repos/{repo}/commits/{sha}/status", "statuses", repo=repo, first_page_tolerates=(403, 404)
        )
        checks: list[CheckRun] = []
        for status in statuses:
            state = status.get("state")
            checks.append(
                CheckRun(
                    name=status.get("context") or "status",
                    status="in_progress" if state == "pending" else "completed",
                    conclusion=None
                    if state == "pending"
                    else ("success" if state == "success" else "failure"),
                    url=status.get("target_url"),
                )
            )
        return checks + _unread(len(statuses), total, "statuses")

    async def get_pr(self, ref: PrRef) -> PrState:
        pr = await self.client.request("GET", f"/repos/{ref.repo}/pulls/{ref.number}", repo=ref.repo)
        sha = pr["head"]["sha"]
        check_runs, announced = await self.client.paginate_object(
            f"/repos/{ref.repo}/commits/{sha}/check-runs", "check_runs", repo=ref.repo
        )
        statuses = await self._commit_statuses(ref.repo, sha)
        reviews = await self.client.paginate(f"/repos/{ref.repo}/pulls/{ref.number}/reviews", repo=ref.repo)
        files = await self.client.paginate(f"/repos/{ref.repo}/pulls/{ref.number}/files", repo=ref.repo)
        return PrState(
            ref=PrRef(
                repo=ref.repo,
                number=ref.number,
                url=pr.get("html_url"),
                head=pr["head"]["ref"],
                base=pr["base"]["ref"],
            ),
            title=pr.get("title", ""),
            body=pr.get("body") or "",
            draft=bool(pr.get("draft")),
            merged=bool(pr.get("merged")),
            mergeable=pr.get("mergeable"),
            head_sha=sha,
            checks=[
                CheckRun(
                    name=check["name"],
                    status=check.get("status", "completed"),
                    conclusion=check.get("conclusion"),
                    url=check.get("html_url"),
                )
                for check in check_runs
            ]
            + _unread(len(check_runs), announced, "check runs")
            + statuses,
            reviews=[
                ReviewState(
                    reviewer=(review.get("user") or {}).get("login", ""),
                    state=(review.get("state") or "commented").lower(),
                    body=review.get("body") or "",
                )
                for review in reviews
                if (review.get("state") or "").lower()
                in {"approved", "changes_requested", "commented", "dismissed"}
            ],
            files=[f["filename"] for f in files],
            labels=[label["name"] for label in pr.get("labels", [])],
        )

    async def request_review(self, ref: PrRef, reviewers: list[str]) -> None:
        if not reviewers:
            return
        await self.client.request(
            "POST",
            f"/repos/{ref.repo}/pulls/{ref.number}/requested_reviewers",
            repo=ref.repo,
            json={
                "reviewers": [r for r in reviewers if "/" not in r],
                "team_reviewers": [r.split("/")[-1] for r in reviewers if "/" in r],
            },
        )

    async def enqueue_merge(self, ref: PrRef, sha: str) -> None:
        """Merge the pull request at `sha`, the commit the gates judged (ADR 0171).

        Merge queue: `enablePullRequestAutoMerge` with `expectedHeadOid`, otherwise a direct merge
        with `sha` if the policy allows it. A head that is elsewhere is a `HeadMovedError` and
        nothing is merged; a pull request already merged at `sha` is left as it is, so a replayed
        merge is not a second one. The merge never goes out without the commit.
        """
        head = await self._pull_request_head(ref)
        if head["sha"] != sha:
            raise HeadMovedError("github", expected=sha, actual=head["sha"] or None)
        if head["merged"]:
            return
        if head["conflicting"]:
            raise MergeConflictError("github", base=head["base"] or None)
        if self.use_merge_queue:
            try:
                await self.client.graphql(
                    ENABLE_AUTO_MERGE,
                    {"pullRequestId": head["node_id"], "method": self.merge_method, "expectedHeadOid": sha},
                    repo=ref.repo,
                )
                return
            except UpstreamError as exc:
                # A repository that does not allow auto-merge (a private one without branch
                # protection), or a pull request already mergeable ("clean status"), refuses it: the
                # merge step runs after `ci_green`, so the pull request is merged directly (S59-12).
                if not any(reason in str(exc) for reason in AUTO_MERGE_REFUSED):
                    # GitHub words a stale `expectedHeadOid` as it likes: the head is read again.
                    moved = (await self._pull_request_head(ref))["sha"]
                    if moved != sha:
                        raise HeadMovedError("github", expected=sha, actual=moved or None) from exc
                    raise
        try:
            await self.client.request(
                "PUT",
                f"/repos/{ref.repo}/pulls/{ref.number}/merge",
                repo=ref.repo,
                json={"merge_method": self.merge_method.lower(), "sha": sha},
            )
        except UpstreamError as exc:
            # 409: "sha was provided and pull request head did not match" (GitHub's REST reference).
            if exc.status_code == 409:
                raise HeadMovedError("github", expected=sha) from exc
            # 405: "Pull Request is not mergeable", or "… has merge conflicts" (LEARNING-40, 17/12): the
            # `mergeable` GitHub computes lazily was not known yet when the head was read.
            if exc.status_code == 405 and "conflict" in str(exc).lower():
                raise MergeConflictError("github", base=head["base"] or None) from exc
            raise

    async def _pull_request_head(self, ref: PrRef) -> dict[str, Any]:
        """The pull request's node id, the commit its head is at, whether it is merged, its base branch,
        and whether GitHub already knows it conflicts with that base (`mergeable_state` `dirty`; GitHub
        computes it lazily, so an unknown state is not a conflict)."""
        pr = await self.client.request("GET", f"/repos/{ref.repo}/pulls/{ref.number}", repo=ref.repo)
        return {
            "node_id": pr.get("node_id"),
            "sha": str((pr.get("head") or {}).get("sha") or ""),
            "merged": bool(pr.get("merged")),
            "base": str((pr.get("base") or {}).get("ref") or ""),
            "conflicting": pr.get("mergeable") is False and pr.get("mergeable_state") == "dirty",
        }

    async def compare(self, repo: str, base: str, head: str) -> DiffSummary:
        payload = await self.client.request("GET", f"/repos/{repo}/compare/{base}...{head}", repo=repo)
        return DiffSummary(
            base=base,
            head=head,
            files=[
                DiffFile(
                    path=f["filename"],
                    status=_map_status(f.get("status", "modified")),
                    additions=int(f.get("additions", 0)),
                    deletions=int(f.get("deletions", 0)),
                    patch=f.get("patch"),
                    old_path=f.get("previous_filename"),
                )
                for f in payload.get("files", [])
            ],
        )

    async def list_files(self, repo: str, ref: str, directory: str) -> list[str]:
        """The files of a folder on a branch (Contents API, a single level). An absent folder has no
        files; any other error is raised: a failure is not an absence."""
        try:
            entries = await self.client.request(
                "GET", f"/repos/{repo}/contents/{quote(directory.strip('/'))}", repo=repo, params={"ref": ref}
            )
        except UpstreamError as exc:
            if exc.status_code == 404:
                return []
            raise
        if not isinstance(entries, list):  # a file, not a folder
            return []
        return sorted(str(e["path"]) for e in entries if e.get("type") == "file")

    async def create_check_run(
        self,
        repo: str,
        sha: str,
        name: str,
        conclusion: str,
        summary: str,
        annotations: list[str] | None = None,
    ) -> None:
        """Check-runs `tranibor/scope` and `tranibor/evidence` (S3-05), and their former names."""
        await self.client.request(
            "POST",
            f"/repos/{repo}/check-runs",
            repo=repo,
            json={
                "name": name,
                "head_sha": sha,
                "status": "completed",
                "conclusion": conclusion,
                "output": {
                    "title": name,
                    "summary": summary,
                    "annotations": [
                        {
                            "path": path,
                            "start_line": 1,
                            "end_line": 1,
                            "annotation_level": "failure",
                            "message": "file outside the authorised perimeter",
                        }
                        for path in (annotations or [])[:50]
                    ],
                },
            },
        )

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> list[InboundEvent]:
        import json

        event = headers.get("X-GitHub-Event", headers.get("x-github-event", ""))
        delivery = headers.get("X-GitHub-Delivery", headers.get("x-github-delivery", ""))
        return parse_github_event(event, delivery, json.loads(body or b"{}"))

    async def test(self) -> dict[str, Any]:
        repo = await self.client.request("GET", f"/repos/{self.default_repo}", repo=self.default_repo)
        return {"ok": True, "repo": repo.get("full_name"), "default_branch": repo.get("default_branch")}


#: The name of the check that holds a pull request's CI pending when a list could not be read in full. It does
#: not start with the platform's own prefix, so it counts as the project's CI.
UNREAD_CHECK = "checks not fully read"


def _unread(read: int, announced: int | None, what: str) -> list[CheckRun]:
    """One check in progress when fewer items were read than the server announced, else nothing: the CI is
    judged on every check or not at all."""
    if announced is None or read >= announced:
        return []
    return [CheckRun(name=UNREAD_CHECK, status="in_progress", details=f"read {read} of {announced} {what}")]


def _map_status(status: str) -> str:
    return {"added": "added", "removed": "removed", "renamed": "renamed"}.get(status, "modified")
