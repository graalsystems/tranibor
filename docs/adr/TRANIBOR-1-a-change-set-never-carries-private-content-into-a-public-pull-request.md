# TRANIBOR-1 — A change set never carries private content into a public pull request

- **Status**: proposed, 2027-01-01 (TRANIBOR-1); amended 2027-01-02 by point 7 (#4087)
- **Concerns**: `open_pull_request` (`plugins/software-delivery/.../source_control.py`), `ScmAdapter`
  (`connectors/base.py`) and its GitHub, GitLab, Azure Repos and fake adapters; extends
  [ADR 0275](0275-a-work-item-changes-any-of-its-projects-repositories.md) (decision 10 is revisited in point 4)

## Context

A project can hold public and private repositories, and one work item can change several of them (ADR 0275).
Nothing distinguishes the two. Read in the code:

- `open_pull_request` builds ONE body (`_pr_body`: the specification and every other document section) and
  gives it to every member's pull request.
- `_cross_links` appends to every body the name, branch and pull request of every other member: the public
  pull request names the private repository.
- `item.title` is the title of every pull request.
- `NamedRepository` and `RepoConfig` carry `access` and nothing about visibility; `ScmAdapter` cannot ask the
  forge.
- The only guard is the marked work item's (`_withheld_pr_body`), all-or-nothing and unrelated to visibility.

So a work item over a public and a private repository publishes the private part of its specification, and
the private repository's name and pull request, on the public pull request. Today a project that mixes both
must give up on multi-repository work items (`delivery.work_item_scope: primary`).

Trust boundary: the platform's workspace (reads every repository) to a forge readable by anyone. Actors: the
agent (may have read private content), the project owner (declares), the forge (answers, or fails, or stalls).

## Decision drivers

- A public pull request never carries text derived from a member that may be private.
- Not knowing is not knowing private: a forge that fails must neither leak nor be trusted.
- A work item on one repository behaves exactly as today; so do sets that are public or private throughout.
- The smallest slice closes the pull request's body and cross-links, with no contract change (ADR 0001).

## Decision

### 1. How the platform knows a repository is public: both, failing closed

Each member has a visibility: `public`, `private` or `unknown`.

- **Read from the forge** (`repo_visibility(repo)`, an optional call of the SCM adapters, built in the first
  slice). GitHub reads `private`/`visibility`, GitLab `visibility` (`internal` is private), Azure Repos the
  project's `visibility`. Any error, timeout, 404, unrecognised word, missing token or an adapter without the
  call is `unknown`.
- **Declared in the project** (`visibility: public|private` on a repository): a later `contract-change` PR,
  not built here. A declaration can only tighten: if either source says public, the member is public.
- `unknown` is never assumed private and never assumed public; the rule below handles it.

Rejected: *declared only* (drifts when a repository goes public; a forgotten declaration leaks), *forge only*
(no way to override a forge that cannot answer), *private by default* (the leak itself: an all-public project
would lose nothing, but a public repository taken for private receives the full text), *unknown treated as
public everywhere* (redacts the unknown member's peers' text even when the peer is the only one that matters,
and hides that the forge failed).

### 2. What a public pull request says when the set holds a non-public peer

One rule. A member gets the **minimal** title and body, with no cross-links, if and only if
(a) the change set has two members or more, (b) the member is `public` or `unknown`, and (c) at least one
OTHER member is not known `public`. Every member counts: merged, read-only, not pushed, with no row yet.
Otherwise the member gets today's title, body and cross-links.

- **All known public** → (c) never holds → today's text: nothing to protect.
- **All known private**, or one member → (b) never holds, or (a) fails → today's text.
- **Mixed** → the public member is minimal; the private one keeps its full body and links (it may name the
  public one).
- **All unknown** → every member has a non-public peer → every member is minimal (safe, less informative).
- **Unknown + known public** → the public one is minimal (the unknown one may be private); the unknown one
  keeps today's text (its only peer is public).
- **Unknown + known private** → the unknown one is minimal; the private one is full.

The minimal title is the tracker key; the minimal body is the work item key, the withheld notice and the
console link (the shape of `_withheld_pr_body`). The minimal text is handed to the forge by the call that
opens the pull request, not only by the later `update_pr`, so a failing update publishes nothing private.
A marked work item keeps its own choice of body, and an exposed member still drops the cross-links.
Titles already published are NOT retracted: a pull request open before the deploy keeps its title
(`open_pr` never rewrites one); only bodies are rewritten.

Rejected: *one body with private sentences masked* (the platform cannot tell which sentences of a
specification concern which repository), *a per-member specification* (needs authoring the platform cannot
check), *refusing mixed change sets* (defeats ADR 0275).

### 3. The other texts that reach a public repository

Audited; none is closed by this decision's first slice:

| Text | Can it carry the specification or a private name? | Decision |
|:--|:--|:--|
| Pull request title | Yes (`item.title`) | Closed by the rule; titles already published are not retracted. |
| Pull request body, cross-links | Yes | Closed by the rule. |
| Branch name | No: `tranibor/<key>` carries no repository name | None. |
| Commit messages | Yes: agents write them | Follow-up: redaction or a gate on a public member of an exposed set. |
| Check runs | Possibly (summary text) | Follow-up. |
| `comment_pr` (`_conflicted`, `_stopped`) | Possibly: conflict and stop text | Follow-up. |
| `request_review` (reviewer names) | Names only, no specification | Follow-up, to audit. |

The tracker key may itself name a private repository when the tracker is a private repository's issues; the
follow-up on titles decides whether the minimal title must then be a neutral label.

### 4. The default scope and the console

`delivery.work_item_scope` stays `all`: flipping it silently changes existing projects. A mixed or
unknown-visibility project gets a warning on the work item and in `docs/deployment.md`. The console shows each
repository of a work item with its visibility and access, and lets a person narrow them (ADR 0275 decision 10
revisited): a follow-up. Rejected: *default `primary`* (silent change), *refusing mixed projects*.

### 5. An agent that read a private repository and writes a public one

Allowed only with a guarantee: a gate reads the public member's diff against the content read in the private
members, and stops the run when they overlap. It is a follow-up; until it exists the pull request's title and
body are the only closed channel and commits, comments and check runs are open (point 3). Rejected: *forbid
it* (defeats multi-repository work), *trust the agent* (ADR 0010: a guarantee is measured, not promised).

### 6. Bounds on the forge call

One `repo_visibility` call per member per run, concurrent, each bounded by a 5 s timeout
(`VISIBILITY_TIMEOUT_S`); a timeout or any exception is `unknown`, and the activity completes. No cache across
runs: a repository can change visibility. A one-member set makes no call.

### 7. Amendment of 2027-01-02: no public repository gets the documents (#4087)

Decided by the product owner. Point 2 protected a private peer only: a work item on one public repository still
published its whole specification, which was written for the people who approve it. Found in production, where
it also replaced the description a person had written.

| The repository | Title | Body |
|:--|:--|:--|
| known private | the work item's | the documents, and the links (as before) |
| public or unknown, every other member known public, or no other member | the work item's | the key, a summary, the console link, and the links to the other pull requests |
| public or unknown, another member not known public | the key | the minimal text of point 2 |

- **The summary** is the first line of what the first successful coding step said it did, 300 characters at most.
  Its start is already the subject of the commit pushed to the same branch. Without one, the body has none.
- **Somebody else's description stays.** Every body the platform writes starts with `Work item: <key>`. A pull
  request found open with another text, because a person opened it or rewrote it, keeps that text; the other
  effects of the step (ready for review, reviewers) still apply. An empty description is filled.
- So a set of one now makes one `repo_visibility` call, and points 2 and 6 no longer exempt it.

Rejected: *a project setting for the full text on a public repository* (nobody asked for it; it can come later),
*the release notes as the summary* (most workflows write none before the merge), *no summary* (a reader of the
repository would learn nothing from the pull request).

## Consequences

- A multi-repository set whose forge calls fail now gets the minimal text: safe, less informative. A rise in
  `repo_visibility_unknown` log lines means a forge or token problem, visible as redaction, never as a leak.
- One extra bounded forge call per member per run.
- Not closed: commits, comments, check runs, review requests, the diff gate, declared visibility, the console,
  titles already published.
- Rollback: revert the slice; no data, schema or contract migration; bodies regenerate on the next replay.
