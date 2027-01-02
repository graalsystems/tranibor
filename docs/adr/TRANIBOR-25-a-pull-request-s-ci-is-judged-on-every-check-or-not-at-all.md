# TRANIBOR-25 — A pull request's CI is judged on every check, or not at all

- **Status**: accepted, 2026-12-31
- **Concerns**: `GitHubScm.get_pr` and `GitHubScm._commit_statuses`, `GitHubClient.paginate_object`, the
  shared `Wire` fake (`paged`); builds on [ADR 0171](0171-what-is-merged-is-what-was-judged.md)

## Context

`ci_green` judges the checks `get_pr` returns. GitHub serves a commit's check runs and commit statuses
in pages (30 items by default) and announces the real number in `total_count`. The connector read one
page and dropped the count, so a check beyond the first page, running or failed, was never seen and the
guarantee could pass on a commit whose CI was still running. The existing `GitHubClient.paginate` could
not serve either read: it extends a list, and these answers are objects that hold one.

## Decision

1. A pull request's CI is judged on **every** check run and **every** commit status of its head commit.
   The connector reads page after page (`per_page=100`) until it has read the announced `total_count`.
2. Paging stops when the count is reached, on an empty page, or after 50 pages. A short page does not
   stop it while a count is announced (a server may serve fewer than asked). When no count is announced,
   the first short page ends it, as before.
3. When fewer items were read than announced, the connector does not guess: for each incomplete list it
   adds one check in progress named `checks not fully read`, whose details say `read N of M check runs`
   or `read N of M statuses`. The name does not carry the platform's own prefix, so it counts as the
   project's CI: the conclusion is `pending` and `ci_green` waits and reads again at the next evaluation.
4. A persistent mismatch keeps the pull request pending, as a CI that never answers does; the details
   name the numbers.
5. The 403 and 404 tolerance of the statuses read stays on the first page only. A failure on a later page
   is an `UpstreamError`.
6. A pull request with 30 checks or fewer produces the same checks in the same order as before.
7. `PrState`, `CheckRun` and the contracts do not change. The shared fake pages as GitHub does
   (`paged`), so a test can show a second page.

## Other forges

GitLab reads the merge request's latest pipeline as one aggregate check and lists no jobs. Azure Repos
reads the statuses of the current iteration in one call; this was not checked against a live server.
There is no Forgejo or Gitea SCM connector. Nothing changes there.

## Consequences

One more request per extra 100 checks, for each of the two lists. A count that cannot be reached holds
the guarantee pending instead of letting it pass on part of the checks.
