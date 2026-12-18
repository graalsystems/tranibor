import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ProjectOperations } from "@/components/project-operations";
import { api } from "@/lib/api";
import type { ProjectOperation } from "@/lib/types";

/**
 * A project's operations (S90-21): beside each policy, the approval conditions over the call's arguments, the
 * organisation's and the project's, either of which asks a person when a call matches it (ADR 0250).
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projectOperations: vi.fn(),
      tightenProjectOperation: vi.fn().mockResolvedValue({}),
      relaxProjectOperation: vi.fn().mockResolvedValue(undefined),
    },
  };
});

const row = (operation: string, extra: Partial<ProjectOperation> = {}): ProjectOperation => ({
  connector: "ledger",
  operation,
  access: "write",
  org_policy: "allowed",
  project_policy: null,
  effective_policy: "allowed",
  ...extra,
});

function show(items: ProjectOperation[]) {
  vi.mocked(api.projectOperations).mockResolvedValue({ items, meta: { has_more: false, next_cursor: null } } as never);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProjectOperations slug="billing" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.mocked(api.tightenProjectOperation).mockClear();
  vi.mocked(api.relaxProjectOperation).mockClear();
});

describe("the conditions of a project's operations (ADR 0250)", () => {
  it("shows the organisation's and the project's condition, each as written, and none where there is none", async () => {
    vi.mocked(api.projectOperations).mockResolvedValue({
      items: [
        row("pay", {
          org_approval_when: { properties: { amount: { minimum: 5000 } } },
          project_approval_when: { properties: { currency: { not: { const: "EUR" } } } },
        }),
        row("list_payments", { access: "read" }),
      ],
      meta: { has_more: false, next_cursor: null },
    } as never);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectOperations slug="billing" />
      </QueryClientProvider>,
    );
    const conditions = await screen.findByTestId("conditions-ledger-pay");
    expect(conditions).toHaveTextContent("conditional approval");
    expect(conditions).toHaveTextContent("The organisation's approval condition");
    expect(conditions).toHaveTextContent("amount is at least 5000");
    expect(conditions).toHaveTextContent("A rule also holds when the call leaves its argument out");
    expect(conditions).toHaveTextContent("The project's approval condition");
    expect(conditions).toHaveTextContent("It reads: currency.");
    expect(within(conditions).getAllByText(/"minimum": 5000/)).toHaveLength(1);
    expect(screen.getByTestId("conditions-ledger-list_payments")).not.toHaveTextContent("conditional approval");
  });

  it("writes the project's condition again with its policy and constraint, which a PUT would clear", async () => {
    show([
      row("pay", { project_policy: "allowed", project_arguments: { properties: { to: { const: "ACME" } } } }),
    ]);
    const editor = await screen.findByTestId("project-condition-ledger-pay");
    fireEvent.change(within(editor).getByLabelText("Argument of rule 1"), { target: { value: "amount" } });
    fireEvent.change(within(editor).getByLabelText("Value of rule 1"), { target: { value: "100" } });
    fireEvent.click(within(editor).getByRole("button", { name: "Set" }));
    await waitFor(() =>
      expect(api.tightenProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay", "allowed", {
        arguments: { properties: { to: { const: "ACME" } } },
        approval_when: { properties: { amount: { minimum: 100 } } },
      }),
    );
  });

  it("a policy chosen in the select keeps the project's constraint and condition, which the PUT would clear (#2993)", async () => {
    const constraint = { properties: { to: { const: "ACME" } } };
    const condition = { properties: { amount: { minimum: 100 } } };
    show([
      row("pay", { org_policy: "allowed", project_policy: "allowed", project_arguments: constraint, project_approval_when: condition }),
    ]);
    const select = await screen.findByLabelText("This project's policy for pay");
    fireEvent.change(select, { target: { value: "approval" } });
    // Beside `approval` a condition would never decide anything: the API refuses one, the constraint stays.
    await waitFor(() =>
      expect(api.tightenProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay", "approval", {
        arguments: constraint,
        approval_when: null,
      }),
    );
  });

  it("back to allowed, the select sends the condition again with the constraint (#2993)", async () => {
    const constraint = { properties: { to: { const: "ACME" } } };
    const condition = { properties: { amount: { minimum: 100 } } };
    show([
      row("pay", { org_policy: "allowed", project_policy: null, project_arguments: constraint, project_approval_when: condition }),
    ]);
    fireEvent.change(await screen.findByLabelText("This project's policy for pay"), { target: { value: "allowed" } });
    await waitFor(() =>
      expect(api.tightenProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay", "allowed", {
        arguments: constraint,
        approval_when: condition,
      }),
    );
  });

  it("clearing a rule that holds nothing else removes it; an operation that already asks a person takes none", async () => {
    show([
      row("pay", { project_approval_when: { properties: { amount: { minimum: 100 } } } }),
      row("refund", { org_policy: "approval", effective_policy: "approval" }),
    ]);
    const editor = await screen.findByTestId("project-condition-ledger-pay");
    fireEvent.click(within(editor).getByRole("button", { name: "Clear the condition" }));
    await waitFor(() => expect(api.relaxProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay"));
    expect(api.tightenProjectOperation).not.toHaveBeenCalled();
    expect(screen.queryByTestId("conditions-ledger-refund")).toBeNull();
  });

  it("clearing the condition removes the allowed rule that setting it wrote, not leaving an allowed line", async () => {
    // What the API answers once a condition was set on an operation the project left as the organisation's.
    show([
      row("pay", { project_policy: "allowed", project_approval_when: { properties: { amount: { minimum: 100 } } } }),
    ]);
    const editor = await screen.findByTestId("project-condition-ledger-pay");
    fireEvent.click(within(editor).getByRole("button", { name: "Clear the condition" }));
    await waitFor(() => expect(api.relaxProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay"));
    expect(api.tightenProjectOperation).not.toHaveBeenCalled();
  });

  it("clearing the condition of a rule that also constrains the arguments keeps the rule", async () => {
    show([
      row("pay", {
        project_policy: "allowed",
        project_arguments: { properties: { to: { const: "ACME" } } },
        project_approval_when: { properties: { amount: { minimum: 100 } } },
      }),
    ]);
    const editor = await screen.findByTestId("project-condition-ledger-pay");
    fireEvent.click(within(editor).getByRole("button", { name: "Clear the condition" }));
    await waitFor(() =>
      expect(api.tightenProjectOperation).toHaveBeenCalledWith("billing", "ledger", "pay", "allowed", {
        arguments: { properties: { to: { const: "ACME" } } },
        approval_when: null,
      }),
    );
    expect(api.relaxProjectOperation).not.toHaveBeenCalled();
  });
});
