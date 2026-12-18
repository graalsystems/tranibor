# 0317 — A change's size bound follows the work item's size, leaves generated files out, names its source and is told to the agent

- **Status**: proposed, 2026-12-17 (a defect found on an instance in service; amends the `delivery.scope` section
  of [ADR 0181](0181-the-contracts-speak-no-trade.md) C2)
- **Concerns**: `policy.schema.json` (`delivery.scope.max_diff_files`, `max_diff_lines`, `diff_exclude`),
  `stage-input.schema.json` (`delivery.diff_bound`), `tranibor_contracts.delivery` (`DiffBounds`, `DiffBound`,
  `declared_bound`), the gate `diff_size_max` and the `delivery` provider of the software-delivery plugin, the
  orchestrator's `prepare_stage`, the runner's `task.md`, the policy ceiling, the shipped workflows

## Context

A work item approved by a person at size L implemented its specification fully (migration, tests, docs) and was
refused by `diff_size_max` at "3244 lines changed > 3000". It went to `needs_human` and was offered abandonment
after the work was done and paid for. Three defects:

1. The count included generated files: 202 of those lines were a regenerated `uv.lock`. A `package-lock.json`
   alone can exceed the bound.
2. The bound ignored the work item's size. Budgets are per size (`budgets.ticket_usd: {S, M, L, XL}`); the
   diff bound was one number.
3. Nobody was told in advance: the agent's task did not state the bound.

A fourth came with the first remedy: raising the project's `delivery.scope.max_diff_lines` to 4000 changed nothing.
The workflow, copied from a shipped one, declared `{ name: diff_size_max, params: { files: 60, lines: 3000 } }`, and a
declaration that names its numbers is not held to the policy. The verdict did not say where its 3000 came from.

## Decision

1. **A bound by size.** `delivery.scope.max_diff_files` and `max_diff_lines` take a number, as before, or a table by
   size (`{S: 800, M: 1500, L: 4000, XL: 8000}`). A number holds for every size. A table is read as
   `budgets.ticket_usd` is (`PolicyEngine.budget_ticket`): the work item's size; no size, or a size the table leaves
   out, takes `M`; without `M`, the platform's bound (60 files, 3000 lines). A `diff_size_max` declaration may write
   a table too. The organisation's ceiling, one number, caps each size of a table.
2. **Generated files are not counted.** `delivery.scope.diff_exclude` names glob patterns whose files count neither
   in files nor in lines. Absent, the platform's lock files (`**/*.lock`, `**/uv.lock`, `**/package-lock.json`,
   `**/pnpm-lock.yaml`, `**/yarn.lock`, `**/poetry.lock`, `**/Cargo.lock`, `**/go.sum`); `[]` counts every file. A
   `**/` pattern also matches at the root. The provider hands the gate each file's lines.
3. **The verdict names its bound and its source.** Every detail says the bound, the size it was read for, where it
   comes from (`the policy's bound`, `the workflow's declaration`, or each number's source when they differ), the
   policy's own bound when the workflow's won, and what was left out:
   `3180 lines changed > 3000 for size L (the workflow's declaration; the policy says 60 files / 4000 lines);
   202 lines of 1 generated file not counted: uv.lock`.
4. **A number the workflow writes still wins over the policy**, and the shipped workflows that only restated the
   platform's bound (`dev-feature`, `advanced`, `default-simple`, and the `github-software-delivery` and
   `software-delivery-governed` templates) no longer write numbers, so the policy governs them.
5. **The agent is told.** A step that clones a repository carries `delivery.diff_bound` (`files`, `lines`, `size`,
   `exclude`) when its workflow declares `diff_size_max`: the declaration on the step's own transition, else the
   strictest of the workflow's others that let a change through (`files` above 0). The runner writes it in
   `task.md` under *Size of the change*, after the allowed and forbidden paths, with the files not counted and the
   instruction to say so (`needs_human`) before going over.

## Why the workflow's number wins

The other reading, "the policy wins whenever it is set", was weighed and refused. Every preset (`solo`, `team`,
`regulated`) writes `max_diff_files` and `max_diff_lines`, and the organisation's ceiling sets them when it clamps:
nearly every project's policy is "set". The policy would then silently loosen every workflow that is small on
purpose (a hotfix's 10 files and 300 lines, a vulnerability fix, a refactoring's 2000 lines) to the preset's 3000,
and an audit step's `files: 0`, which says the step changes nothing, to 60. A guarantee weakened at an upgrade,
without anyone touching a workflow, is more surprising than a bound that is too strict and says why. So the
precedence stays, the verdict and the agent's task say which number holds and what the policy says, and the
shipped workflows that had no reason to write a number stop writing one.

## Consequences

- A policy or a stage input that does not use the new keys is written byte for byte as before (`exclude_if`).
- A runner built before `delivery.diff_bound` refuses a stage input that carries it (`extra=forbid`): the runner
  image must be at least the platform's version. A personal runner on a person's machine must be upgraded too.
- A project whose workflow was copied with `files: 60, lines: 3000` keeps those numbers until someone removes them;
  the verdict now says so.
- `default-simple` had no line bound (`{files: 60}` left lines at 100 000); written without numbers it is held to the
  policy's lines (3000 by default) for new projects.

## Alternatives discarded

- **The stricter of the workflow and the policy.** It keeps every guarantee, but raising the policy still changes
  nothing for a copied workflow: the production case stays as it was.
- **Telling the agent through the context pack.** The context pack is memory, data and never instructions.
- **Excluding files in the workflow's declaration only.** The lock files are the same for every workflow of a
  project; the policy is where a project says what its tools generate.

## Not done

- A spec-writing step is told the bound (it clones the repository), but nothing yet warns when a specification's
  plan clearly exceeds it.
