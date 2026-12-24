// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import {
  actionFamily,
  actionLabel,
  changePairs,
  consumedKeys,
  correlatedIds,
  outcomeOf,
  shortId,
  targetHref,
  targetName,
} from "@/lib/audit";
import { en } from "@/lib/i18n/en";

const t = (key: keyof typeof en) => en[key];

describe("the audit helpers (ADR 0276)", () => {
  it("takes the longest known prefix as the family, and `other` for none", () => {
    expect(actionFamily("org.connector.revoke")).toBe("connector");
    expect(actionFamily("org.update")).toBe("policy");
    expect(actionFamily("assistant.knowledge.bind")).toBe("knowledge");
    expect(actionFamily("assistant.bind")).toBe("plugin");
    expect(actionFamily("agent.release")).toBe("agent");
    expect(actionFamily("outpost.poll_conflict")).toBe("chain");
    expect(actionFamily("outpost.revoke")).toBe("project");
    expect(actionFamily("org.connectorx")).toBe("policy");
    expect(actionFamily("connected_account.connect")).toBe("member");
    expect(actionFamily("project.operation.relax")).toBe("connector");
    expect(actionFamily("zz.unknown")).toBe("other");
  });

  it("labels an action by family and verb, and falls back to the raw last segment", () => {
    expect(actionLabel(t, "org.connector.revoke")).toBe("Connectors · Revoke");
    expect(actionLabel(t, "agent.frobnicate")).toBe("Agents · frobnicate");
    expect(actionLabel(t, "zz.unknown")).toBe("unknown");
  });

  it("names personal use as such, and an owner's decision on a shared memory as knowledge", () => {
    expect(actionFamily("conversation.create")).toBe("personal");
    expect(actionFamily("conversation.file.erase")).toBe("personal");
    expect(actionFamily("assistant.memory.export")).toBe("personal");
    expect(actionFamily("assistant.memory.decide")).toBe("knowledge");
    expect(actionFamily("assistant.task.update")).toBe("personal");
    expect(actionFamily("write_batch.refuse")).toBe("work");
    expect(actionLabel(t, "conversation.model")).toBe("Personal use · Model changed");
    expect(actionLabel(t, "assistant.memory.erase")).toBe("Personal use · Erase");
  });

  it("places a member's space, its automations and its policy", () => {
    expect(actionFamily("space.erase")).toBe("member");
    expect(actionFamily("space_policy.update")).toBe("policy");
    expect(actionLabel(t, "space_automation.pause")).toBe("Personal use · Pause");
    expect(actionLabel(t, "agent.promotion.withdraw")).toBe("Agents · Withdraw");
  });

  it("shortens an id to eight characters", () => {
    expect(shortId("01a25b4d-a11c-7614")).toBe("01a25b4d");
    expect(shortId(null)).toBe("");
  });

  it("infers the outcome from the payload, in order, then from a refusing verb", () => {
    const o = (action: string, payload: Record<string, unknown>) => outcomeOf({ action, payload });
    expect(o("x.y", { ok: true, outcome: "failed" })).toBe("ok");
    expect(o("x.y", { ok: false })).toBe("failed");
    expect(o("x.y", { outcome: "succeeded" })).toBe("ok");
    expect(o("x.y", { outcome: "denied" })).toBe("refused");
    expect(o("x.y", { decision: "approved", status: "failed" })).toBe("decided:approved");
    expect(o("x.y", { status: "error" })).toBe("failed");
    expect(o("egress.request.refuse", {})).toBe("refused");
    expect(o("session.surface.deny", {})).toBe("refused");
    expect(o("member.add", {})).toBeNull();
  });

  it("reads each before/after shape", () => {
    expect(changePairs({ before: { a: 1, b: 2 }, after: { a: 1, b: 3, c: 4 } })).toEqual([
      { field: "b", before: 2, after: 3 },
      { field: "c", before: undefined, after: 4 },
    ]);
    expect(changePairs({ before: "x", after: "y" })).toEqual([{ field: "value", before: "x", after: "y" }]);
    expect(changePairs({ previous: "projects", availability: "organisation" })).toEqual([
      { field: "availability", before: "projects", after: "organisation" },
    ]);
    expect(changePairs({ previous_version: "1.0", version: "1.1" })).toEqual([
      { field: "version", before: "1.0", after: "1.1" },
    ]);
    expect(changePairs({ mode_before: "a", mode: "b" })).toEqual([{ field: "mode", before: "a", after: "b" }]);
    expect(changePairs({ from_workflow: "w1", to_workflow: "w2" })).toEqual([
      { field: "workflow", before: "w1", after: "w2" },
    ]);
    expect(changePairs({ name: "x", version: "2" })).toEqual([]);
  });

  it("consumes only the keys of the shapes a payload really has", () => {
    expect([...consumedKeys({ name: "x", version: "2" })]).toEqual([]);
    expect([...consumedKeys({ previous_version: "1", version: "2", name: "x" })].sort()).toEqual([
      "previous_version",
      "version",
    ]);
  });

  it("links a target only inside the session's organisation", () => {
    const base = { org: "acme", target_type: "user", target_id: "u 1", payload: {} };
    expect(targetHref(base, "acme")).toBe("/admin/members/u%201");
    expect(targetHref(base, "globex")).toBeNull();
    expect(targetHref({ ...base, org: null }, "acme")).toBeNull();
    expect(targetHref(base, null)).toBeNull();
    expect(targetHref({ ...base, target_type: "egress_rule", target_id: "r1" }, "acme")).toBe("/admin/egress/r1");
    expect(
      targetHref({ ...base, target_type: "org_connector", payload: { name: "jira" } }, "acme"),
    ).toBe("/connectors/installed/jira");
    expect(targetHref({ ...base, target_type: "org_connector" }, "acme")).toBeNull();
    expect(targetHref({ ...base, target_type: "outpost", payload: { outpost: "lab" } }, "acme")).toBe("/admin/outposts/lab");
    expect(targetHref({ ...base, target_type: "group", payload: { group: "g" } }, "acme")).toBe("/admin/groups/g");
    expect(targetHref({ ...base, target_type: "plugin" }, "acme")).toBe("/library/plugins/installed");
    expect(targetHref({ ...base, target_type: "agent", payload: { slug: "triager" } }, "acme")).toBe("/agents/triager");
    expect(targetHref({ ...base, target_type: "agent" }, "acme")).toBeNull();
    expect(targetHref({ ...base, target_type: "project", payload: { slug: "billing" } }, "acme")).toBe("/p/billing");
    expect(targetHref({ ...base, target_type: "run" }, "acme")).toBeNull();
  });

  it("names a target by its payload name or slug, else its short id", () => {
    expect(targetName({ target_id: "abcdefghij", payload: { name: "jira" } })).toBe("jira");
    expect(targetName({ target_id: "abcdefghij", payload: { slug: "s" } })).toBe("s");
    expect(targetName({ target_id: "abcdefghij", payload: {} })).toBe("abcdefgh");
  });

  it("lists the correlated ids of a payload", () => {
    expect(correlatedIds({ payload: { request_id: "r1", work_item_id: "w1", other: "x" } })).toEqual([
      { key: "request_id", value: "r1" },
      { key: "work_item_id", value: "w1" },
    ]);
  });
});
