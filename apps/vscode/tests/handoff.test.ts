// SPDX-License-Identifier: Apache-2.0
import type { WorkItemHandoff } from "@tranibor/contracts/api";
import { describe, expect, it } from "vitest";
import { handoffMarkdown, isWorkItemReference, localCommand } from "../src/code/handoff";

function handoff(extra: Partial<WorkItemHandoff> = {}): WorkItemHandoff {
  return {
    work_item_id: "wi-1",
    key: "FON-123",
    title: "Renew the lease",
    state: "implement",
    state_display: "Implementing",
    paused: false,
    fields: {},
    workspace: null,
    specification: null,
    recap: null,
    refused_gates: [],
    check_log: null,
    pending_question: null,
    held_by: null,
    last_run: null,
    ...extra,
  };
}

describe("the command that opens a session", () => {
  it("is `tranibor code --item` and the work item's key", () => {
    expect(localCommand("FON-123")).toBe("tranibor code --item FON-123");
    expect(localCommand("0f3a9c1e-77b2-4c1d-9d0e-1a2b3c4d5e6f")).toContain("--item 0f3a9c1e");
  });

  it.each(["", "FON 123", "FON-1; rm -rf ~", "$(id)", "a`b", "-x", "FON-1\n"])(
    "refuses a reference a shell would read: %j",
    (value) => {
      expect(isWorkItemReference(value)).toBe(false);
      expect(() => localCommand(value)).toThrow(RangeError);
    },
  );
});

describe("the handoff page", () => {
  it("names the item and its state, and nothing else when the item has nothing more", () => {
    const page = handoffMarkdown(handoff({ paused: true }));
    expect(page).toContain("# FON-123 — Renew the lease");
    expect(page).toContain("State: **Implementing** (paused)");
    expect(page).not.toContain("## Specification");
    expect(page).not.toContain("## Gates");
    expect(page).not.toContain("## Check log");
  });

  it("falls back on the id when the item has no key", () => {
    expect(handoffMarkdown(handoff({ key: null }))).toContain("# wi-1 — Renew the lease");
  });

  it("gives the spec, the recap, the refused gates and the check log", () => {
    const page = handoffMarkdown(
      handoff({
        workspace: {
          url: "https://git.example.com/acme/x.git",
          name: "x",
          base_ref: "main",
          work_ref: "tranibor/renew",
          head: "abc123",
        },
        specification: "Renew on the first of the month.",
        recap: {
          run_id: "r1",
          stage: "implement",
          text: "I changed the date logic.",
          truncated: true,
          withheld: false,
        },
        refused_gates: [{ name: "tests_pass", detail: "2 failed", annotations: ["a.py:3"] }],
        check_log: { lines: ["FAILED a.py", "```", "end"], truncated: true, ref: "abc123" },
        pending_question: { request_id: "q1", kind: "question", text: "Which lease?" },
        held_by: { code_session_id: "s1", user_display: "Lea", since: "2026-12-21T10:00:00Z" },
        last_run: { id: "r1", stage: "implement", status: "failed", ended_at: "2026-12-21T09:00:00Z" },
        fields: { priority: "high" },
      }),
    );
    expect(page).toContain("work branch `tranibor/renew` at `abc123`");
    expect(page).toContain("Held by a code session of Lea since 2026-12-21T10:00:00Z.");
    expect(page).toContain("Last run: implement — failed");
    expect(page).toContain("## Waiting for a person (question)\n\nWhich lease?");
    expect(page).toContain("## Specification\n\nRenew on the first of the month.");
    expect(page).toContain("I changed the date logic.\n\n_(cut)_");
    expect(page).toContain("- **tests_pass**: 2 failed\n  - a.py:3");
    expect(page).toContain("## Check log (abc123), the end of it");
    expect(page).toContain('- `priority`: "high"');
  });

  it("cannot be closed early by a log that holds a fence", () => {
    const page = handoffMarkdown(
      handoff({ check_log: { lines: ["```", "x"], truncated: false, ref: null } }),
    );
    expect(page).toContain("````text\n```\nx\n````");
  });

  it("says a withheld recap is withheld and prints none of it", () => {
    const page = handoffMarkdown(
      handoff({ recap: { run_id: "r1", stage: "implement", text: "", truncated: false, withheld: true } }),
    );
    expect(page).toContain("keeps this recap from you");
  });

  it("falls back on a dash for a last run without a stage, and a holder without a name", () => {
    const page = handoffMarkdown(
      handoff({
        last_run: { id: "r1", stage: null, status: "failed", ended_at: null },
        held_by: { code_session_id: "s1", user_display: null, since: "t" },
      }),
    );
    expect(page).toContain("Last run: — — failed");
    expect(page).toContain("of someone since");
  });
});
