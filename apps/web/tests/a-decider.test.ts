import { describe, expect, it } from "vitest";
import { addressedTo, requestLabel, requestSummary, splitByAddressee, waitingTickets, waitingInProject } from "@/lib/a-decider";
import type { Action, HumanRequest, PendingItem, WorkItemDto } from "@/lib/types";

const MAINTENANT = Date.parse("2026-10-08T12:00:00Z");
const heure = (h: number) => new Date(MAINTENANT + h * 3_600_000).toISOString();

const ticket = (id: string, request?: Partial<HumanRequest>) =>
  ({
    id,
    title: id,
    pending_request: request ? { id: `hr-${id}`, kind: "approval", payload: {}, requested_at: heure(-1), ...request } : null,
  }) as unknown as WorkItemDto;

describe("what waits for a person (S23-02)", () => {
  it("keeps only the tickets stopped on a request that no one has decided yet", () => {
    const tickets = [ticket("libre"), ticket("attend", {}), ticket("decide", { decided_at: heure(-0.5) })];
    expect(waitingTickets(tickets, MAINTENANT).map((a) => a.item.id)).toEqual(["attend"]);
  });

  it("puts what is late first, then the nearest due date, then what has waited the longest", () => {
    const tickets = [
      ticket("sans-echeance-recent", { requested_at: heure(-1) }),
      ticket("echeance-lointaine", { due_at: heure(48) }),
      ticket("sans-echeance-ancien", { requested_at: heure(-30) }),
      ticket("en-retard", { due_at: heure(-2) }),
      ticket("echeance-proche", { due_at: heure(3) }),
    ];
    const attentes = waitingTickets(tickets, MAINTENANT);
    expect(attentes.map((a) => a.item.id)).toEqual([
      "en-retard",
      "echeance-proche",
      "echeance-lointaine",
      "sans-echeance-ancien",
      "sans-echeance-recent",
    ]);
    expect(attentes.filter((a) => a.overdue).map((a) => a.item.id)).toEqual(["en-retard"]);
  });

  it("puts what holds open work items back before the due dates, and counts only the open ones", () => {
    const waitsFor = (id: string, blockers: { id: string; closed?: boolean }[], closed = false) =>
      ({
        id,
        title: id,
        closed_at: closed ? heure(-1) : null,
        blocked_by: blockers.map((b) => ({ id: b.id, tracker_key: b.id, project_slug: "p", title: b.id, closed: !!b.closed })),
        pending_request: null,
      }) as unknown as WorkItemDto;
    const tickets = [
      ticket("due-soon", { due_at: heure(3) }),
      ticket("holds-two", {}),
      ticket("holds-one", {}),
      ticket("late", { due_at: heure(-2) }),
      waitsFor("a", [{ id: "holds-two" }, { id: "holds-one" }]),
      waitsFor("b", [{ id: "holds-two" }]),
      waitsFor("done", [{ id: "holds-one" }], true),
      waitsFor("c", [{ id: "due-soon", closed: true }]),
    ];
    const waiting = waitingTickets(tickets, MAINTENANT);
    expect(waiting.map((a) => a.item.id)).toEqual(["late", "holds-two", "holds-one", "due-soon"]);
    expect(Object.fromEntries(waiting.map((a) => [a.item.id, a.blocks]))).toEqual({
      late: 0,
      "holds-two": 2,
      "holds-one": 1,
      "due-soon": 0,
    });
  });

  it("names the request by its question or its summary, otherwise by its kind, in words", () => {
    const base = { id: "h", requested_at: heure(0) } as const;
    expect(requestSummary({ ...base, kind: "question", payload: { question: "Which currency? " } })).toBe(
      "Which currency?",
    );
    expect(requestSummary({ ...base, kind: "approval", payload: { summary: "Approve the spec" } })).toBe(
      "Approve the spec",
    );
    expect(requestSummary({ ...base, kind: "scope_change", payload: {} })).toBe("scope change");
    expect(requestLabel("a_new_kind")).toBe("a new kind");
  });
});

describe("what waits in one project (S39-04)", () => {
  const action = (id: string, project_slug: string) => ({ id, project_slug }) as unknown as Action;
  it("keeps the project's actions; its budget alerts are narrowed by the server, not here", () => {
    const narrowed = waitingInProject([action("a1", "billing-api"), action("a2", "checkout-web")], "billing-api");
    expect(narrowed.map((a) => a.id)).toEqual(["a1"]);
  });
});

describe("whom a waiting ticket is addressed to (#2399)", () => {
  const step = (workItem: string, request: string, kind: PendingItem["kind"] = "human_step") =>
    ({ kind, id: request, what: "", where: { work_item_id: workItem }, since: heure(-1) }) as unknown as PendingItem;

  it("keeps as the person's only the requests `GET /me/pending` lists as their human steps", () => {
    const waiting = waitingTickets([ticket("mine", {}), ticket("theirs", {}), ticket("action", {})], MAINTENANT);
    const { mine, others } = splitByAddressee(waiting, [step("mine", "hr-mine"), step("action", "hr-action", "governed_action")]);
    expect(mine.map((a) => a.item.id)).toEqual(["mine"]);
    expect(others.map((a) => a.item.id).sort()).toEqual(["action", "theirs"]);
  });

  it("matches a request on its work item too: two tickets whose requests share an id are not confused", () => {
    const waiting = waitingTickets([ticket("a", { id: "hr1" }), ticket("b", { id: "hr1" })], MAINTENANT);
    const { mine, others } = splitByAddressee(waiting, [step("a", "hr1")]);
    expect(mine.map((a) => a.item.id)).toEqual(["a"]);
    expect(others.map((a) => a.item.id)).toEqual(["b"]);
  });

  it("says whom a request is addressed to, in words", () => {
    expect(addressedTo({ assignee: { group: "buyers", user: null, reassigned: false } })).toBe("the group buyers");
    expect(addressedTo({ assignee: { user: "lea@acme.dev", group: null, reassigned: false } })).toBe("lea@acme.dev");
    expect(addressedTo({ assignee: { user: "lea@acme.dev", group: "buyers", reassigned: false } })).toBe(
      "lea@acme.dev, then the group buyers once its SLA has passed",
    );
    expect(addressedTo({ assignee: null })).toBe("anyone who may decide in the project");
  });
});
