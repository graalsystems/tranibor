# ADR 0375 — A release needs a complete green run of the full CI on its commit

- **Status**: accepted, 2026-12-27 (proposed 2026-12-24)

## Context

`release.yml` started on any `v*.*.*` tag and never read what the CI said. A push to `main` runs only the
jobs its paths call for, a later merge does not replay them, and a full run happens every three hours or
on demand. Versions were therefore published from commits no full run had ever tested, and from commits
whose tests had failed.

## Decision

1. The release starts with a gate, `tools/release_gate.py`, which every other job comes after.
2. It passes when the tag's **exact commit** has a run of `ci.yml` of a full event (`schedule`,
   `workflow_dispatch`, `merge_group`) that completed with `success`, whose `ci-ok` job succeeded and whose
   every job succeeded, or was skipped and is one a full run may skip (`images`, and the jobs a repository
   variable switches on). A test holds that list to `ci.yml`.
3. A push or pull-request run never counts. A cancelled, running or absent run does not count.
4. **Emergency path**: an annotated tag whose message holds `Release-Without-Full-CI: <reason>` is released
   whatever the CI says. The release page opens with the reason and the state of the CI.

Nothing here needs a repository setting or a branch rule: it is a job of the release itself.

## Consequences

- A release now waits for a full run of its commit (about an hour when runners are free), or says why not.
- A job that cannot finish (a runner that never comes) turns the full run red and blocks releases until
  it is fixed or the emergency path is taken. This is intended: the alternative is not knowing.
- Whoever can push a tag can take the emergency path. The gate is a guard against haste and oversight, not
  against a maintainer.
- A release built from a tag made before this record has no gate: the workflow that runs is the tag's own.

## Alternatives discarded

- **Branch protection or a required status**: a repository setting, outside the code, and it guards merges,
  not tags.
- **Waiting inside the release for the CI to finish**: it holds a runner for an hour and hides a red CI
  behind a slow release.
- **Counting a push run**: it says nothing about the jobs its paths left out.
