# 0402 — A step waits out a platform restart for its clone, its push and its result, and never says "done" when nothing was pushed

- **Status**: proposed, 2026-12-31 (TRANIBOR-23)
- **Concerns**: the runner's `Workspace.prepare`, `fetch_base` and `push` (`tranibor_runner.git_retry`), `Runner._deliver`,
  `_publish_scope`, `_push_member`, `_post` and `EventJournal`; `InternalClient.post_result` and `post_events`
  (`tranibor_tools_mcp.client`); `Exit.CLONE_UNREACHABLE` (36); the orchestrator's `_ended_without_a_result`.
  Builds on [ADR 0008](0008-idempotence-and-run-id.md) (a replay has no second effect) and
  [ADR 0315](0315-a-merge-refused-on-a-conflict-follows-the-workflow-and-the-next-step-resolves-it.md) §8 (the tree a replay keeps).

## Context

An agent runs in its own pod, so a rolling update of the platform does not stop it. Three calls the runner makes
once, at the start or the end of a step, fell on the restart and lost the step's work:

1. **The push** ran `git push` once. A push cut by the egress proxy (it cuts its open tunnels when told to stop) only
   appended "(push refused: …)" to the summary: the step stayed `done`, `delivery.commits` listed commits that never
   left the pod, and the next step found the repository unchanged.
2. **The clone and the fetches** were tried once. A cut base fetch ended the run with `Exit.CLONE_FAILED` (20), which
   counts as an attempt of the step although no agent started. Worse, an `ls-remote` that failed was read as "the work
   branch does not exist yet", and the fetch of an existing work branch was not checked: after a cut connection the
   run started from the base and its push later collided with, or overwrote, the earlier steps' work.
3. **The result and its journal copy** were posted once, and `EventJournal.flush` dropped a batch that failed. With the
   API down for a few seconds at that moment both were lost, and the run was closed "the runner ended without posting
   a result".

## Decision

1. **The network's failures are told from the forge's by the text.** Git exits 128 for everything, so
   `git_retry.classify` reads the output of a failed call. *Transient* (tried again): the runner's own timeout
   (exit 124), `Could not resolve host`, `Connection refused|reset|timed out`, `Failed to connect`, `RPC failed`,
   `early EOF`, `the remote end hung up unexpectedly`, `Received HTTP code 5xx from proxy after CONNECT`,
   `The requested URL returned error: 500|502|503|504` and their kin. *Refusal* (never tried again, and it **wins**
   when both kinds are in one output): `Authentication failed`, `returned error: 401|403|404`, `Repository not found`,
   `Permission denied`, `non-fast-forward`, `[rejected]`, `[remote rejected]`, `protected branch`, a hook that
   declined, `does not appear to be a git repository`. Anything else that fails is a refusal: an unknown failure is
   not looped on. Classification only reads text.
2. **How long.** `GIT_RETRY_DELAYS = (5, 10, 20, 30, 60, 60, 60, 60)` seconds: nine tries for a push, a clone or a
   fetch of the work, and a total budget `GIT_RETRY_BUDGET_S = 600`, checked before each new try. The tries' own
   timeouts (300 s for a push, 600 s for a fetch) count against it. The first try keeps its timeout whatever the
   budget says, so one try that hangs can still run past it: the budget bounds the retries, not the first try.
   `fetch_base`, which is tolerated when it fails and runs twice a step, has a shorter schedule, `(5, 10, 20)` over
   90 s, and keeps returning a string instead of raising. Each retry is journaled (`git.retry`: `phase`, `attempt`,
   `delay_s`, and the tail of the output, redacted of the run's token).
3. **A push that fails for good ends the step `failed`, `reason = "push_failed"`** (whether the forge refused it or
   the network cut every try). The summary ends with `(push failed: <tail>; nothing of this attempt is on the
   remote)` and `delivery.commits` is `[]`. Only a `done` result is changed: `needs_human`, `blocked` and an already
   `failed` result keep their status and reason, and only the summary gets the note, so a question or
   `tests_failed` is not lost. In a scope of several repositories every member is still tried, the step is `failed` if
   any member failed, the summary names each, and `delivery.repositories` lists only the members that left. A
   read-only violation keeps `reason = "scope"`, with both facts in the summary. The API's `failure_cause` folds
   `push_failed` into `agent`, which is right: it is not a platform answer.
4. **What a replay finds of the work.** The commits of the failed attempt exist only in the pod's workspace. The
   stage's next attempt starts from the work branch **as the remote has it**: the earlier steps' pushes, and the
   members of a scope that did leave. It does not find this attempt's unpushed commits, except where the workspace
   volume outlived the pod and `Workspace._check_out` keeps the tree as it does today (ADR 0315 §8). No new retention
   mechanism is built.
5. **A clone or a fetch the network cut through the whole schedule does not use up an attempt.** `prepare` ends with
   `Exit.CLONE_UNREACHABLE` (36); `await_run` closes such a run as `platform_error`, "platform error, retried: the
   repository's host could not be reached before the agent started", which the interpreter gives back as it does for
   exit 35, at most `PLATFORM_RETRIES` times, then it counts. A refusal (authentication, repository not found, a path
   that is no repository) keeps exit 20 and counts. The decision is taken in an activity, whose result the history
   records: no `patched` marker and no replayed history are needed. **A failed `ls-remote` or fetch of the work branch is
   an error, no longer "no branch"**: only a successful `ls-remote` that does not list the branch means the branch is
   not there yet.
6. **The result and the final journal batch wait for the API.** `InternalClient(..., delivery_retry_delays=…)`,
   `DELIVERY_RETRY_DELAYS = (3, 6, 12, 24, 30, 30, 30, 30)` seconds (about two and a half minutes), applies to
   `post_result` and to `post_events(patient=True)`; the runner's `platform_client` sets it, the sidecar's client
   does not (one try, as before), and the start-up schedule `RETRY_DELAYS` is untouched. A call is tried again on a 5xx
   and on a transport error only; any other 4xx fails at once. Posting twice has no second effect:
   - `POST /runs/{id}/result` answers **200 `already_recorded`** to a second call, or to one after the run closed,
     and changes nothing (the first writer wins, ADR 0142/0143);
   - `POST /runs/{id}/events` skips the `seq`s it knows and accepts a closed run's batch;
   - **a 409** on either route (an API older or newer than the runner) means the run is closed: there is nothing to
     post, it is not an error, and no `result.post_failed` is journaled.
   After the whole window the runner behaves as before (writes `result.json`, journals `result.post_failed`, exits 0).
7. **A journal batch that fails is kept.** `flush` makes one post; on a transport error or a 5xx the batch goes back in
   front of the buffer and leaves with the next one. After a failure nothing is posted for `JOURNAL_COOL_DOWN_S = 10` s,
   so `record` holds the agent up once per window, never once per event. The buffer is bounded at
   `MAX_BUFFERED_EVENTS = 2000`: past it the oldest events are dropped from memory and one `journal.events_dropped`
   line says how many (the local `transcript.jsonl` keeps every event). A 4xx drops the batch: it would never be
   accepted. The step's last flush, `drain`, is the same, tried again over the delivery schedule and ignoring the
   cool-down.

## Threat model

Tokens are touched (`security-by-design.md`, "What the threat model holds"). *Assets*: the run's git token (the
`http.extraHeader`, never on disk), the run token. *Actors*: the agent (reads the workspace, not the runner's memory),
a forge or a proxy that answers hostile text. *Boundary*: git's stderr crosses into the journal and the summary.
*Decisions*: every output kept in `git.retry`, `git.push`, `run.failed` or the summary goes through the run's
redaction, on the retry path too; the classifier reads text and never executes it; a retry re-sends the same header
and mints or logs no token; the schedule is bounded, so a forge that bans is not hammered without end.
*Accepted*: a push retried after a cut connection may find "Everything up-to-date", which is a success.

## Consequences

- A step that spans a restart of the egress proxy or of the API ends `done` with `git.retry` events, instead of
  losing its push or its result.
- **A visible change**: a step that used to end `done` with a push that failed now ends `failed`, `push_failed`, and
  counts an attempt. A stage that can never push now fails after its attempts instead of passing nothing downstream.
- **`Could not resolve host` is transient.** A mistyped repository host waits about five minutes per attempt, is given
  back up to `PLATFORM_RETRIES` times, and only then counts. Accepted: telling a mistyped host from a resolver that
  restarts is not possible from the text.
- A forge outage at the start of a run no longer lets it start from the base: it ends with exit 36 and is retried.
- Skew: an older orchestrator reads exit 36 as a plain failed run (an attempt, as today); an older runner never sends 36.
- Rollback is a revert: no migration, no contract, no data. Results and events already recorded are idempotent.

## Options not taken

- **A `fetch_result` on the k8s Job and sandbox executors.** The file of a finished pod cannot be read back, which is
  why the runner retries instead.
- **Keeping the unpushed commits of a failed attempt** (a bundle, a ref on the platform). Beyond ADR 0315 §8, and a new
  place where the work lives.
- **A new exit code for a result that could not be posted after the whole window.** The orchestrator already closes that
  run from the journal, or "the runner ended without posting a result".
- **A flag.** The change is in the runner image and the step's environment; a revert takes it back.

## Out of scope

Draining the egress proxy and the model gateway, and the agent harnesses' own retries. LFS (`lfs.fetch`) and the base
fetch inside the base merge keep their single try; the push or fetch that follows still waits for the network.
