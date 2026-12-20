# 0315 — A merge refused on a conflict follows the workflow, and the next step resolves it

- **Status**: proposed, 2026-12-17 (a real project's work item stopped at its merge on 2026-12-17)
- **Concerns**: `MergeConflictError` (`tranibor_adapters.errors`); the SCM connectors' `enqueue_merge` (GitHub,
  GitLab, Azure Repos, the fake); the `enqueue_merge` activity and the `merge_conflict` document
  (`source_control.py`, `dsl/flow.py`); the interpreter's merge (`interpreter_parts/system.py`, marker
  `merge-conflict-follows-on-fail`); the stage input's declared inputs (`activities/stage.py` `held_inputs`); the
  runner's workspace (`Workspace._merge_the_base`, `fetch_base`, `brought_from_the_base`, `commit`,
  `_carry_the_kept_tree`), its scope check (`check_scope`) and its `conflicts` check; builds on [ADR 0171](0171-what-is-merged-is-what-was-judged.md)

## Context

A work item's pull request was approved by a maintainer, its CI green, its gates passed. Its merge transition asked
GitHub to merge it, and GitHub answered `405 {"message": "Pull Request has merge conflicts"}`: two other work items had
merged into `main` in the meantime, one of them rewriting the same test file. The activity raised the forge's error as
it was; its retries spent, the interpreter **failed**. The console showed "This work item is dead": nothing would move
until a person merged `main` into the branch by hand, resolved the conflict, pushed, and restarted the interpreter
(`mark_agent_ready`, then `rerun_stage`).

On a project where agents carry several work items at once, a branch that falls behind `main` and conflicts with it is
the ordinary case, not an incident. The workflow already says where a failed merge goes (`on_fail` of the merge
transition: a step that repairs the CI), with a bounded number of attempts and an escalation; the conflict simply never
reached it. And no step could have resolved it anyway:

- nothing told the step why the work item came back;
- the runner commits the tree the agent leaves as one commit on the work branch. Had an agent merged `main` in its own
  copy of `.git` (which the runner never reads, ADR 0146 §5), the runner's commit would have carried every file `main`
  brought as if the work item had written it: the scope guarantees and the runner's own scope check would have refused
  or reverted them.

## Decision

1. **A conflict is a typed refusal.** Each SCM connector names it: GitHub when the pull request reads
   `mergeable: false, mergeable_state: dirty`, or when the merge answers 405 with a conflict (GitHub computes
   `mergeable` lazily); GitLab on `has_conflicts` or `detailed_merge_status: conflict`; Azure Repos on
   `mergeStatus: conflicts`. It is a `MergeConflictError`, naming the base branch. Nothing is merged.
2. **The platform writes the conflict where the next step reads it.** The `enqueue_merge` activity writes the work
   item's `merge_conflict` document (the pull request, the base branch, the judged commit, what to do), then raises a
   non-retryable `MergeConflict`. A merge that goes through erases the document. The document's origin in a workflow's
   flow is `platform`.
3. **The interpreter judges it as a failing guarantee.** `MergeConflict` is a failing `mergeable` outcome of the merge
   transition: the work item follows `on_fail`, its attempts counted, and escalates to `escalate_to` once they are
   spent, as for a red CI. Behind the marker `merge-conflict-follows-on-fail`: a history recorded before it replays as
   it was.
4. **A step that declares `inputs: [merge_conflict]` starts with the base branch merged in.** The orchestrator lists
   `merge_conflict` among the stage input's inputs only while the work item holds one, so the step merges only after a
   refused merge. The runner then merges the base branch into the work branch before the agent starts — fetching the
   whole history if the shallow one does not reach the commit both share — and records the merge as its own commit:
   as git makes it without conflict, or with git's conflict markers in the conflicting files. The run starts at that
   commit, so the run's diff is the resolution alone; the base branch's changes come in with the merge commit and are
   charged to nobody. The task names the conflicting files. Never a rebase: nothing already pushed is rewritten.
5. **A marker left is a red check.** While a conflicting file still carries `<<<<<<< ` or `>>>>>>> `, the runner's
   `conflicts` check fails. It is handed back to the agent like a red test, even if the agent changed nothing.
6. **What the base branch brought in is charged to no run, whoever merged it.** An agent may bring the base into
   the work branch itself during a run — a merge or a rebase in its own copy of `.git`, as its plan says — and the
   runner then measures, from the commit the run started at, every file the base changed. Before the scope check
   reverts anything, the runner fetches the base again (the agent's fetch never reaches the runner's repository)
   and leaves to the base every changed file that the tree holds exactly as a base the work branch did not hold
   when the run started — the same bytes (a link: the same target), or absent from both — the base as the run
   started or as just fetched. A branch that already held that base gives none: a file put back to its content
   undoes earlier work, which is the run's. Such a file is neither out of scope nor reverted; the journal lists them
   (`scope.from_base`). A file the agent changed on top of the base's version is the run's and is judged as before,
   as is every file the base did not touch. In a scope of several repositories (ADR 0275) each `write` member is
   compared with its own base; a `read` member is never changed, whoever brought the change.
7. **The run's commit records the base it brought in, and only then.** The runner commits the agent's tree on the
   work branch; when that tree holds the base's changes, the commit is a merge whose parents are the work branch's
   head and the base commit, so the work branch shares the base's history and the pull request (`<base>...<work>`),
   the change-size gate and the `diff` artifact show the run's work alone, not every file of the base's again. A base
   commit counts — the base as fetched first, then as the run started — when the head does not already hold it and
   every file it changed since the commit both share is, in the tree, either its version (or absent from both) or
   changed by the run from both the shared commit's and the head's version (edited or resolved on top of the base).
   One such file still at its earlier version means the base was not merged: no merge is claimed, since a false
   parent would make a later merge drop the base's changes, and the commit is an ordinary one as before. The base is
   fetched before the commit when the scope check did not fetch it. The journal says it (`git.base_merged`: the base
   and the commit). In a scope of several repositories each `write` member's commit follows the same rule with its
   own base; a `read` member is never committed.
8. **A tree kept from an earlier attempt is carried onto the branch's head, never committed over it.** A run that
   asks a person a question waits in its sandbox and resumes in the same volume once answered, often hours later and
   in a new pod; a replay finds the volume an earlier pod left. The runner then points the work branch at its head as
   the remote has it now and keeps the tree as it is (`Workspace._point_at`). When the branch moved in between —
   `main` merged other work, and a branch never pushed starts from `main` — that tree still holds every file as it
   was when the attempt started, and committing it put those old files back on the new head: on 2026-12-20, in the
   `learning` project, `2886ccd` (LEARNING-173, resumed at 11:54 from a run started at 09:17) and `918a7ea`
   (LEARNING-182) deleted work merged in between. The runner now records the commit the tree starts from beside it
   (`.tranibor/start_commit`, a runner file never committed) and, on a kept tree, reads it — its own git directory
   first when that outlived the attempt. Each file the branch changed since that commit is taken from the head when
   the tree holds it as it was at the start, kept when the tree already holds the head's version, and merged as text
   (`git merge-file`) when the run changed it too. A file git cannot merge (a conflict, a binary, a link) refuses
   the preparation before anything is written: the run's work stays in the volume and the stage runs again from the
   branch as it is. A start that is not recorded (a tree a runner before §8 left) or cannot be fetched is not
   refused: a resumed run that fails its preparation posts no result, its attempt fails, and the attempt an
   answer grants is then spent, so the work item would park again for a person. The tree is discarded instead —
   the work branch checked out fresh over it, the run directory (journal, agent session) and ignored files kept —
   and the run goes on from the branch as it is (`run.kept_tree_discarded`). Never a rebase of anything pushed,
   and never a merge commit: the run's commit has the head as its only parent and the run's own changes as its diff.
   The backend's files (`.mcp.json`, the scope hook) an earlier attempt left in the tree are excluded again: the
   runner's exclusions live in its git directory, lost with the pod, and a backend never overwrites a file already
   present, so they were committed (both commits above carry `.mcp.json` and `.tranibor/hooks/check_scope.sh`). A
   backend file present that the repository does not track is now no file of the project's: it is written again
   and excluded.

A workflow opts in by giving its merge transition an `on_fail` to a step that declares `inputs: [merge_conflict]` and
whose agent knows what to do with it (its instructions read `{{ inputs.merge_conflict }}`). A workflow that does not
keeps its `on_fail` as it is: the work item no longer dies, it follows `on_fail` to whatever step it names, and
escalates once the attempts are spent.

## Consequences

- A work item whose branch conflicts with `main` comes back to a step, then to its pull request's approval if the
  workflow asks for one there, instead of standing dead. The branch's history keeps a merge commit, and, after a
  conflict, a commit with markers followed by the resolution; a squash merge folds both.
- The merged branch changes the pull request's head: the gates judge the new head (ADR 0171), and a person who
  approved the pull request approves it again where the workflow routes it back through an approval.
- A change of several repositories (ADR 0275) is not merged by the runner: its members merge one by one, and a forge's
  refusal there keeps its own handling (`PartiallyMerged`).
- A head that moved after the gates (`HeadMoved`, ADR 0171) still stops the interpreter; it is not a conflict and is
  not changed here.
- A run whose agent merged or rebased onto the base no longer has the base's files reverted, nor stops to ask a
  person how the branch should receive them (§6). A base that cannot be fetched again, or whose history the runner
  cannot connect to the run's start, attributes nothing: the check is as strict as before.
- Such a run's commit is a merge with the base (§7): its pull request no longer counts the base's files, nor fails
  the change-size gate on them. A run that brought the base in but put one of the base's files back to its earlier
  version commits as before, the base's files charged to its diff. A commit costs one more fetch of the base when
  the scope check made none.
- The same holds for the `scope_respected` gate the orchestrator judges after a run (2026-12-20): a person who
  merges or rebases the work branch onto the base once the last run ended pushes the base's files between that
  run's start and the judged commit. The gate keeps, of what the run is measured to have written, only the files
  the work item's own diff against the base still holds; a file the branch no longer changes against the base is
  charged to no run. A file the run wrote out of scope and that still differs from the base fails as before.
- A run resumed after a person's answer, or replayed on a kept volume, whose branch moved meanwhile commits its own
  changes on the new head (§8); a file both it and the branch changed on the same lines fails the preparation
  (`clone`) instead of reverting the branch's work. A run suspended under a runner older than §8 and resumed after
  the upgrade loses what it wrote in the repository's files before its question: it goes on from the branch as it
  is, with its conversation and journal.
