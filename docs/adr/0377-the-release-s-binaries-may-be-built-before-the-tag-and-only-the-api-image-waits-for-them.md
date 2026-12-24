# 0377 — The release's binaries may be built before the tag, and only the API image waits for them

- **Status**: proposed, 2026-12-24 (the product owner's request of the same day)
- **Concerns**: `.github/workflows/release.yml`, `release-binaries.yml`, `cli-binaries-weekly.yml`,
  `tools/release_binaries.py`; amends the last consequence of
  [ADR 0151](0151-the-cli-ships-as-native-binaries.md) ("the release's images wait for the five binaries")

## Context

A release builds nine native binaries, each on a runner of its own system. On v0.34.5 the Linux and Windows
ones took 12 to 27 minutes, the two macOS Intel ones 48 and 65, and a macOS arm64 one was given up by GitHub
after 18 minutes without a runner. A run's failed job can only be run again once the whole run has ended, so
that one cost an hour more; v0.34.4 had the same. Meanwhile the eleven images waited, though only the API's
carries the binaries.

## Decision

1. **One build, one file.** `release-binaries.yml` builds, signs for the operating system when the certificates
   exist, smoke-tests and keeps the binaries. A person dispatches it on the version commit before the tag, all
   targets or one; the release and the weekly run call it. The targets are listed in
   `tools/release_binaries.py`.
2. **The release takes what exists for exactly its commit and builds the rest.** A Linux job decides, because a
   macOS job cannot skip itself before it has a runner. It accepts only the artifact of a **successful job** of
   a `workflow_dispatch` run of that file, in this repository and from no fork, whose head SHA is the tagged
   commit, and checks the bytes against the digest GitHub announces. A doubt, or an API that does not answer,
   means "build it". It alone has `actions: read`.
3. **What the user verifies does not change.** Checksums, manifest and cosign signature are made by
   `release.yml` on the tag, for the files built ahead too: a keyless certificate names the workflow file that
   asks for it.
4. **Only the API image waits for the binaries.** It has a build and a manifest job of its own, whose steps are
   those of the others (YAML aliases). The chart, the release page and what follows wait for every image, the
   API's and the job images included.
5. **The tag is checked against the commit's version first.** The binaries' smoke test used to be what refused a
   wrong tag before any image was pushed; the images no longer wait for it.
6. **Nothing is ever a skipped job.** GitHub skips whatever comes after one unless each `if` says otherwise,
   and such an `if` would also run after a refused check. With nothing to build, the matrix has one Linux row
   that does nothing.

## Consequences

- Built ahead, the release no longer needs a macOS or Windows runner before its images, chart and page. The
  desktop app still does, and nothing waits for it.
- Not built ahead, the binaries take the time they took, but the other images and the job images, the longest
  chain after them, are made meanwhile: on v0.34.4 that chain took 32 minutes after the last binary, the API
  image, its manifest, the chart and the page about 10.
- A binary that fails now leaves ten images published and signed under the new version, their `X.Y` tag moved,
  without the API's, a chart or a release page. Nothing refers to them until the release is run again.
- Whoever can dispatch a workflow can build a binary the release takes, but only from the tagged commit's own
  files: the same person could already push the tag.
- A binary built ahead carries the certificates that existed that day: add one, build again.
- Files built ahead are kept seven days.

## Alternatives discarded

- **Binaries on every push to `main`**: nine builds, two hours of macOS runners, for each merge.
- **Reusing any earlier binary whose sources did not change**: it needs a list of what goes into a binary, wrong
  one day, and the version string is one of those things.
- **A job in the release that waits for a build ahead still running**: it holds a runner for an hour and
  brings back the wait.
- **Signing where the file is built**: the certificate would name another workflow and a branch, and every
  documented verification would fail.
- **One workflow file for both image jobs**: the same, for the images' signatures and the clusters' admission policy.
