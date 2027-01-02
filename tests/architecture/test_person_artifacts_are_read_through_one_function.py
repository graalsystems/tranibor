# SPDX-License-Identifier: Apache-2.0
"""ADR 0295 §3 and §8: a person's artifact is read through one function, and nothing reads it another way.

`artifact_access.readable(principal, head)` decides who reads a head. A route or a service that selected
`artifact_heads`, or the revisions a head holds, on its own would be a second door with its own rule: the next
story that changes the rule would not reach it. So:

1. the models of a head, a grant and a first read, and the names of their tables, appear only where the rule
   lives and where a head is written, read, shared and erased, besides the models and the migrations;
2. `head_id`, the column that ties a revision to a head, appears only there and in the three functions of
   `services/artifacts.py` that record a revision. It is searched as an attribute, an argument and in every
   string (raw SQL, `getattr`, a string put together from pieces), and so are the tables' names. Everywhere
   else a revision is selected by its work item, and no attribute of these models is looked up by a name
   computed at run time;
3. EVERY public function of `services/person_artifacts.py` and `services/artifact_grants.py` is declared
   here: a door (it asks `artifact_access.readable`), a gesture (it asks `artifact_access.owns`), or an
   internal helper, with the reason it asks nobody. One that is not declared fails, whatever its
   parameters: `head_by_id(session, head_id)` has no `principal` to give it away;
4. every other module says which of these functions it uses (`USES`): a router that calls a helper which
   asks nobody fails, and so does one that reaches for a private function;
5. sharing (`services/artifact_grants.py`) never looks a head up: its gestures take a head a door returned;
6. the MCP door's module for a person's artifacts (S95-09, `mcp/artifact_tools.py`) only reads, and holds no
   query and no rule of its own: what it uses (`USES`) is no gesture, no write and not `owned_head`, and it
   imports no model, no SQL and no other service.

What this cannot see: a door that asks, and then does not heed the answer (`answer = readable(...)`, and the
head handed over all the same). A call whose answer is thrown away on the spot is refused here; the rest is
held by the matrices of `apps/api/tests/test_person_artifacts_sharing.py`, where every reading route answers
404 to whoever is not covered, and by `test_person_artifacts.py::test_every_route_asks_the_one_function`:
with the function answering no, every route that serves a person's artifact answers 404 to the owner; and
`test_mcp_door_person_artifacts.py::test_both_tools_ask_the_one_function` is the MCP door's.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
API = REPO / "apps" / "api" / "src" / "tranibor_api"
MODEL = "ArtifactHead"
REVISION = "ArtifactRecord"
MODELS = frozenset({MODEL, "ArtifactGrant", "ArtifactRead"})
TABLES = ("artifact_heads", "artifact_grants", "artifact_reads")
COLUMN = "head_id"
#: Raw SQL on the table of the revisions, which a work item's share: `artifacts` alone is a common word.
SQL_ON_REVISIONS = re.compile(r"\b(?:from|join|into|update|table)\s+\"?artifacts\b", re.IGNORECASE)

#: Where each model, and the tables by name, may be named: the definition, the rule, and who uses it.
NAMES_THE_MODEL: dict[str, frozenset[str]] = {
    "db/models/__init__.py": MODELS,
    "db/models/runs.py": MODELS,
    # S95-06: a grant and a first-read mark point at their head (foreign keys)
    "db/models/artifact_sharing.py": MODELS,
    "services/artifact_access.py": frozenset({MODEL, "ArtifactGrant"}),
    # S95-06: sharing takes the head a door of `person_artifacts` returned; it selects none (see GESTURES)
    "services/artifact_grants.py": frozenset({MODEL, "ArtifactGrant"}),
    "services/person_artifacts.py": MODELS,
    # S97-09b: an artifact's records point at their head (a foreign key); the model names no head model
    "db/models/artifact_records.py": frozenset({MODEL}),
    # S102-12: a delegation of an automation points at its head (a foreign key); the model names no head model
    "db/models/tasks.py": frozenset({MODEL}),
    # ADR 0372: the filter of confidential projects names the table to leave it out; it reads none
    "services/confidential.py": frozenset({MODEL}),
    # S112-11: the wall by project says which project a row is of, by the tables' names; it reads none
    "db/project_wall.py": MODELS,
}
#: Where the tables' names alone may be written, as data, by a module that selects nothing of them: the list
#: of what a customer's export leaves out (S112-45). Every other rule holds for it, the models included.
NAMES_THE_TABLES = frozenset({"services/apps/exports.py"})
#: Where `head_id` may be named: `None` for a whole module, else the functions that may.
NAMES_THE_COLUMN: dict[str, frozenset[str] | None] = {
    "db/models/runs.py": None,
    "db/models/artifact_sharing.py": None,
    "db/project_wall.py": None,
    "services/person_artifacts.py": None,
    # the rule itself: a grant and a published revision count only for the head they belong to
    # (`read_by_its_readers` is the part of `readable` that is the same whoever asks, #4018)
    "services/artifact_access.py": frozenset({"readable", "read_by_its_readers", "edits"}),
    # the grants of the head it was handed, read and written by a share; and what a group, a membership or a
    # person's data that ends takes with it, found from the grants
    "services/artifact_grants.py": frozenset(
        # ... and what an owner who left the organisation shared, once settled (ADR 0295 §7)
        {"_grants", "share", "_forget", "forget_member", "forget_reader", "_hand_over", "settle_departures"}
    ),
    # recording a revision numbers it after the head's latest: a write, called by `person_artifacts` only
    "services/artifacts.py": frozenset({"_latest_held", "_record", "record_for_head"}),
    # S97-09b: an artifact's records, which belong to a head
    "db/models/artifact_records.py": None,
    # S97-09b: the records of the head a door of `person_artifacts` returned (`readable_head`), never of a
    # head looked up here; S97-09e: the owner's opening of a revision of the head the door handed over
    "services/artifact_records.py": frozenset(
        {
            "_admitted",
            "_asked",
            "_counted",
            "_hold_collection",
            "_note_the_owners_opening",
            "_visible",
            "delete_record",
            # S97-09g: the console's export, through the same door as a listing
            "every_record",
            # S97-09g: the erasure by user, on the heads `person_artifacts.erase_of_person` selects
            "forget_reader",
            "get_record",
            "list_records",
            "put_record",
        }
    ),
}
#: Functions that select revisions without naming a work item, and why none of them serves a content.
ANY_REVISION: dict[str, frozenset[str]] = {
    # whether another row still names the object a task's erasure is about to delete: the key alone
    "services/task_erasure.py": frozenset({"_delete_bytes"}),
}
#: Never read: history, not code that serves a request.
SKIPPED = ("migrations/",)

#: The functions of `services/person_artifacts.py` that answer a caller who holds a principal about a head:
#: each asks `artifact_access.readable`, itself or through a private function of the module that does.
DOORS = frozenset(
    {
        "readable_head",
        "owned_head",
        "list_heads",
        "list_shared",
        # S95-16: the organisation's search, over the same two selections as the two listings
        "search_heads",
        "heads_of_conversation",
        "reads_now",
        # S95-11: the caller's own copies of a work item's outputs
        "copies_of",
        # S95-15: a page's address asks again, for the person it was given to
        "read_again",
        # S103-02, S108-05: whether a version still waits for its owner, when their notice is delivered
        "waiting_version",
        # S102-11: the caller's own copies of offered tools, by the offers they follow
        "taken_by",
        # S105-07: the titles of the caller's own scheduled recipes, in the list of what runs in their name
        "owned_titles",
    }
)
#: What the owner decides: each asks `artifact_access.owns` of the head a door returned.
GESTURES: dict[str, frozenset[str]] = {
    "services/person_artifacts.py": frozenset(
        # S102-19: the owner carries their tool to a new discussion when its own is gone (ADR 0341 §4)
        {"keep_head", "unkeep_head", "keep_recipe_params", "move_to_discussion"}
    ),
    "services/artifact_grants.py": frozenset({"grants_of", "share", "unshare", "publish"}),
}
#: The other public functions, which ask nobody, and why each may.
INTERNAL: dict[str, dict[str, str]] = {
    "services/person_artifacts.py": {
        "published_title": "a field of the head it is handed",
        "published_layout": "a field of the head it is handed",
        "storage_key": "a string put together from ids; it reads nothing",
        # S63-152: the console's address of a revision the caller already holds; the page asks the doors
        "page_of": "a string put together from the revision it is handed; it reads nothing",
        "write_revision": "a write under the owner the caller names: the assistant's tools, for their person",
        # S63-154: what a make wrote for its owner is kept, the make being a request the owner confirmed
        "keep_made": "a write on the head the make's delivery just wrote for its owner; answers whether it "
        "kept it",
        # S102-18: what a make proposed in a discussion revises, among that discussion's person's own heads
        "tools_of_conversation": "the heads of the discussion's own person, whose owner the caller hands",
        "shown": "the latest revision's version, type and size, of the head a door returned",
        "latest_of": "the latest revision of the head a door returned to its owner",
        "versions_of": "the revisions of the head a door returned to its owner",
        "revision_for": "the revision the `Opened` of a door lets be read: the published one for a reader",
        "revision_of": "one revision of the head a door returned",
        "copied_from": "the work item the head a door returned was copied from, for the rules that ask it",
        "lock_head": "holds and reads again the head a door returned",
        "lock_heads": "holds rows by ids for the removals and the erasures; answers nothing",
        "set_published": "writes the head a door returned; `artifact_grants` asked who owns it",
        "unpublish": "a write by ids at the platform scope, when a membership or a group ends",
        "erase_head": "erases the head a door returned",
        "erase_of_conversation": "erases with the discussion, which its own door returned",
        "shown_all": "the latest revision's version, type and size, of the heads a door returned",
        "refuse_what_is_not_shared": "looks at the work item's revision it is handed; it reads nothing",
        "copy_output": "a write under the owner the caller names: `shared_outputs` asked whether they read "
        "the work item",
        # S103-01: a task subscription's head, written by its subscriber's successful run
        "write_task_revision": "a write under the subscriber of the task whose run ended: `task_outputs` "
        "asked whether the run succeeded and the subscription still holds",
        "restated": "the same content again, of a head a door returned; `artifact_grants` asked whose it is",
        "copied_versions": "version numbers of the heads a door returned to their owner",
        "forget_bytes": "deletes the one object a refused copy wrote, once no revision of its head names it",
        "misses_its_file": "whether the store has the object of the revision it is handed: yes or no",
        "put_back": "writes to the store the bytes it is handed, under the key of the revision it is handed",
        "erase_copies": "erases by work item at the platform scope; answers numbers",
        # S95-08: what an installation's discussions wrote; each answers numbers, never a head
        "erase_of_person": "the caller's own heads of an installation, and what names the caller; counts",
        "erase_of_subject": "by the discussions an auditor's erasure found, at the platform scope; counts",
        # S105-09: a frozen space erased past its organisation's window, or its owner's account deleted
        "erase_of_space": "every head of a former member in the organisation, at the platform scope; counts",
        "count_of_subject": "how many revisions that erasure would take: a count",
        "gestures_since": "who made, revised or first read which head, and on what day, at the platform "
        "scope, for the organisation's totals alone: ids and dates, no title, no content",
        "discussion_held_by_a_schedule": "the retention's: an SQL condition on the discussions it purges; "
        "no head",
        "purge_orphans": "the retention's: heads nobody kept whose discussion is gone; a count",
        "purge_left_copies": "the retention's: copies whose owner left the organisation; a count",
        "purge_kept": "the retention's: what people kept, past the time an extension says; a count",
        "copies_held_for_their_owner": "ids of the copies of whoever leaves the organisation, held; no head",
        "owner_left": "writes a date by ids at the platform scope, when a membership ends",
        "hand_over_shared": "once a person's time without a role is over, or before their erasure, at the "
        "platform scope: re-points the heads they shared to one of their readers, asked of the one function "
        "for each; ids and (id, holder) pairs leave it, no content",
        # ADR 0295 §7: what an owner who left the organisation shared, held, then settled
        "owner_stands": "yes or no from what it is handed; it reads nothing",
        "heads_held_by": "ids of a person's heads in an organisation, at the platform scope; no head",
        "date_the_departures": "writes or forgets the date of an owner's departure, at the platform scope",
        "owners_to_settle": "the retention's: (organisation, person) pairs; no head",
        "heads_to_settle": "the retention's: ids of what a departed person still shares; no head",
        "tried_again": "the retention's: those of these ids that the next pass tries again; no head",
        "stop_what_runs_as": "disables the schedules and ends the delegations of heads by id; no answer",
        "hand_over_artifacts": "re-points a person's heads, grants and marks to the account that replaces "
        "theirs (ADR 0325), at the platform scope; counts",
        # S97-04: the render check opens the revision the platform just wrote, in a pod that speaks as that id
        "checked_revision": "the revision the platform's write or a render check's run token names; no "
        "person reads through it",
        "revision_before": "the revision before the one it is handed, of the same head: what its check said",
        # S97-11: the recipe a make kept, of the head the owner's door returned, to run it again
        "made_revision": "the newest revision a make wrote of the head a door returned to its owner",
        # S102-05: the values of a recipe's parameters, kept on the head the owner's door returned
        "recipe_params_of": "a field of the head it is handed, for the script it names",
        # S102-07: a make's delivery writes its own revision, then carries the owner's values to its script
        "carry_recipe_params": "a field of the head of the revision the make's delivery just wrote for its "
        "owner; answers nothing",
        # S102-06: the revisions of a recipe, of the head the owner's door returned, to run or schedule one
        "made_revision_at": "one revision a make wrote of the head a door returned to its owner",
        "made_revisions": "the revisions a make wrote of the head a door returned to its owner",
        "scheduled_revisions": "the revision each schedule runs, of heads a door returned to their owner",
        # S102-11: a tool taken from an offer (ADR 0338 §1)
        "taken_offer_of": "a field of the head it is handed",
        "write_taken_revision": "a write under the member who takes an offer, for themself: `tool_offers` "
        "asked whether the offer is approved for one of their groups and whether they reach its tools",
        "follow_offer": "a write on the head the member's door returned, from its own latest revision",
        "copies_taken": "ids, owners and dates of the copies that follow the offers it is handed; no head, "
        "no content: who took an offer, for its owner, and whose schedule stops when it is revoked",
        "holds_a_taken_tool": "whether the discussion it is handed holds a copy of an offered tool",
        # S102-19: an offer's approval card says what each revision since the last approved one changed
        "recipes_of_offered": "the recipes of the revisions of the head an offer names, by its id at the "
        "platform scope, for the administrators who approve it: recipes only, never a content",
    },
    "services/artifact_grants.py": {
        "restricted_sources": "labels of the revision it is handed",
        "source_now": "asks whether the caller reads the WORK ITEM the head was copied from",
        "candidate_of": "a number and the restricted bases of the revision and the work item it is handed",
        "shared_with_nobody": "a refusal; it reads nothing",
        "refuse_before_copying": "the refusals of a share, before there is a head to own",
        "group_named": "the one spelling of a group's name; it reads nothing",
        "refuse_subject": "whether a subject exists and the caller may name it; it reads no artifact",
        "forget_group": "removes the grants of a group that ends, at the platform scope; answers a count",
        "forget_member": "removes the grants of a membership that ends; answers a count",
        "hand_over_before_erasure": "before the erasure of someone who is no member, at the platform scope; "
        "a count",
        "settle_departures": "the retention's: what departed owners shared, handed over or unshared; a count",
        "forget_reader": "removes the grants that name a person being erased; answers a count",
        "forget_project": "removes the grants that name a project being erased; answers a count",
    },
}
#: Which public names of the two modules each other module uses. A new user is a decision written here: what
#: asks nobody (`INTERNAL`) is used on a head a door returned.
USES: dict[str, dict[str, frozenset[str]]] = {
    "services/person_artifacts.py": {
        # S95-09: what the MCP door reads (see THE_MCP_DOOR_READS)
        "mcp/artifact_tools.py": frozenset(
            {
                "LAYOUTS",
                "Listed",
                "Opened",
                "SharedListed",
                "list_heads",
                "list_shared",
                "published_layout",
                "published_title",
                "readable_head",
                "revision_for",
                "shown",
            }
        ),
        # S109-07: what `open_object` reads of an artifact named with `@`; `search_heads` asks who may read,
        # and `copied_from` is asked of a head a door returned
        "services/named_objects/artifact.py": frozenset(
            {
                "LAYOUTS",
                "Opened",
                "copied_from",
                "published_title",
                "read_again",
                "readable_head",
                "revision_for",
                "search_heads",
                "shown",
            }
        ),
        "routers/person_artifacts.py": frozenset(
            {
                "LAYOUTS",
                "Listed",
                "SharedListed",
                # S95-15: handed to `artifact_pages`, which asks the work item whether the page runs
                "copied_from",
                "erase_head",
                "keep_head",
                "list_heads",
                "list_shared",
                "owned_head",
                "published_layout",
                "published_title",
                "readable_head",
                "revision_for",
                "shown",
                "unkeep_head",
                "versions_of",
            }
        ),
        "services/user_admin.py": frozenset({"hand_over_artifacts"}),
        # the organisation's usage as totals: counts of ids by month, figures about few people withheld
        "services/adoption.py": frozenset({"gestures_since"}),
        "services/artifact_grants.py": frozenset(
            {
                "copies_held_for_their_owner",
                "keep_head",
                "latest_of",
                "lock_head",
                "lock_heads",
                "HandedOver",
                "hand_over_shared",
                "tried_again",
                "date_the_departures",
                "heads_held_by",
                "heads_to_settle",
                "owners_to_settle",
                "stop_what_runs_as",
                "owner_left",
                "restated",
                "revision_of",
                "set_published",
                "unpublish",
            }
        ),
        # the erasures by user and by subject, once the right to ask is established (S95-08)
        "services/assistant_erasure.py": frozenset(
            {"BY_SUBJECT", "count_of_subject", "erase_of_person", "erase_of_subject"}
        ),
        # S97-09b: an artifact's records sit behind the reader's door; the owner's manifest is the latest one
        "services/artifact_records.py": frozenset({"Opened", "latest_of", "readable_head"}),
        "services/assistant_retention.py": frozenset(
            {
                "BytesNotErasedError",
                "purge_kept",
                "purge_left_copies",
                "purge_orphans",
                "discussion_held_by_a_schedule",
            }
        ),
        # S105-09: the erasure of a frozen space (ADR 0348 §10)
        "services/space_erasure.py": frozenset({"erase_of_space"}),
        # S95-15: whether a page runs, and the read asked again when its address is opened
        "services/artifact_pages.py": frozenset(
            {"MAX_PAGE_BYTES", "copied_from", "read_again", "revision_for"}
        ),
        "services/conversation_documents.py": frozenset(
            {"ArtifactRefusedError", "LAYOUTS", "heads_of_conversation", "latest_of", "write_revision"}
        ),
        "services/conversation_steps.py": frozenset({"LAYOUTS", "heads_of_conversation"}),
        # S105-07: what runs in a person's name shows each scheduled recipe by its title
        "services/space_automations.py": frozenset({"owned_titles"}),
        # S102-16: the run's trace an assistant reads, of an artifact of its discussion
        "services/conversation_run_traces.py": frozenset({"heads_of_conversation"}),
        # S102-18: the tool a make proposed in a discussion revises
        "services/conversation_tasks.py": frozenset({"tools_of_conversation"}),
        # S97-04: the revision a render check opens, by the id the write or the check's pod names
        "services/render_checks.py": frozenset({"Checked", "checked_revision", "revision_before"}),
        # S97-08: what a make made, written as the person's revisions, read again by the ids it wrote, and the
        # revision before one, whose check counts the make proposed again; S102-07: a revision keeps the
        # owner's values for its new script
        "services/make_jobs.py": frozenset(
            {
                "ArtifactRefusedError",
                "Checked",
                "carry_recipe_params",
                "checked_revision",
                "keep_made",
                "page_of",
                "revision_before",
                "write_revision",
            }
        ),
        # S108-03: the recipe each listed schedule runs, through its owner's door; an administrator is
        # answered its operations only
        "services/org_automations.py": frozenset({"made_revision", "made_revision_at", "owned_head"}),
        # S97-11: a recipe run again, by its owner or on their schedule, from the head the owner's door hands
        "services/make_again.py": frozenset(
            {"made_revision", "made_revision_at", "owned_head", "recipe_params_of", "taken_offer_of"}
        ),
        # S102-11: a tool offered to groups and taken by members (ADR 0338 §1), from the heads the owners'
        # doors hand, and the copies' ids and owners only for the offer's owner and its administrators
        "services/tool_offers.py": frozenset(
            {
                "copies_taken",
                "follow_offer",
                "holds_a_taken_tool",
                "keep_recipe_params",
                "made_revision",
                "made_revision_at",
                "owned_head",
                "recipe_params_of",
                # S102-19: the approval card's revisions since the last approved one (ADR 0341 §5)
                "recipes_of_offered",
                "taken_by",
                "taken_offer_of",
                "write_taken_revision",
            }
        ),
        # S102-17: a revision by edits applies them to the latest script a make wrote of an artifact of the
        # discussion, from the heads the discussion's own door hands its person
        "services/recipe_proposals.py": frozenset({"heads_of_conversation", "made_revision"}),
        # S102-19: a tool whose discussion is gone moves to a new one of its owner (ADR 0341 §4)
        "services/tool_discussion.py": frozenset(
            {"made_revision", "move_to_discussion", "owned_head", "taken_offer_of"}
        ),
        # S102-05: the form of a recipe, read and set on the head the owner's door hands
        "services/recipe_params.py": frozenset(
            {"keep_recipe_params", "made_revision", "owned_head", "recipe_params_of"}
        ),
        # S102-06: an automation's page, from the head the owner's door hands
        # S108-05: and the type of a revision its delivery wrote, for the notice of a scheduled run
        "services/automations.py": frozenset({"Checked", "made_revisions", "owned_head"}),
        "services/scheduled_heads.py": frozenset({"Listed", "scheduled_revisions"}),
        # S102-12: the agreement to an automation's reads, on the head the owner's door hands (also to the
        # owner's principal when a scheduled run or a read judges it)
        "services/automation_delegations.py": frozenset(
            {"made_revision", "made_revision_at", "made_revisions", "owned_head"}
        ),
        # S97-10: the link to an application a person keeps, written once its proposal is confirmed
        "services/conversation_applications.py": frozenset({"write_revision"}),
        "services/conversations.py": frozenset({"erase_of_conversation"}),
        # S95-16: the search's own door, and no other read of a head
        "services/global_search.py": frozenset({"search_heads"}),
        "services/personal_notices.py": frozenset({"reads_now", "waiting_version"}),
        # S95-11: what was copied from a work item goes before the work item's own rows
        "services/demo_history.py": frozenset({"erase_copies"}),
        "services/task_erasure.py": frozenset({"BY_SUBJECT", "erase_copies"}),
        # S95-11: from a work item its caller reads to the copies that are the caller's own
        "services/shared_outputs.py": frozenset(
            {
                "ArtifactRefusedError",
                "Copied",
                "Listed",
                "copied_versions",
                "copies_of",
                "copy_output",
                "forget_bytes",
                "lock_head",
                "misses_its_file",
                "owned_head",
                "put_back",
                "refuse_what_is_not_shared",
                "revision_of",
                "shown",
                "shown_all",
            }
        ),
        # S103-01: a successful task run's output, copied to its subscription's head (ADR 0335)
        "services/task_outputs.py": frozenset(
            {"ArtifactRefusedError", "TaskSource", "TaskWritten", "write_task_revision"}
        ),
        # S95-12: the copies of the person the workflow acts for, held before their withdrawal is read
        "services/workflow_publications.py": frozenset(
            {"ArtifactRefusedError", "copies_of", "lock_head", "refuse_what_is_not_shared"}
        ),
    },
    "services/artifact_grants.py": {
        "routers/person_artifacts.py": frozenset({"grants_of", "publish", "share", "unshare"}),
        # S105-16: what every ending of a membership takes with it
        "services/memberships.py": frozenset({"forget_member"}),
        # ADR 0295 §7: the retention settles what departed owners shared; their erasure hands over first
        "services/assistant_retention.py": frozenset({"settle_departures"}),
        "services/org_groups.py": frozenset({"forget_group"}),
        # ADR 0313: a project erased for good is named by no grant any more
        "services/project_erasure.py": frozenset({"forget_project"}),
        "services/shared_outputs.py": frozenset(
            {
                "ALREADY_PUBLISHED",
                "candidate_of",
                "publish",
                "refuse_before_copying",
                "share",
                "shared_with_nobody",
                "source_now",
            }
        ),
        "services/person_artifacts.py": frozenset({"forget_reader", "hand_over_before_erasure"}),
        # S95-12: what a by-hand share refuses, asked for the person it acts for, and for a workflow's author
        "services/workflow_publications.py": frozenset(
            {"candidate_of", "group_named", "refuse_before_copying", "refuse_subject"}
        ),
    },
}

#: The MCP door's module for a person's artifacts (S95-09).
MCP_DOOR = "mcp/artifact_tools.py"
#: The functions it may ever use: the doors that read, the one way to a revision that keeps a reader to the
#: published version, and the fields of a head a door returned. A gesture or a write added to its `USES` is
#: refused: nothing is kept, shared, published or erased through MCP (ADR 0295 §8).
THE_MCP_DOOR_READS = frozenset(
    {
        "list_heads",
        "list_shared",
        "published_layout",
        "published_title",
        "readable_head",
        "revision_for",
        "shown",
    }
)
#: What it may import of the API, besides the one service: the page a listing takes, the error a door raises,
#: and the MCP door's own modules (`fence`: how it marks text as data). No model, no session, no other
#: service.
THE_MCP_DOOR_IMPORTS = frozenset({"deps", "errors", "fence", "tools"})

Function = ast.FunctionDef | ast.AsyncFunctionDef


def _docstrings(tree: ast.AST) -> set[int]:
    """The constants that are docstrings: prose may name a table or a column."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | Function | ast.ClassDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def _folded(node: ast.AST) -> str | None:
    """The text of a string constant, of constants put together with `+`, and of an f-string (its values
    left out): `"head_" + "id"` reads `head_id`."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(_folded(part) or " " for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _folded(node.left), _folded(node.right)
        return None if left is None and right is None else f"{left or ' '}{right or ' '}"
    return None


def _owners(tree: ast.Module) -> Iterator[tuple[str, ast.AST]]:
    """Every node under the name of the top-level function or class that holds it, `<module>` outside any."""
    for top in tree.body:
        owner = top.name if isinstance(top, Function | ast.ClassDef) else "<module>"
        for node in ast.walk(top):
            yield owner, node


def _naming_the_column(tree: ast.Module) -> set[str]:
    """Where `head_id` is an attribute, an argument, a parameter, a name, or a piece of a string."""
    prose = _docstrings(tree)
    return {
        owner
        for owner, node in _owners(tree)
        if (isinstance(node, ast.Attribute) and node.attr == COLUMN)
        or (isinstance(node, ast.keyword | ast.arg) and node.arg == COLUMN)
        or (isinstance(node, ast.Name) and node.id == COLUMN)
        or (id(node) not in prose and COLUMN in (_folded(node) or ""))
    }


def _models_named(tree: ast.Module) -> set[str]:
    """The models of a head, a grant and a first read the module names, and their tables in its strings."""
    found: set[str] = set()
    prose = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in MODELS:
            found.add(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in MODELS:
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom | ast.Import):
            found |= {alias.name for alias in node.names} & MODELS
        elif id(node) not in prose and (said := _folded(node)):
            found |= {table for table in TABLES if table in said}
    return found


def _is_a_model(node: ast.AST, models: frozenset[str]) -> bool:
    """Whether `node` is one of the models (`ArtifactRecord`, `models.ArtifactRecord`) or a column of one."""
    if isinstance(node, ast.Attribute):
        return node.attr in models or _is_a_model(node.value, models)
    return isinstance(node, ast.Name) and node.id in models


def _ways_around(tree: ast.Module, allowed: frozenset[str]) -> set[str]:
    """Where a revision is read in a way the search for `head_id` would miss: an attribute of a model looked
    up by name, raw SQL on the table, a revision got by its id, one selected without naming its work item.
    The functions in `allowed`, which may name `head_id`, are left to that search."""
    prose = _docstrings(tree)
    named = {
        owner
        for owner, node in _owners(tree)
        if isinstance(node, ast.Attribute) and node.attr == "work_item_id"
    }
    found: set[str] = set()
    for owner, node in _owners(tree):
        if id(node) not in prose and SQL_ON_REVISIONS.search(_folded(node) or ""):
            found.add(f"raw SQL on `artifacts` in {owner}")
        if not isinstance(node, ast.Call) or owner in allowed:
            continue
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        on_a_model = any(_is_a_model(argument, MODELS | {REVISION}) for argument in node.args)
        on_revisions = any(_is_a_model(argument, frozenset({REVISION})) for argument in node.args)
        if called in ("getattr", "attrgetter", "vars") and on_a_model:
            found.add(f"`{called}` on a model in {owner}")
        elif called in ("get", "get_one") and on_a_model:
            found.add(f"a row got by its id in {owner}")
        elif called in ("select", "delete", "update") and on_revisions and owner not in named:
            found.add(f"`{called}` of revisions without their work item in {owner}")
    return found


def violations(package: Path) -> list[str]:
    """Every place under `package` that names a person's artifact outside where it may."""
    found: list[str] = []
    for path in sorted(package.rglob("*.py")):
        relative = path.relative_to(package).as_posix()
        if relative.startswith(SKIPPED):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # a module that may name a model may name any table: a foreign key, an index, a message
        may = NAMES_THE_MODEL.get(relative, frozenset())
        tables = set(TABLES) if may or relative in NAMES_THE_TABLES else set()
        if surplus := _models_named(tree) - may - tables:
            found.append(f"{relative}: names {sorted(surplus)}")
        if relative not in NAMES_THE_MODEL:
            recording = (NAMES_THE_COLUMN.get(relative) or frozenset()) | ANY_REVISION.get(
                relative, frozenset()
            )
            found.extend(f"{relative}: {way}" for way in sorted(_ways_around(tree, recording)))
        where = _naming_the_column(tree)
        if not where:
            continue
        if relative not in NAMES_THE_COLUMN:
            found.append(f"{relative}: names `{COLUMN}` in {sorted(where)}")
            continue
        allowed = NAMES_THE_COLUMN[relative]
        if allowed is not None and where - allowed:
            found.append(f"{relative}: names `{COLUMN}` in {sorted(where - allowed)}")
    return found


# -- what each public function asks -------------------------------------------------------------------------


def _asks(function: ast.AST, question: str, helpers: frozenset[str]) -> bool:
    """Whether `function` calls `artifact_access.<question>` and does something with the answer, or calls one
    of `helpers`, the private functions of its module that do."""
    ignored = {id(node.value) for node in ast.walk(function) if isinstance(node, ast.Expr)}
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        if isinstance(called, ast.Name) and called.id in helpers:
            return True
        if (
            isinstance(called, ast.Attribute)
            and called.attr == question
            and isinstance(called.value, ast.Name)
            and called.value.id == "artifact_access"
            and id(node) not in ignored
        ):
            return True
    return False


def _helpers(functions: list[Function], question: str) -> frozenset[str]:
    return frozenset(
        node.name for node in functions if node.name.startswith("_") and _asks(node, question, frozenset())
    )


def _parameters(node: Function) -> set[str]:
    return {arg.arg for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]}


def undeclared_or_silent(
    source: str, *, doors: frozenset[str], gestures: frozenset[str], internal: frozenset[str]
) -> list[str]:
    """What is wrong with the public functions of a module that holds a person's artifacts: one that is
    declared nowhere, a door that does not ask `readable`, a gesture that does not ask `owns` or that is not
    handed the head a door returned, a class that is handed a session."""
    tree = ast.parse(source)
    functions = [node for node in tree.body if isinstance(node, Function)]
    readers, owners = _helpers(functions, "readable"), _helpers(functions, "owns")
    wrong: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            if any(isinstance(inner, ast.AsyncFunctionDef) for inner in ast.walk(node)):
                wrong.append(f"{node.name} (a class that reads: make it a declared function)")
            continue
        if not isinstance(node, Function) or node.name.startswith("_"):
            continue
        if node.name in doors:
            if not _asks(node, "readable", readers):
                wrong.append(f"{node.name} (a door that does not ask `artifact_access.readable`)")
        elif node.name in gestures:
            if "head" not in _parameters(node):
                wrong.append(f"{node.name} (takes no head: a gesture is handed the head a door returned)")
            elif not _asks(node, "owns", owners):
                wrong.append(f"{node.name} (a gesture that does not ask `artifact_access.owns`)")
        elif node.name not in internal:
            wrong.append(f"{node.name} (declared nowhere: a door, a gesture, or an internal helper?)")
    return wrong


def heads_looked_up(source: str) -> list[str]:
    """Where the sharing module looks a head up: `session.get(ArtifactHead, ...)`, `select(ArtifactHead)`."""
    return [
        f"looks a head up (line {node.lineno}): take the one a door returned"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and any(isinstance(arg, ast.Name) and arg.id == MODEL for arg in node.args)
    ]


def _declared(module: str) -> dict[str, frozenset[str]]:
    return {
        "doors": DOORS if module == "services/person_artifacts.py" else frozenset(),
        "gestures": GESTURES[module],
        "internal": frozenset(INTERNAL[module]),
    }


# -- who uses them ------------------------------------------------------------------------------------------


def _names_used(tree: ast.Module, module: str, *, among_services: bool) -> set[str]:
    """The names of the service `module` (`person_artifacts`, `artifact_grants`) another module uses: what
    it imports from it, and what it reads of it once imported. A router or a schema of the same name is not
    it: nor is `.person_artifacts` to a module that is not among the services itself."""
    used: set[str] = set()
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name.endswith(f"services.{module}") for alias in node.names):
                used.add("the whole module, by its dotted name")
        elif isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if source.split(".")[0] in ("routers", "schemas") or ".routers" in source or ".schemas" in source:
                continue
            if (source == module and among_services) or source.endswith(f"services.{module}"):
                used |= {alias.name for alias in node.names}
            elif source in ("", "services") or source.endswith(".services"):
                aliases |= {alias.asname or alias.name for alias in node.names if alias.name == module}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
            used.add(node.attr)
        arguments = node.args if isinstance(node, ast.Call) else []
        computed = isinstance(node, ast.Call) and getattr(node.func, "id", None) == "getattr"
        if computed and any(isinstance(arg, ast.Name) and arg.id in aliases for arg in arguments):
            used.add("a name computed at run time")
    return used


def undeclared_uses(package: Path) -> list[str]:
    """Every module that uses a function of the two services `USES` does not say it uses."""
    found: list[str] = []
    for path in sorted(package.rglob("*.py")):
        relative = path.relative_to(package).as_posix()
        if relative.startswith(SKIPPED):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for module, users in USES.items():
            if relative == module:
                continue
            used = _names_used(tree, Path(module).stem, among_services=relative.startswith("services/"))
            if surplus := used - users.get(relative, frozenset()):
                found.append(f"{relative}: uses {sorted(surplus)} of {module}")
    return found


def imports_a_query_or_a_rule(source: str) -> list[str]:
    """What the MCP door's module imports that could hold a query or a rule of its own."""
    wrong: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            wrong += [f"imports `{alias.name}` (line {node.lineno})" for alias in node.names]
        if not isinstance(node, ast.ImportFrom):
            continue
        module = node.module or ""
        if node.level == 0:
            allowed = module in {"__future__", "dataclasses", "datetime", "typing"}
        elif module == "services":
            allowed = {alias.name for alias in node.names} == {"person_artifacts"}
        else:
            allowed = module in THE_MCP_DOOR_IMPORTS
        if not allowed:
            names = ", ".join(sorted(alias.name for alias in node.names))
            wrong.append(f"imports {names} from `{'.' * node.level}{module}` (line {node.lineno})")
    return wrong


# -- the code as it is --------------------------------------------------------------------------------------


def test_a_persons_artifact_is_named_only_where_it_may_be() -> None:
    found = violations(API)
    assert not found, (
        "a person's artifact is read through `services.person_artifacts`, which asks "
        f"`artifact_access.readable` (ADR 0295 §8); these read it another way: {found}"
    )


def test_nothing_outside_the_api_names_a_persons_artifact() -> None:
    """A plugin, the orchestrator or a package that mapped or queried these tables would be one more door."""
    roots = [REPO / "apps" / "orchestrator" / "src", *sorted((REPO / "plugins").glob("*/src"))]
    roots += sorted((REPO / "packages").glob("*/src"))
    assert len(roots) > 3
    found = {
        root.relative_to(REPO).as_posix(): named
        for root in roots
        for path in sorted(root.rglob("*.py"))
        if (named := _models_named(ast.parse(path.read_text(encoding="utf-8"))))
    }
    assert not found


def test_the_allowlists_name_files_and_functions_that_exist() -> None:
    for relative in [*NAMES_THE_MODEL, *NAMES_THE_COLUMN, *NAMES_THE_TABLES]:
        assert (API / relative).is_file(), f"{relative} is gone: remove it from the allowlist"
    for relative, functions in NAMES_THE_COLUMN.items():
        tree = ast.parse((API / relative).read_text(encoding="utf-8"))
        where = _naming_the_column(tree)
        assert where, f"{relative} no longer names `{COLUMN}`: remove it from the allowlist"
        if functions is not None:
            assert functions <= where, f"{relative}: {sorted(functions - where)} no longer name `{COLUMN}`"
    for module, users in USES.items():
        for relative, names in users.items():
            tree = ast.parse((API / relative).read_text(encoding="utf-8"))
            used = _names_used(tree, Path(module).stem, among_services=relative.startswith("services/"))
            assert names <= used, f"{relative} no longer uses {sorted(names - used)} of {module}"


def test_every_public_function_is_declared_and_asks_what_it_must() -> None:
    for module in GESTURES:
        source = (API / module).read_text(encoding="utf-8")
        defined = {node.name for node in ast.parse(source).body if isinstance(node, Function)}
        declared = _declared(module)
        for kind, names in declared.items():
            assert names <= defined, f"{module}: {kind} that are gone: {sorted(names - defined)}"
        assert not undeclared_or_silent(source, **declared), module
    assert not heads_looked_up((API / "services" / "artifact_grants.py").read_text(encoding="utf-8"))


def test_every_other_module_says_what_it_uses() -> None:
    found = undeclared_uses(API)
    assert not found, (
        "a head is got from a door of `services.person_artifacts` (ADR 0295 §8): a module that uses another "
        f"of its functions, or one more, says so in USES: {found}"
    )


def test_the_mcp_door_only_reads_and_holds_no_query_of_its_own() -> None:
    doors = DOORS | frozenset().union(*GESTURES.values(), *INTERNAL.values())
    declared = USES["services/person_artifacts.py"][MCP_DOOR]
    assert declared & doors == THE_MCP_DOOR_READS, "the MCP door reads, and decides and writes nothing"
    assert MCP_DOOR not in USES["services/artifact_grants.py"]
    assert not imports_a_query_or_a_rule((API / MCP_DOOR).read_text(encoding="utf-8"))


# -- what the detectors see ---------------------------------------------------------------------------------


def _written(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_the_detector_sees_a_second_door(tmp_path: Path) -> None:
    _written(
        tmp_path,
        {
            "routers/a.py": "from ..db.models import ArtifactHead\n\nasync def get(session, id):\n"
            "    return await session.get(ArtifactHead, id)\n",
            "routers/b.py": "async def revisions(session, h):\n    return ArtifactRecord.head_id == h\n",
            "services/c.py": 'async def raw(session):\n    return text("SELECT * FROM artifact_heads")\n',
            "services/d.py": '"""Prose may say artifact_heads and head_id."""\n\n'
            'async def fine(session, models):\n    """So may artifact_grants, FROM artifacts."""\n'
            "    return models.WorkItem\n",
            "services/artifacts.py": "async def _record(session, head_id):\n    return head_id\n\n"
            "async def reader(session, row):\n    return row.head_id\n",
            "services/e.py": "def shared(session):\n    return select(ArtifactGrant.subject)\n",
            "migrations/m.py": 'TABLE = "artifact_heads"\n',
        },
    )
    assert violations(tmp_path) == [
        "routers/a.py: names ['ArtifactHead']",
        "routers/a.py: a row got by its id in get",
        "routers/b.py: names `head_id` in ['revisions']",
        "services/artifacts.py: names `head_id` in ['reader']",
        "services/c.py: names ['artifact_heads']",
        "services/e.py: names ['ArtifactGrant']",
    ]


def test_the_detector_sees_the_ways_around_the_column(tmp_path: Path) -> None:
    """The bypasses of the security review: raw SQL, `getattr` on a string put together, and what would come
    next: a revision got by its own id, or selected without a work item."""
    _written(
        tmp_path,
        {
            "routers/a.py": "async def raw(session, head):\n"
            '    return await session.execute(text("SELECT content FROM artifacts WHERE head_id = :h"))\n',
            "routers/b.py": "async def dynamic(session, head):\n"
            "    return select(ArtifactRecord).where(getattr(ArtifactRecord, 'head_' + 'id') == head,\n"
            "        ArtifactRecord.work_item_id.is_(None))\n",
            "routers/c.py": "async def computed(session, column, head):\n"
            "    ArtifactRecord.work_item_id\n"
            "    return select(ArtifactRecord).where(getattr(ArtifactRecord, column) == head)\n",
            "routers/d.py": "async def raw(session, column):\n"
            '    return await session.execute(text(f"SELECT content FROM artifacts WHERE {column} = 1"))\n',
            "routers/e.py": "async def by_id(session, id):\n"
            "    return await session.get(ArtifactRecord, id)\n\n"
            "async def all_of_them(session):\n    return select(ArtifactRecord)\n\n"
            "async def their_content(session):\n    return select(ArtifactRecord.content)\n\n"
            "async def of_a_ticket(session, item):\n"
            "    return select(ArtifactRecord).where(ArtifactRecord.work_item_id == item.id)\n",
        },
    )
    assert violations(tmp_path) == [
        "routers/a.py: raw SQL on `artifacts` in raw",
        "routers/a.py: names `head_id` in ['raw']",
        "routers/b.py: `getattr` on a model in dynamic",
        "routers/b.py: names `head_id` in ['dynamic']",
        "routers/c.py: `getattr` on a model in computed",
        "routers/d.py: raw SQL on `artifacts` in raw",
        "routers/e.py: `select` of revisions without their work item in all_of_them",
        "routers/e.py: `select` of revisions without their work item in their_content",
        "routers/e.py: a row got by its id in by_id",
    ]


def test_the_detector_sees_a_function_that_is_declared_nowhere_or_asks_nobody() -> None:
    """The other bypass of the review: a public function with no `principal`, which nothing examined."""
    source = (
        "async def _asked(session, principal, head_id):\n"
        "    return artifact_access.readable(principal, await session.get(H, head_id))\n\n"
        "def _the_owners(principal, head):\n"
        "    if not artifact_access.owns(principal, head):\n        raise not_found()\n\n"
        "async def readable_head(session, principal, head_id):\n    return await session.get(H, head_id)\n\n"
        "async def owned_head(session, principal, head_id):\n"
        "    return await _asked(session, principal, 1)\n\n"
        "async def list_heads(session, principal, page):\n"
        "    artifact_access.readable(principal, 1)\n    return await session.get(H, head_id)\n\n"
        "async def list_shared(session, principal, page):\n"
        "    return [h for h in rows if artifact_access.readable(principal, h)]\n\n"
        "async def head_by_id(session, head_id):\n    return await session.get(H, head_id)\n\n"
        "async def content_of(session, key, version):\n    return 1\n\n"
        "async def share(session, head, principal):\n    _the_owners(principal, head)\n\n"
        "async def unshare(session, head, principal, grant_id):\n    return None\n\n"
        "async def publish(session, principal, head_id):\n    _the_owners(principal, 1)\n\n"
        "async def shown(session, head):\n    return head\n\n"
        "class Finder:\n    async def head(self, session, id):\n        return await session.get(H, id)\n"
    )
    assert undeclared_or_silent(
        source,
        doors=frozenset({"readable_head", "owned_head", "list_heads", "list_shared"}),
        gestures=frozenset({"share", "unshare", "publish"}),
        internal=frozenset({"shown"}),
    ) == [
        "readable_head (a door that does not ask `artifact_access.readable`)",
        "list_heads (a door that does not ask `artifact_access.readable`)",
        "head_by_id (declared nowhere: a door, a gesture, or an internal helper?)",
        "content_of (declared nowhere: a door, a gesture, or an internal helper?)",
        "unshare (a gesture that does not ask `artifact_access.owns`)",
        "publish (takes no head: a gesture is handed the head a door returned)",
        "Finder (a class that reads: make it a declared function)",
    ]
    looked_up = "async def publish(session, head):\n    return await session.get(ArtifactHead, head.id)\n"
    assert heads_looked_up(looked_up) == ["looks a head up (line 2): take the one a door returned"]


def test_the_detector_sees_a_module_that_uses_a_helper_nobody_declared(tmp_path: Path) -> None:
    _written(
        tmp_path,
        {
            "main.py": "from .routers import person_artifacts\n\nROUTER = person_artifacts.router\n",
            "routers/conversations.py": "from ..services import person_artifacts\n\n"
            "async def artifacts(id, session):\n    return await person_artifacts.head_by_id(session, id)\n",
            "routers/person_artifacts.py": "from ..schemas.person_artifacts import ArtifactHeadDto\n"
            "from ..services import person_artifacts as held\n\n"
            "async def get(id, session):\n    return await held.unpublish(session, [id])\n",
            "routers/items.py": "async def late(session, id):\n"
            "    from ..services.person_artifacts import _asked\n    return await _asked(session, id)\n",
            "services/org_groups.py": "from . import artifact_grants\n\n"
            "async def gone(session):\n    await artifact_grants.forget_group(session, 1, 2)\n"
            "    return await getattr(artifact_grants, 'sh' + 'are')(session)\n",
            "schemas/search.py": "from .person_artifacts import ArtifactLayout\n",
            "services/late.py": "from .person_artifacts import latest\n",
            "services/whole.py": "import tranibor_api.services.person_artifacts\n",
        },
    )
    assert undeclared_uses(tmp_path) == [
        "routers/conversations.py: uses ['head_by_id'] of services/person_artifacts.py",
        "routers/items.py: uses ['_asked'] of services/person_artifacts.py",
        "routers/person_artifacts.py: uses ['unpublish'] of services/person_artifacts.py",
        "services/late.py: uses ['latest'] of services/person_artifacts.py",
        "services/org_groups.py: uses ['a name computed at run time'] of services/artifact_grants.py",
        "services/whole.py: uses ['the whole module, by its dotted name'] of services/person_artifacts.py",
    ]


def test_the_detector_sees_an_mcp_door_that_holds_a_query_or_a_rule() -> None:
    fine = (
        "from typing import Any\nfrom ..deps import Page\nfrom ..errors import ApiError\n"
        "from ..services import person_artifacts\nfrom .tools import Tool\n"
    )
    assert imports_a_query_or_a_rule(fine) == []
    another_way = (
        "import sqlalchemy\nfrom sqlalchemy import select\n"
        "from ..db.models import ArtifactRecord\n"
        "from ..services import artifact_grants, person_artifacts\n"
        "from ..services.artifact_access import readable\n"
    )
    assert imports_a_query_or_a_rule(another_way) == [
        "imports `sqlalchemy` (line 1)",
        "imports select from `sqlalchemy` (line 2)",
        "imports ArtifactRecord from `..db.models` (line 3)",
        "imports artifact_grants, person_artifacts from `..services` (line 4)",
        "imports readable from `..services.artifact_access` (line 5)",
    ]
