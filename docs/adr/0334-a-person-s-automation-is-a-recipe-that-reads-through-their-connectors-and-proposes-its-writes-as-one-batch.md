# 0334 — A person's automation is a recipe that reads through their connectors and proposes its writes as one batch

> **Amended by [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md)** (2026-12-20): §3 (a scheduled run reads in a person's mode under a delegation that covers the automation) and §7 (a tool is offered to groups, each member takes their own copy).

- **Status**: proposed, 2026-12-18 (product owner's request of the same day: "I want to create tools and make them
  available to users", then "how could someone who does sales administration be autonomous with it?"; stream S102;
  accepted when the owner merges it)
- **Concerns**: a recipe's `tools` and `parameters` (`artifacts.recipe`, S97-08), the `make` workflow and its job step
  (`plugins/ask/workflows/make.yaml`, `packages/make`), the runner's tool bridge served to a job (ADR 0122, S57-07),
  the broker's identity of a job's call (`broker._person_behind`, `member_secrets.person_of_initiator`), a new
  proposal of several writes confirmed once, the artifact schedule (S97-11), the console's page of an artifact, the
  house assistant's `make` tool, a new organisation setting `automations`; builds on
  [ADR 0056](0056-a-deterministic-step.md) (a job reaches the outside only through the operations it names),
  [ADR 0122](0122-an-agent-may-call-its-run-s-tools-from-a-script.md) (a script calls tools through the runner, the API
  governs each call), [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md),
  [ADR 0137](0137-a-standing-read-only-delegation.md), [ADR 0278](0278-a-plugin-server-may-ask-each-member-for-a-secret-of-their-own.md),
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md),
  [ADR 0290](0290-a-runs-two-step-write-is-applied-by-the-platform.md),
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) and
  [ADR 0309](0309-an-artifact-is-made-at-four-levels-dressed-by-the-design-system-and-checked-before-it-is-delivered.md)
  §5; amends ADR 0309 §5 (a recipe may read connectors) and leaves ADR 0137 as it is

## Context

The request behind this record, made generic: a person in sales administration wants, every week, the expenses
paid with one or two company cards read from the books and entered as expense report lines in the time-and-billing
tool. It is one example of a class: a person who is not a developer wants a small, repeated, exact piece of work
between two systems they already reach, and wants to change it themself when a card, a category or a rule changes.

What the code holds on 2026-12-18 (`origin/main`, 0.33.0):

| Piece | What it gives | What it lacks for this |
|:--|:--|:--|
| A job step (ADR 0056) | code with no model; `tools:` names the connector operations it may call through the broker | its image is a name the operator maps (`TRANIBOR_JOB_IMAGES`): a new tool is a new image and a release |
| A task of an assistant (ADR 0137) | a plugin's workflow a person subscribes to: on demand, on a schedule, on a poll; delivery | written by whoever publishes the plugin; its delegation reads only, and the ADR waits for its reviews |
| `make` and its recipe (ADR 0309 §5, S97-08, S97-11) | a script the person confirmed, kept beside what it made, run again by hand or on a schedule | **no network and no tool**: it reads the discussion's files only; no console control calls it; no cluster has run it |
| Tool scripts (ADR 0122) | an agent writes a script that calls its run's tools through the runner's bridge | the script is the model's, written again on every run: nothing is kept, the figures go through the model |
| Ask (ADR 0282) | every operation of a connector opened to it, called as the person; a write is a proposal they confirm | one proposal per write; no schedule; every figure of a sync is copied by the model |

Three facts of the code shape the decision:

1. **A scheduled run has no person behind its calls.** A schedule starts a run as `subscriber:<email>`;
   `member_secrets.person_of_initiator` accepts only `person:` and `mcp:`, so a connector that signs each call with
   the member's own secret (ADR 0278) answers "not linked", and `person_of_action` reads the same initiator when an
   approved write is played. A write proposed by a scheduled run and approved later would leave without the person's
   secret.
2. **A write is approved one by one.** A plugin's `human_approval: true` holds each call; thirty lines are thirty
   cards.
3. **The make job is sealed on purpose.** Its script runs with `python -I`, an environment that names no token and no
   address of the platform, in a pod whose network is empty (`packages/make`). That is right for a script written
   after reading untrusted text, and it must stay true when the script can call tools.

Two shapes were asked for by name and are discussed under the alternatives: an artifact that runs the sync, and a new
concept called "tools". The word *tool* already means one operation of a connector everywhere in the code (`tools:`,
`load_tools`, tool grants, tool scripts).

## Decision

1. **An automation is a recipe that names operations.** No new kind of object. A recipe (S97-08) may carry `tools`, a
   list of `{connector, operations}` drawn from the connectors open to its owner in Ask (ADR 0277, ADR 0282) and
   within their `user_groups`, at most 8 connectors and 32 operations, and `parameters` (point 5). What it makes is an
   artifact as today: for an automation, a `report` (ADR 0309 §2) of what it read and what it proposes, whose versions
   are its runs. "Automation" is the console's word for a recipe with `tools`; the code keeps *recipe*.
2. **The script calls its tools through the runner, never with a token.** The make job serves the script the tool
   bridge of ADR 0122 (the generated client, one function per operation the recipe names) on a socket the job opens
   for the script; the script still holds no token, no address and no network. The runner relays each call to the
   API with the run's token, and the broker governs it as any call of a job (ADR 0056 §4): the operation must be one
   the recipe names, its arguments within any grant constraint (ADR 0128), the call journaled with
   `origin: recipe` and the recipe's digest. A call outside the list is refused before it leaves the runner and again
   by the broker.
3. **Reads run as the person, or not at all.** A run started by its owner's gesture (`person:`) calls as them, their
   member secrets included. A scheduled run (`subscriber:`) calls a connector only in a mode that needs no person: a
   `service` connector, or a person's mode under a valid standing delegation once ADR 0137 is accepted. Any other read
   fails with `identity_unavailable`; the run stops, the schedule stops and says why, as S97-11 does for an input that
   is gone. There is no fallback to the connector's own identity (ADR 0135 §3). The console says, when a schedule is
   set, which of the recipe's operations a scheduled run can reach.
4. **Writes are never made by the run: it proposes one batch.** A call to an operation whose access is `write` does
   not reach the server. The bridge records it and answers `proposed` (ADR 0122's outcome, S57-04), and the run ends
   with one **batch proposal**: the writes in order, each with its connector, operation, arguments and a line the
   person reads. At most 200 writes per batch; a run that proposes more fails and says so.
   - **One confirmation for the batch**, in the console or the discussion, by the recipe's owner only, in a session
     authenticated less than 15 minutes before (as ADR 0278 §3). The confirmation is the human gesture a
     `human_approval` floor asks for, as in Ask (ADR 0282 §1); an operation the organisation's policy marks
     `forbidden` is refused when the batch is proposed, never offered.
   - **Played as the person who confirmed**: each write is a governed action whose identity is the confirming
     person's session, not the run's initiator. `person_of_action` reads the action's confirmer first. A two-step
     server gets its confirm argument from the platform (ADR 0290).
   - **Idempotent by construction**: each write's `action_key` is derived from the recipe, the connector, the
     operation and the write's `key`, a value the script gives (the source's id of the line). A batch confirmed twice,
     or a line proposed again next week, is played once. The target's own duplicate check is the connector's work: an
     operation that creates must find what a previous key created (the precedent is the invoice draft's
     `tranibor-action:<action_key>`, read back).
   - **Each line has its outcome**: a refused or failed write does not stop the others; the report's next version
     says, per line, written, already there, refused or failed, with the server's sentence.
   - An unconfirmed batch expires after 7 days; the next run proposes its lines again, and the keys keep them single.
5. **Parameters are a form, not code.** A recipe declares `parameters` in the closed subset of ADR 0314 §1 (string,
   number, integer, boolean, date, closed enum, and lists of strings, at most 20 properties), plus one type of its
   own: a **table**, a list of rows of at most 8 columns of those scalar types, at most 200 rows, for a mapping the
   person keeps (an accounting category to an expense type, a card to a person). The person sets their values in a
   form drawn from it, a table as an editable grid; the script reads them from `params.json`. Changing a value changes
   neither the script nor its digest, and needs no model. A value a column names in another system (an expense type)
   is offered from a read of that system when the recipe names one (`options_from: {connector, operation}`), so the
   person picks and does not type it.
6. **The person writes it by talking; the platform keeps every revision.** The house assistant writes the script in
   a discussion, from operations it has called there, and proposes it as a recipe with its `tools` and `parameters`;
   the person confirms the card, as for `make` today. A change ("leave out the motorway tolls") is a new revision. A
   run on demand is the dry run: nothing is written until a batch is confirmed. A schedule runs the revision it was
   set on; a newer revision runs on the schedule only once the person moves the schedule to it. Any earlier revision
   can be made current again.
7. **An automation is its owner's.** Its report is shared by grant like any artifact (ADR 0295); the right to run
   it, set it or change it is not. To offer the same automation to others, someone with the right to publish a plugin
   copies it into a plugin's task (ADR 0137), where it is reviewed and approved (ADR 0050) like any code the platform
   runs for several people. This record does not build that copy.
8. **Bounds**: the make job's own (no network, 2 CPU, 3 GiB, 10 minutes), at most 2,000 tool calls per run, the
   connectors' own daily ceilings, and no model in the run (a run costs no tokens). The organisation setting
   `automations` (`off` by default) opens a recipe's `tools`; `off` keeps `make` as it is.
9. **Its owner sees every run.** Each run of an automation, by hand or on its schedule, is a work item of its owner's
   personal space (ADR 0134), as a make is today. The automation's page lists them, newest first: when and how it
   started (by hand, by the schedule, again after a failure), the revision and the parameters it ran with (their
   values as they were), its state and duration, how many items it read, proposed and left out, and the state of its
   batch (waiting, confirmed, expired, refused). A run's own page adds:
   - **what it read**, from the journal of its tool calls: each operation, how many times, as whom (the person, the
     company's account), its outcome and its time; never the data read, which stays in the run's report;
   - **what it proposed and what became of it**, line by line once the batch is played (point 4);
   - **what went wrong**, in a sentence: the operation that failed and the server's answer, an identity a scheduled
     run did not have, a bound reached, the script's exit and the last 200 lines it printed (masked as a job's are,
     ADR 0056 §6);
   - a link to the revision it ran and a button to run it again by hand.
   Only the owner reads them (the organisation's administrators keep the audit they already have). A run that fails
   and a schedule that stops send the owner a personal notice (ADR 0246) with the sentence and the link; a batch that
   waits for a confirmation sends one when it is proposed and one the day before it expires. Runs are kept as long as
   the personal space keeps its work items; erasing the automation erases them.

10. **Which connectors a recipe reaches** (amended 2026-12-18, product owner's decision). Point 1's "open to its
   owner in Ask" covers two cases Ask did not offer, both journaled as the others:
   - **A member's own token is the person's identity.** A connector whose server declares `member_secret_fields`
     (ADR 0278) and requires them on every call, with no organisation-level token that could answer instead, is
     called *as the person*: the server signs each call with the member's own token, so the product decides what
     they may read. Ask and recipes treat it as a person's mode (`member_secret`): it can be opened to Ask, a call
     for a member who gave no token is refused before it leaves (`member_secret_missing`), and a scheduled run, which
     has no person, reaches it only under a delegation (point 3).
   - **A service connector, opened by an administrator to named members for their automations.** A connector
     that answers under its own identity only (one organisation token) is never offered to Ask. An administrator
     may grant chosen **read** operations of it to named members or groups for their recipes (`automation_grants`):
     each grant names the connector, the operations, the members or groups, optional argument constraints in the
     grammar of ADR 0128 (for instance one card's number), an expiry of at most a year, and is journaled and
     revocable. A recipe of a granted member may name those operations; each call is checked against the grant's
     constraints by the broker, before it leaves, and runs in the connector's identity, by hand or on the schedule
     (the grant is the standing permission point 3 asks for). A write of such a connector is never granted.

## Consequences

- The class of request in the context is served without a developer once the two connectors have the operations it
  needs: for the example, a read of the expenses paid with one card, and an idempotent creation of an expense report
  line. Those belong to the plugins that implement the profiles (a new version of the profile where it is frozen),
  not to this repository.
- `make` must first run in a real cluster and get its console controls (S97-08 and S97-11 do not prove it): an
  automation is the first user of both.
- A batch proposal is a new governed object: a contract change (`contract-change`), its card in the console and in
  the discussion, its audit.
- `person_of_action` changes for every action: a confirmed action plays as its confirmer when there is one. An
  approval of a run's action by an approver keeps today's behaviour (the initiator), since the approver is not the
  person the write is made for.
- For the example, the time-and-billing connector also needs a read of the expense types an expense report may use
  (they are a setting of the person's agency), so that the mapping's column is offered, not typed.
- A scheduled automation that needs a person's identity to read waits for ADR 0137's acceptance; the example does
  not (it reads the books with the company's token).

## Alternatives discarded

- **An artifact that runs the sync.** An artifact is an output: a page reaches nothing (ADR 0301), a recipe runs with
  no network (ADR 0309 §5). An artifact that writes to another system would be a workflow with no gate, shared by a
  grant made for reading.
- **A new concept, "tools".** The word names an operation everywhere in the code, and a recipe with a schedule
  already exists; a sixth way to run code on a schedule (project schedules, task subscriptions, artifact schedules,
  triggers, polls) would be a second scheduler for the same thing.
- **A plugin task only (ADR 0137 with a job step).** Right for something many people run, wrong for one person's
  rule: every change of a card or a category becomes a pull request and a release. Point 7 keeps it as the way to
  share.
- **Ask, or a tool script, every week.** The model would read and copy every amount, at a model's cost per run, and
  write it again each time. The figures of a sync must come from the source, by code that does not change between
  runs.
- **Letting a scheduled run write when the person confirmed the recipe once.** A standing write delegation is what
  ADR 0137 §3 refuses; a confirmation per batch costs one gesture a week and keeps the person's secret out of
  unattended runs.

## Stories

Stream S102: S102-01 this record; S102-02 the make job serves the bridge to the script (point 2); S102-03 the
identity of a recipe's calls (point 3) and of a confirmed action (point 4); S102-04 the batch proposal, its keys,
its card and its outcomes (contract change); S102-05 parameters, the table and their form (point 5); S102-06 the console's page
of an automation: run, schedule, revisions, parameters, the last batch; S102-07 the house assistant writes and
revises a recipe with tools, and a case of the corpus (S97-02) plays it on fakes; S102-08 an automation's runs
and their notices (point 9); S102-09 a member's own token as the person's identity, and administrators' grants of
a service connector's reads to named members' automations (point 10).
