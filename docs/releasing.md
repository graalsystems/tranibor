# Releasing a version

Read this to tag a new version, or when the job `the tag's commit passed the full CI` of a release is red.

## The usual way

The gate (ADR 0375) asks for a complete, successful run of the **full** CI on the exact commit of the tag.
A push to `main` does not count: it runs only the jobs its paths call for.

1. Bump the version (`tools/bump_version.py`), merge, and note the commit: `sha=$(git rev-parse origin/main)`.
2. Give that commit a branch of its own, so that later merges do not cancel or move its run, and ask for
   the full run:

       git push origin $sha:refs/heads/release/X.Y.Z
       gh workflow run ci.yml --ref release/X.Y.Z

3. Once it is green, tag that commit. The release checks the run itself before it builds anything:

       git tag -a vX.Y.Z -m "vX.Y.Z" $sha && git push origin vX.Y.Z

   The same check can be run by hand on any pushed tag:

       python3 tools/release_gate.py check vX.Y.Z --repository <owner>/<repository>

A scheduled full run that happened to be on the tag's commit counts too.

## The release is refused

The job says why. Nothing was built or published.

| It says | Do |
| :-- | :-- |
| `no full run` | steps 2 and 3 above, then `gh run rerun <release run id> --failed` |
| `is in_progress` / `is queued` | wait for the run to end, then re-run the failed jobs of the release |
| `ended failure`, with job names | a flaky job: `gh run rerun <ci run id> --failed`; a real failure: fix it and release a new version |
| `ended cancelled` | the run was stopped before its verdict: `gh run rerun <ci run id> --failed`, wait for green, then re-run the failed jobs of the release |
| `the tag moved` | somebody re-pushed the tag while the release ran: check which commit is meant |

If the **release** run itself was cancelled, `gh run rerun <release run id>` starts it again: the gate reads the CI
once more. Whether the version is on `main` or on a `release/X.Y.Z` branch changes nothing: the commit counts.

## Releasing without a green CI

For a fix that cannot wait, such as a security fix or nobody being able to sign in. The tag must be
**annotated** and its message must hold the marker and a reason:

    git tag -a vX.Y.Z $sha -m "vX.Y.Z" -m "Release-Without-Full-CI: nobody can sign in since vX.Y.W, one-line fix"
    git push origin vX.Y.Z

**The reason is public**: it is in the tag and at the top of the release page. For a security fix, keep it
neutral ("security fix, details after the upgrade window") and never describe the weakness, its location or
how to use it: the details belong in the private advisory.

A tag already refused published nothing: delete it (`git push origin :refs/tags/vX.Y.Z`) and push the
annotated one. The release page opens with the reason and what the CI said at that moment. Then run the
full CI on the commit anyway, and fix what it finds.

## After an upgrade: four real journeys

Run them on an instance that has just been upgraded, before the version goes further:

    export TRANIBOR_TOKEN=...   # a personal API token of scope `*`
    make upgrade-journeys URL=https://console.example.org PROJECT=org:project

They check that the sign-in page answers and the token names a person, that a new discussion answers a
question, that an artifact opens with its content, and that a work item leaves its first state. They need:
an assistant available to that person, one artifact of theirs or shared with them, and a **project made for
this**: each run leaves one stopped work item there, and spends what one question and the start of one stage
cost. The identity provider's own sign-in page is not exercised: sign in once in a browser. A journey that
fails is a reason not to take the version to the next environment.
