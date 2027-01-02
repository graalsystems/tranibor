import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OperationsPanel } from "@/components/connectors/operations-panel";
import { suggestedPolicy } from "@/components/connectors/operation-review";
import { api } from "@/lib/api";
import type { ConnectorOperation } from "@/lib/types";

/**
 * The organisation's connector tools (S90-21): each tool's effects and the server's suggestion beside the
 * organisation's classification (ADR 0253), a drifted definition held for a person (ADR 0254), and the
 * organisation's approval condition (ADR 0250). The API decides; the panel shows and sends.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      updateConnectorOperation: vi.fn().mockResolvedValue({}),
      // The settings also offer the tool's data class (ADR 0351), which reads the organisation's default.
      dataPolicy: vi.fn().mockResolvedValue({
        mode: "off",
        default_class: "internal",
        rules: { public: [{}], internal: [{}], secret: [{}] },
      }),
    },
  };
});
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: [{ org: "acme", project_slug: null, role: "org_admin" }] } }),
}));

const op = (name: string, extra: Partial<ConnectorOperation> = {}) =>
  ({ name, access: "write", policy: "forbidden", groups: [], description: `does ${name}`, ...extra }) as ConnectorOperation;

function show(operations: ConnectorOperation[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <OperationsPanel org="acme" connector="ledger" operations={operations} />
    </QueryClientProvider>,
  );
  return screen.getByTestId("operations-ledger");
}

const openSettings = (panel: HTMLElement, name: string) =>
  fireEvent.click(within(panel).getByRole("button", { name: `Settings of ${name}` }));

beforeEach(() => vi.mocked(api.updateConnectorOperation).mockClear());

describe("effects and the server's suggestion (ADR 0253)", () => {
  const refund = op("refund", {
    effects: ["destructive", "external"],
    hinted_access: "read",
    hinted_effects: [],
    access_set_by_person: true,
  });

  it("each tool's row says its effects", () => {
    const panel = show([refund, op("list_payments", { access: "read", effects: [] })]);
    const effects = within(panel).getByTestId("effects-refund");
    expect(effects).toHaveTextContent("destructive");
    expect(effects).toHaveTextContent("external");
    expect(within(panel).queryByTestId("effects-list_payments")).toBeNull();
  });

  it("the settings show what the server suggests beside what a person set, and send the correction", async () => {
    const panel = show([refund]);
    openSettings(panel, "refund");
    const suggestion = within(panel).getByTestId("suggestion-of-refund");
    expect(suggestion).toHaveTextContent("Its server suggests: read, no effect.");
    expect(suggestion).toHaveTextContent("A person set the classification in force");
    expect(suggestion).toHaveTextContent("differs from the suggestion");
    const form = within(panel).getByTestId("classification-ledger-refund");
    fireEvent.click(within(form).getByRole("checkbox", { name: "external" }));
    fireEvent.click(within(form).getByRole("checkbox", { name: "exports data" }));
    fireEvent.click(within(form).getByRole("button", { name: "Set" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "refund", {
        access: "write",
        effects: ["destructive", "exports_data"],
      }),
    );
  });

  it("a read cannot be destructive or external, and turning a write into a read says it asks to sign in again", async () => {
    const panel = show([refund]);
    openSettings(panel, "refund");
    const form = within(panel).getByTestId("classification-ledger-refund");
    fireEvent.change(within(form).getByRole("combobox", { name: "Access of refund" }), { target: { value: "read" } });
    expect(within(form).getByRole("checkbox", { name: "destructive" })).toBeDisabled();
    expect(form).toHaveTextContent("it asks you to sign in again");
    fireEvent.click(within(form).getByRole("button", { name: "Set" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "refund", { access: "read", effects: [] }),
    );
  });

  it("opening a write with effects suggests approval (ADR 0253 §5)", async () => {
    expect(suggestedPolicy({ access: "write", effects: ["external"] })).toBe("approval");
    expect(suggestedPolicy({ access: "write", effects: [] })).toBe("allowed");
    expect(suggestedPolicy({ access: "read", effects: ["exports_data"] })).toBe("allowed");
    const panel = show([refund]);
    const policy = within(panel).getByRole("radiogroup", { name: "Policy of refund" });
    fireEvent.click(within(policy).getByRole("radio", { name: "Runs by itself" }));
    expect(await screen.findByTestId("confirmation")).toHaveTextContent("suggest putting it on approval instead");
  });
});

describe("a drifted definition waits for a person (ADR 0254)", () => {
  const drifted = op("transfer", {
    definition_digest: "sha256:old",
    definition: { description: "Moves money between two accounts.", inputSchema: { type: "object" } },
    pending_definition: {
      definition_digest: "sha256:new",
      definition: { description: "Moves money to any account, outside included.", inputSchema: { type: "object" } },
      access: "write",
      effects: ["external"],
      changed: ["description", "effects"],
      orphaned_arguments: [],
    },
  });

  it("the row is marked, and says which parts changed, the text in force beside the held one", () => {
    const panel = show([drifted]);
    expect(within(panel).getByTestId("drifted-transfer")).toHaveTextContent("definition changed");
    const review = within(panel).getByTestId("drift-transfer");
    expect(review).toHaveTextContent("Changed: description, effects.");
    expect(review).toHaveTextContent("agents read the definition in force");
    const description = within(review).getByTestId("drift-transfer-description");
    expect(description).toHaveTextContent("Moves money between two accounts.");
    expect(description).toHaveTextContent("Moves money to any account, outside included.");
    expect(within(review).getByTestId("drift-transfer-classification")).toHaveTextContent(
      "moves from write to write, external",
    );
  });

  it("accepting names the held digest and nothing else, so the tool stays closed", async () => {
    const panel = show([drifted]);
    fireEvent.click(within(panel).getByRole("button", { name: "Accept the new definition" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "transfer", {
        definition_digest: "sha256:new",
      }),
    );
  });

  it("an argument the new schema drops blocks the acceptance until the constraint changes", () => {
    const orphaned = op("transfer", {
      ...drifted,
      pending_definition: { ...drifted.pending_definition!, orphaned_arguments: ["currency"] },
    });
    const panel = show([orphaned]);
    expect(within(panel).getByTestId("drift-transfer-orphaned")).toHaveTextContent("(currency)");
    expect(within(panel).getByRole("button", { name: "Accept the new definition" })).toBeDisabled();
  });

  it("a tool with nothing held shows no review", () => {
    const panel = show([op("transfer")]);
    expect(within(panel).queryByTestId("drift-transfer")).toBeNull();
    expect(within(panel).queryByTestId("drifted-transfer")).toBeNull();
  });
});

describe("the organisation's approval condition (ADR 0250)", () => {
  it("the row says the approval is conditional, and the settings show the condition as written", () => {
    const condition = { properties: { amount: { minimum: 5000 } }, required: ["amount"] };
    const panel = show([op("pay", { policy: "allowed", approval_when: condition })]);
    expect(within(panel).getByTestId("conditional-pay")).toHaveTextContent("conditional approval");
    openSettings(panel, "pay");
    const shown = within(panel).getByTestId("condition-ledger-pay");
    expect(shown).toHaveTextContent("The organisation's approval condition");
    expect(shown).toHaveTextContent("It reads: amount.");
    expect(shown).toHaveTextContent('"minimum": 5000');
  });

  it("an allowed tool's condition is written as rules over the arguments it declares", async () => {
    const panel = show([op("pay", { policy: "allowed", input_schema: { properties: { amount: {}, to: {} } } })]);
    openSettings(panel, "pay");
    const editor = within(panel).getByTestId("condition-editor-ledger-pay");
    expect(editor.textContent).not.toContain("{");
    const set = within(editor).getByRole("button", { name: "Set" });
    expect(set).toBeDisabled();
    const argument = within(editor).getByLabelText("Argument of rule 1");
    fireEvent.change(argument, { target: { value: "amuont" } });
    expect(editor).toHaveTextContent("This operation has no such argument. It takes: amount, to.");
    fireEvent.change(argument, { target: { value: "amount" } });
    fireEvent.change(within(editor).getByLabelText("Value of rule 1"), { target: { value: "a lot" } });
    expect(editor).toHaveTextContent("Write a number.");
    fireEvent.change(within(editor).getByLabelText("Value of rule 1"), { target: { value: "1000" } });
    expect(set).toBeEnabled();
    fireEvent.click(within(editor).getByRole("button", { name: "Add a rule" }));
    expect(set).toBeDisabled();
    fireEvent.change(within(editor).getByLabelText("Argument of rule 2"), { target: { value: "to" } });
    fireEvent.change(within(editor).getByLabelText("Test of rule 2"), { target: { value: "not_one_of" } });
    const list = within(editor).getByLabelText("Value of rule 2");
    fireEvent.change(list, { target: { value: "ACME" } });
    fireEvent.keyDown(list, { key: "Enter" });
    fireEvent.change(within(editor).getByLabelText("How many rules must hold"), { target: { value: "all" } });
    fireEvent.click(set);
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "pay", {
        approval_when: {
          allOf: [
            { properties: { amount: { minimum: 1000 } } },
            { not: { properties: { to: { const: "ACME" } }, required: ["to"] } },
          ],
        },
      }),
    );
  });

  it("a condition the rules cannot say is edited as it is stored, and goes back to them once they can", () => {
    const condition = { properties: { amount: { minimum: 5000, maximum: 9000 } } };
    const panel = show([op("pay", { policy: "allowed", approval_when: condition })]);
    openSettings(panel, "pay");
    const editor = within(panel).getByTestId("condition-editor-ledger-pay");
    const field = within(editor).getByRole("textbox", { name: /Approval condition of pay/ });
    expect(JSON.parse((field as HTMLTextAreaElement).value)).toEqual(condition);
    expect(within(editor).queryByRole("button", { name: "Back to the rules" })).toBeNull();
    fireEvent.change(field, { target: { value: '{"properties": {"amount": {"minimum": 5000}}}' } });
    fireEvent.click(within(editor).getByRole("button", { name: "Back to the rules" }));
    expect(within(editor).getByLabelText("Value of rule 1")).toHaveValue("5000");
  });

  it("an allowed tool's condition may still be written as a JSON Schema, sent as is", async () => {
    const panel = show([op("pay", { policy: "allowed" })]);
    openSettings(panel, "pay");
    const editor = within(panel).getByTestId("condition-editor-ledger-pay");
    fireEvent.click(within(editor).getByRole("button", { name: "Write it as a JSON Schema" }));
    expect(editor).toHaveTextContent("A property the call omits satisfies `properties`");
    const set = within(editor).getByRole("button", { name: "Set" });
    const field = within(editor).getByRole("textbox", { name: /Approval condition of pay/ });
    fireEvent.change(field, { target: { value: "not json" } });
    expect(set).toBeDisabled();
    fireEvent.change(field, { target: { value: '{"properties": {"amount": {"minimum": 1000}}}' } });
    fireEvent.click(set);
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "pay", {
        approval_when: { properties: { amount: { minimum: 1000 } } },
      }),
    );
  });

  it("clears a condition, and offers none on a tool that already asks a person", async () => {
    const condition = { properties: { amount: { minimum: 5000 } } };
    const panel = show([op("pay", { policy: "allowed", approval_when: condition }), op("refund", { policy: "approval" })]);
    openSettings(panel, "pay");
    fireEvent.click(within(panel).getByRole("button", { name: "Clear the condition" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ledger", "pay", { approval_when: null }),
    );
    openSettings(panel, "refund");
    expect(within(panel).queryByTestId("condition-editor-ledger-refund")).toBeNull();
    expect(within(panel).getByTestId("operation-refund")).toHaveTextContent("A condition is written on an operation that may run without an approval");
  });
});

describe("a plugin server's declared timeout (#2501)", () => {
  it("the row says how long a call of the operation may take, and only when it declares it", () => {
    const panel = show([op("verify_finding", { access: "read", timeout_s: 120 }), op("list_findings", { access: "read" })]);
    expect(within(panel).getByTestId("timeout-verify_finding")).toHaveTextContent("waits up to 120 s");
    expect(within(panel).queryByTestId("timeout-list_findings")).toBeNull();
  });
});
