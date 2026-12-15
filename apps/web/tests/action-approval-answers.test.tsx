import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ActionPage from "@/app/p/[slug]/actions/[id]/page";
import { DecisionDAction, parsedArguments } from "@/components/actions/decision";
import { api } from "@/lib/api";
import type { Action } from "@/lib/types";

/**
 * An action's page (S90-21): why a person decides it (the approval condition that matched, ADR 0250 §5), a
 * rejection's reason, which the agent reads, and an approver's answer with changed arguments, confirmed by a
 * second person (ADR 0251 §5). The decision box offers the change only where the API would take it.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, projectAction: vi.fn(), decideAction: vi.fn() } };
});

const call = (args: Record<string, unknown>) => ({
  effect: "connector.call",
  with: { connector: "ledger", operation: "pay", arguments: args },
});

const proposed: Action = {
  id: "a1",
  origin: "tool",
  kind: "ledger.pay",
  title: "pays a supplier (ledger)",
  status: "pending_approval",
  run_id: "run-1",
  justification: "the agent pays the invoice",
  params: { arguments: { amount: 9000, to: "ACME" } },
  effects: [call({ amount: 9000, to: "ACME" })],
  approval: {
    approvers: [{ role: "approver", min: 2 }],
    step_up_minutes: 10,
    reason: { level: "organisation", path: "/amount" },
  },
  decisions: [],
  journal: [],
} as unknown as Action;

async function open(action: Action) {
  vi.mocked(api.projectAction).mockResolvedValue(action);
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense fallback={null}>
          <ActionPage params={Promise.resolve({ slug: "billing", id: action.id })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
  await screen.findByText(action.title);
}

beforeEach(() => vi.mocked(api.decideAction).mockReset());

describe("why a person decides (ADR 0250 §5)", () => {
  it("the page says which level's condition matched, and where", async () => {
    await open(proposed);
    expect(screen.getByTestId("approval-reason")).toHaveTextContent(
      "The organisation's approval condition matched this call's arguments, at /amount.",
    );
    expect(screen.getByTestId("approval-rule")).toHaveTextContent("Needs 2 approval(s), from: approver.");
    expect(screen.getByTestId("approval-rule")).toHaveTextContent("0 of 2 given");
  });

  it("an action no condition raised says no such thing", async () => {
    await open({ ...proposed, approval: { approvers: [{ role: "approver", min: 2 }] } } as Action);
    expect(screen.queryByTestId("approval-reason")).toBeNull();
  });
});

describe("a rejection's reason (ADR 0251)", () => {
  it("is shown with who rejected, and that the agent reads it", async () => {
    await open({
      ...proposed,
      status: "rejected",
      decisions: [{ by: "lea@acme.dev", decision: "reject", reason: "wrong supplier: pay ACME Ltd", at: "2026-12-08T10:00:00Z" }],
    } as Action);
    const rejection = screen.getByTestId("rejection-reason");
    expect(rejection).toHaveTextContent("Rejected by lea@acme.dev");
    expect(rejection).toHaveTextContent("wrong supplier: pay ACME Ltd");
    expect(rejection).toHaveTextContent("The agent that proposed the call reads this reason.");
  });
});

describe("an approver's changed arguments, and the second person's confirmation (ADR 0251 §5)", () => {
  const changed = {
    by: "lea@acme.dev",
    decision: "approve",
    at: "2026-12-08T10:00:00Z",
    arguments: { amount: 900, to: "ACME" },
    replaces: { amount: 9000, to: "ACME" },
  };

  it("shows each changed argument as proposed and as it will run, and that the change waits for someone else", async () => {
    await open({ ...proposed, effects: [call(changed.arguments)], decisions: [changed] } as unknown as Action);
    const change = screen.getByTestId("argument-change-0");
    expect(change).toHaveTextContent("lea@acme.dev approved with changed arguments");
    expect(change).toHaveTextContent("amount");
    expect(change).toHaveTextContent("9000");
    expect(change).toHaveTextContent("900");
    // The argument the approver left as it was is not listed: the header and one row.
    expect(within(change).getAllByRole("row")).toHaveLength(2);
    expect(screen.getByTestId("change-confirmation")).toHaveTextContent(
      "The call lea@acme.dev changed waits for another approver to confirm it.",
    );
    expect(screen.getByTestId("approval-rule")).toHaveTextContent("1 of 2 given");
  });

  it("says who confirmed the changed call once it is approved", async () => {
    await open({
      ...proposed,
      status: "approved",
      decisions: [changed, { by: "max@acme.dev", decision: "approve", at: "2026-12-08T10:05:00Z" }],
    } as unknown as Action);
    expect(screen.getByTestId("change-confirmation")).toHaveTextContent("The changed call was confirmed by max@acme.dev.");
  });
});

describe("the decision box (ADR 0251 §5)", () => {
  const mount = (action: Action) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DecisionDAction projet="billing" action={action} />
      </QueryClientProvider>,
    );

  it("says above the reason that the agent reads it", () => {
    mount(proposed);
    expect(screen.getByTestId("agent-reads-reason")).toHaveTextContent("The agent that proposed this call reads your reason");
  });

  it("approves with changed arguments, written as JSON, and says a second person confirms", async () => {
    vi.mocked(api.decideAction).mockResolvedValue(proposed);
    mount(proposed);
    fireEvent.click(screen.getByRole("button", { name: "Approve with changes" }));
    const box = screen.getByTestId("approve-with-changes");
    expect(box).toHaveTextContent("another approver must confirm the changed call");
    const field = screen.getByRole("textbox", { name: "The call's arguments, as they will run (JSON)" });
    expect(JSON.parse((field as HTMLTextAreaElement).value)).toEqual({ amount: 9000, to: "ACME" });
    const approve = screen.getByRole("button", { name: "Approve the changed call" });
    expect(approve).toBeDisabled(); // unchanged: the API refuses it
    fireEvent.change(field, { target: { value: "[1]" } });
    expect(approve).toBeDisabled();
    fireEvent.change(field, { target: { value: '{"amount": 900, "to": "ACME"}' } });
    fireEvent.click(approve);
    await waitFor(() =>
      expect(api.decideAction).toHaveBeenCalledWith("billing", "a1", {
        decision: "approve",
        arguments: { amount: 900, to: "ACME" },
      }),
    );
  });

  it("offers no change under a rule of one approval, and says to reject with a message", () => {
    mount({ ...proposed, approval: { approvers: [{ role: "approver", min: 1 }] } } as Action);
    expect(screen.queryByRole("button", { name: "Approve with changes" })).toBeNull();
    expect(screen.getByTestId("no-change-under-one")).toHaveTextContent("reject it with a message");
  });

  it("offers no change for a workflow's action", () => {
    mount({ ...proposed, origin: "transition", run_id: null } as unknown as Action);
    expect(screen.queryByRole("button", { name: "Approve with changes" })).toBeNull();
    expect(screen.queryByTestId("agent-reads-reason")).toBeNull();
  });

  it("reads only a JSON object", () => {
    expect(parsedArguments('{"a": 1}')).toEqual({ a: 1 });
    expect(parsedArguments("[1]")).toBeNull();
    expect(parsedArguments("{")).toBeNull();
  });
});

describe("the plan of a deployment (ADR 0302)", () => {
  it("is a list the approver reads, and each effect is named by the operation it calls", async () => {
    const sync = { effect: "connector.call", with: { connector: "argocd", operation: "sync_application", arguments: {} } };
    await open({
      ...proposed,
      origin: "transition",
      justification: "Deployment through `argocd`:\n\n- **api**: `aaa` → `bbb`.\n  - updates: Deployment/api",
      effects: [sync],
    } as unknown as Action);
    const plan = within(screen.getByTestId("justification"));
    expect(plan.getAllByRole("listitem")).toHaveLength(2);
    expect(plan.getByText("api")).toBeInTheDocument();
    expect(screen.getByText("argocd / sync_application")).toBeInTheDocument();
  });
});
