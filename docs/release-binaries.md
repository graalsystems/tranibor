# Building a release's binaries before the tag

Read this to tag a version without waiting for macOS runners, or when one binary of a release got no runner.
The decision is [ADR 0377](adr/0377-the-release-s-binaries-may-be-built-before-the-tag-and-only-the-api-image-waits-for-them.md).

A release holds nine native binaries: five of the CLI, four of `tranibor-outpost`. `release-binaries.yml` builds
and smoke-tests them. Run before the tag, it spares the release the wait; not run, the release builds them itself.

## Build ahead

1. Merge the version commit (`tools/bump_version.py`), note it, and give it a branch of its own, so that a later
   merge does not move it:

       sha=$(git rev-parse origin/main)
       git push origin "$sha:refs/heads/release/X.Y.Z"

2. Build the nine on it:

       gh workflow run release-binaries.yml --ref release/X.Y.Z

3. Ask what a release of that commit would take. This is the script the release runs:

       python3 tools/release_binaries.py plan --commit "$sha" --repository <owner>/<repository>

   It ends with `missing=none` when all nine are there, or names the others and says why (`queued in run …`,
   `failure in run …`).

4. Tag **that commit**, within seven days:

       git tag -a vX.Y.Z -m "vX.Y.Z" "$sha" && git push origin vX.Y.Z

A binary still being built when the tag is pushed is built a second time by the release: wait for
`missing=none`, or accept it. One more commit on the branch is another commit: start again at step 2.

## Try one binary again, alone

A macOS job that waits too long for a runner, or that GitHub gave up ("The job was not acquired by Runner"), does
not hold back the others: ask for that one in a run of its own, while the first run goes on.

    gh workflow run release-binaries.yml --ref release/X.Y.Z -f only=tranibor-macos-arm64

`only` takes `all`, `cli`, `outpost` or one of the nine names. The release takes each binary from the newest run
in which that binary's own job succeeded, whatever became of the rest of the run.

## The tag is already pushed

A job of the release's own run cannot be tried again before that run ends. Without waiting for it:

1. Build the missing binary as above, on a branch at the tagged commit, until `plan` says `missing=none`.
2. Once the release's other images and job images are published, cancel what is left of its run:
   `gh run cancel <run>`.
3. Run its planning job again, and with it every job that comes after:

       gh run view <run> --json jobs --jq '.jobs[] | select(.name == "binaries built ahead for this commit").databaseId'
       gh run rerun <run> --job <that number>

   `gh run rerun <run> --failed` is not enough: it keeps the first plan, and builds that binary again.

## What the release accepts

Only a file made by a successful job of `release-binaries.yml`, dispatched by hand in this repository, on the very
commit of the tag, and whose bytes have the digest GitHub announces. Never a pull request's, a fork's, the weekly
run's or another commit's. The checksums, the manifest and the cosign signature are made by the release itself:
[checking a download](cli.md) is the same whichever way a binary was built.

The operating system's signature (Authenticode, Apple) is put on when the binary is built. After adding a
certificate, build again before tagging.
