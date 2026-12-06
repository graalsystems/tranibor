# 0239 — Research is a background job of the discussion, a governed run and not a long turn

- **Status**: accepted, 2026-11-30 (product owner's review of the "Ask" redesign, 2026-11-30; story
  S63-74)
- **Concerns**: the bundled plugin `plugins/ask` (its `research` task and workflow),
  `assistant_tasks` (`start_run`), the task manifest (`tasks[].confirm`), `task_delivery` (a new
  `conversation` kind), `POST` and `GET /me/conversations/{id}/jobs`, the `propose_task` tool and its launch
  proposal, `knowledge/on_behalf.py`; amends [ADR 0137](0137-a-standing-read-only-delegation.md)
  §2

## Context

Deep research takes minutes and reads many sources. A detached conversation turn lives in one API process
(a lease of 1800 s, replayed only in that process): a restart loses it, nothing bounds its cost per question,
and its output is a message and not a document. A run of a workflow is the platform's durable unit: it is
replayed by Temporal, sandboxed in gVisor runners (ADR 0222, ADR 0227), budgeted, audited, and its output is
an artifact (ADR 0049). ADR 0137 already lets a plugin's assistant offer an on-demand task, but a task there
takes no inputs and its start is the assistant's own `run_task` call.

## Decision

1. **Research is a run, not a long turn.** The house assistant (ADR 0236) ships an on-demand task
   `research` whose workflow (`plugins/ask/workflows/research.yaml`) plans the sub-questions, optionally
   stops at a "Check the plan" human step (off by default), gathers, and writes `report.md` with numbered
   sources. It runs in the person's personal space (ADR 0134), one work item per run, the person as
   initiator.
2. **Validated inputs.** `assistant_tasks.start_run` accepts `fields`: the question, the **focus card**
   (captured by the person's own turn, so the run never has to read the platform to know what the
   discussion is about) and **file references** (the discussion's files, handed as attachments). They are
   validated against the task workflow's `metadata.inputs`; an unknown or missing field is refused.
   *Amendment of 2026-12-04 (S63-94).* The focus card exists only for a discussion about a ticket or a
   project (ADR 0235 point 3, as amended): a research started from a discussion about everything has no
   focus input, and the question alone says what it is about.
3. **Two ways to start, both a gesture of the person.**
   - The **Research switch** calls `POST /me/conversations/{id}/jobs` with `{task: "research", question}`
     and a **person session**: the switch is the gesture.
   - The model may call `propose_task`, which creates a **launch proposal** (`kind: launch`) the person
     confirms through the existing confirm route; nothing starts before.
   The manifest gains `tasks[].confirm: proposal`, **additive** (ADR 0168). A task without it, and every
   existing plugin assistant, keeps today's `run_task` behaviour.
4. **It never reads platform data as the person.** The run has no delegation (ADR 0137 §2 holds: a stored
   standing read is not needed here). Knowledge is read on the initiator's behalf through
   `knowledge/on_behalf.py` (ADR 0097), the same visibility test as `/knowledge`; everything else the run
   knows came in as an input at point 2. A **restricted knowledge read during the run taints the run**: web
   tools are withdrawn for the rest of the run (the per-call rule of ADR 0235 and ADR 0238) and the report is
   marked restricted, exactly as for a restricted input (point 5).
5. **Web never meets files or restricted material in a run.** `web_search` and `web_fetch` (ADR 0083) are
   refused in a run when **any file reference** is among its inputs, and when the question, the focus card
   or a file reference is restricted or comes from a restricted source: a file's content could otherwise
   leave in a query. The person is told, and may start a run without web (or without files). When an input
   is restricted, the **report is marked restricted** and carries that marking into its artifact, its
   delivery and the notice of point 8.
6. **A cost cap per run**, charged to the personal space (ADR 0134, then the installation's budget as in
   ADR 0137 §1). A run that reaches the cap ends with what it has and says so in its report; it is never
   silently extended.
7. **Progress and stop.** `GET /me/conversations/{id}/jobs` returns for each job of the discussion its
   state, the current step label, counts taken from the run's events (sources read, sub-questions done) and
   the elapsed time. No model call. **Stop is the person's own work-item stop action**
   (`POST /work-items/{id}/actions`, `stop`): no second path.
8. **A new delivery kind, `conversation`.** When the run ends, `task_delivery` posts into the discussion,
   **with no model call**, the report's Summary section, the artifact link and the sources. Inbox delivery
   follows, then the channels the person subscribed to (email, Teams); a report marked restricted (point 5)
   carries its marking into each of them. The next turn can read the report
   with `read_artifact`. `conversation` is additive to the kinds of ADR 0137 §1.

## Amendment to an earlier record

- **ADR 0137 §2** (triggers): an `on_demand` task may take **validated inputs** and may require the
  person's **confirmation of a proposal** (`tasks[].confirm: proposal`); and it needs **no delegation**,
  because its start is the person's session and its reads are the person's own. The bundled task is the
  first user. `schedule`, `poll` and `trigger` are unchanged.

ADR 0137 carries an `Amended by` banner naming this record at the top of the file.

## Rejected alternatives

- **A long turn in the conversation.** Lost on a restart, unbounded in cost, no sandbox, no artifact; this
  is the problem.
- **A delegation for research** (ADR 0137 §3 onwards). The person is present at the start; a standing
  offline read in their name is a larger grant than the gesture needs.
- **The model starts the run on its own.** A run costs money and time: the person's switch or the person's
  confirmation of a proposal starts it, never the model alone.
- **A new run-control route.** The work item already has stop; a second one would diverge.

## Consequences

- Research survives an API restart, is audited, bounded in cost and leaves a report as an artifact.
- The manifest schema grows one optional field; the task, the `jobs` routes and the delivery kind are
  additive, so existing plugins and clients are unaffected (ADR 0168).
- The `conversation` delivery kind is a notice written by the platform: it is rendered like the other
  notes (`_tell_the_conversation`), which are not model output.

## What this does not prove

- This is a decision record: no workflow, route, manifest field or delivery kind exists yet. The refusal of
  web with restricted inputs, the cost cap and the "never reads as the person" rule are proven by the
  stories that build them, each with a test that fails in its absence.
- The cost cap's amount and the report's restricted marking in each delivery channel are not chosen here.
