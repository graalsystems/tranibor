# TRANIBOR-3 — The merge commit carries the sign-off of the approver

- **Status**: proposed, 2026-12-31 (TRANIBOR-3)
- **Concerns**: the GitHub source control connector (`sign_off_merge`, `Scm.enqueue_merge(message=)`), the
  `enqueue_merge` activity, `post_decision`, the profile (`PUT /me/git-identity`), the approval and task screens.
  Relates to [ADR 0015](0015-ai-authorship-attestation.md) (who authors AI-written code) and
  [ADR 0171](0171-what-is-merged-is-what-was-judged.md) (a merge names the commit judged); replaces neither.

## Context

Many repositories ask for the Developer Certificate of Origin: a commit ends with `Signed-off-by: Name <email>`.
The runner's commits carry none and must not: a program cannot certify where a change comes from. The person who
approves the pull request can. The GitHub connector merged without a message, so the base-branch commit named
the bot only.

## Decision

1. **An option, off by default**: `sign_off_merge` on a GitHub source control connector. Off, the merge request is
   exactly the one sent before this decision.
2. **Who signs**: the people who approved the merge at the commit the merge names, one `Signed-off-by` line each,
   in order of approval (`decided_at`), a repeated identity once, at most 10 (past that the step refuses). The
   latest decision of a person at a commit counts: a later `reject` withdraws their line. Never the person who
   opened the work item.
3. **What an approval is**: a decision `approve` or `complete` whose transition leads directly into a state from
   which a `does: merge_pr` transition leaves (`services/merge_sign_off.guards_the_merge`). At that moment, and
   only with the option on, `post_decision` reads the pull request's head from the forge and keeps
   `approved_commits {repository: sha}`, `approver_user_id` and `approver_is_service` in the request's `decision`
   (free JSON, no migration). At merge time an approval signs only if its commit is the one the merge names: an
   approval of an earlier commit signs nothing.
4. **A rule never signs**: an approval by a rule, a policy, a machine account or `decided_alone` adds no line.
   Option on and no person approved at this commit: `SignOffMissing`, non-retryable, nothing merged.
5. **Identity**: the Git identity the person declared (`git_name`, `git_email`, `PUT /me/git-identity`, with
   `git_identity_declared_at`), set only by the person with their own session (no administrator override, a
   certificate is personal). The account e-mail and display name are never a fallback. Name and e-mail contain no
   newline, `<`, `>` or control character and are bounded, which stops a forged trailer. Without an identity,
   approving is refused (422, naming the profile page); one cleared after the approval refuses the merge with
   `SignOffMissing`, naming the person.
6. **Merge methods**: `SQUASH` and `MERGE` carry the message (title, ` (#n)` for `SQUASH`, the forge's trailers,
   a blank line, the sign-off lines). `REBASE` has no message: refused with the option, at save and at merge.
7. **Merge queue**: GitHub's `enablePullRequestAutoMerge` has `commitHeadline` and `commitBody`
   (`EnablePullRequestAutoMergeInput`), but the implementer could not read GitHub's documentation (no network in
   the sandbox), so that a queue honours them is **not established**. The option therefore refuses
   `merge_queue: true` (the connector's default), at save and at merge. To lift it, cite the page and prove a real
   queue merge, then amend this decision.
8. **Connectors**: GitHub only. GitLab and Azure Repos declare no `merge_sign_off` capability: saving the option
   there is 422, and a merge reaching them with a message raises a typed, non-retryable error. A GitHub merge
   with the option on and no message is refused by the connector itself.

## Threat model

Account data crosses into a possibly public, irrevocable commit. Only the declared identity is published. Service
accounts never sign. The approver is read by user id. Residual risk, accepted: a person can declare another's
identity; the declaration is their own certification, audited with author and date. Verifying identity
(GPG, SSO) is out of scope.

## Consequences

Rollback: turn the option off per connector, or revert; the three nullable columns are harmless. Sign-offs already
merged stay: they are those people's certifications.
