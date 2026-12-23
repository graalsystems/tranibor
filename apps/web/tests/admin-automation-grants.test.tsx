// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AutomationGrantsAdmin } from "@/components/automation-grants-admin";
import { ApiError, api } from "@/lib/api";
import { pick } from "./pick";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      automationGrants: vi.fn(),
      createAutomationGrant: vi.fn(),
      revokeAutomationGrant: vi.fn(),
      orgConnector: vi.fn(),
      members: vi.fn(),
      orgGroups: vi.fn(),
    },
  };
});

const grant = (over: Record<string, unknown> = {}) => ({
  id: "g1",
  connector: "ledger",
  operations: [
    {
      name: "list_lines",
      arguments: { properties: { card: { const: "1" } }, required: ["card"] },
    },
  ],
  members: ["ana@example.test"],
  groups: ["finance"],
  expires_at: "2027-03-18T23:59:00Z",
  reason: null,
  granted_by: "admin@example.test",
  created_at: "2026-12-18T10:00:00Z",
  revoked_at: null,
  revoked_by: null,
  state: "live",
  ...over,
});
const list = (over: Record<string, unknown> = {}) => ({
  can_change: true,
  items: [grant(), grant({ id: "g2", state: "revoked" })],
  grantable: [
    {
      name: "ledger",
      title: "Ledger",
      operations: [
        {
          name: "list_lines",
          description: "lines",
          arguments: ["archived", "card", "count", "state"],
        },
        { name: "get_line", description: null, arguments: ["id"] },
      ],
    },
  ],
  ...over,
});

function show(automations?: "on" | "off") {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <AutomationGrantsAdmin org="northwind" automations={automations} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.automationGrants).mockResolvedValue(list() as never);
  vi.mocked(api.createAutomationGrant).mockResolvedValue(grant() as never);
  vi.mocked(api.revokeAutomationGrant).mockResolvedValue(undefined as never);
  vi.mocked(api.orgConnector).mockResolvedValue({
    name: "ledger",
    operations: [
      {
        name: "list_lines",
        input_schema: {
          properties: {
            card: { type: "string" },
            count: { type: "integer" },
            state: { type: "string", enum: ["open", "closed"] },
            archived: { type: "boolean" },
          },
        },
      },
      { name: "get_line", input_schema: { properties: { id: {} } } },
    ],
  } as never);
  vi.mocked(api.members).mockResolvedValue({
    items: [
      {
        user_id: "u1",
        email: "ana@example.test",
        org: "northwind",
        role: "contributor",
      },
      {
        user_id: "u2",
        email: "ben@example.test",
        org: "northwind",
        role: "contributor",
      },
    ],
    meta: { has_more: false },
  } as never);
  vi.mocked(api.orgGroups).mockResolvedValue({
    items: [{ slug: "finance", name: "Finance" }],
    meta: { has_more: false },
  } as never);
});

describe("Reads granted to automations, on the Automations page of the administration (S102-09)", () => {
  it("lists each grant with its state, and revokes a live one only", async () => {
    show();
    const live = await screen.findByTestId("automation-grant-g1");
    expect(
      within(live).getByText("list_lines").closest("li"),
    ).toHaveTextContent("list_lines: only card = 1");
    expect(
      within(live).getByText("ana@example.test, finance"),
    ).toBeInTheDocument();
    const revoked = screen.getByTestId("automation-grant-g2");
    expect(within(revoked).getByText("Revoked")).toBeInTheDocument();
    expect(within(revoked).queryByRole("button")).toBeNull();
    fireEvent.click(within(live).getByRole("button", { name: "Revoke" }));
    await waitFor(() =>
      expect(api.revokeAutomationGrant).toHaveBeenCalledWith("northwind", "g1"),
    );
  });

  it("grants the operations ticked, each with its constraint, to the members and groups picked from the directory", async () => {
    show();
    const form = await screen.findByTestId("automation-grant-form");
    fireEvent.change(within(form).getByLabelText("Connector"), {
      target: { value: "ledger" },
    });
    fireEvent.click(within(form).getByRole("checkbox", { name: /list_lines/ }));
    fireEvent.change(
      within(form).getByLabelText("Argument constraint of list_lines"),
      { target: { value: '{"properties": {"card": {"const": "1"}}}' } },
    );
    const members = within(form).getByLabelText("Members");
    await pick(members, "ana@example.test");
    await pick(members, "ben@example.test");
    await pick(within(form).getByLabelText("Groups"), "finance");
    fireEvent.click(within(form).getByRole("button", { name: "Grant" }));
    await waitFor(() => expect(api.createAutomationGrant).toHaveBeenCalled());
    const [org, body] = vi.mocked(api.createAutomationGrant).mock.calls[0]!;
    expect(org).toBe("northwind");
    expect(body).toMatchObject({
      connector: "ledger",
      operations: [
        {
          name: "list_lines",
          arguments: { properties: { card: { const: "1" } } },
        },
      ],
      members: ["ana@example.test", "ben@example.test"],
      groups: ["finance"],
    });
    expect(Date.parse(body.expires_at)).toBeGreaterThan(Date.now());
  });

  it("says why the API refused, and refuses a constraint that is not JSON before sending", async () => {
    vi.mocked(api.createAutomationGrant).mockRejectedValue(
      new ApiError(422, {
        title: "Automation grant refused",
        detail: "`get_line` writes: a write is never granted",
        code: "write_not_grantable",
      } as never),
    );
    show();
    const form = await screen.findByTestId("automation-grant-form");
    fireEvent.change(within(form).getByLabelText("Connector"), {
      target: { value: "ledger" },
    });
    fireEvent.click(within(form).getByRole("checkbox", { name: /get_line/ }));
    fireEvent.change(
      within(form).getByLabelText("Argument constraint of get_line"),
      { target: { value: "{not json" } },
    );
    fireEvent.click(within(form).getByRole("button", { name: "Grant" }));
    expect(
      await screen.findByText("The constraint of get_line is not valid JSON."),
    ).toBeInTheDocument();
    expect(api.createAutomationGrant).not.toHaveBeenCalled();

    fireEvent.change(
      within(form).getByLabelText("Argument constraint of get_line"),
      { target: { value: "" } },
    );
    await pick(within(form).getByLabelText("Members"), "ana@example.test");
    fireEvent.click(within(form).getByRole("button", { name: "Grant" }));
    expect(
      await screen.findByText("`get_line` writes: a write is never granted"),
    ).toBeInTheDocument();
  });

  it("says the grants take effect only once automations are on, and keeps them (S102-10)", async () => {
    const { unmount } = show("off");
    expect(
      await screen.findByTestId("automation-grants-off"),
    ).toHaveTextContent(
      "take effect only once an administrator turns automations on",
    );
    expect(
      await screen.findByTestId("automation-grant-g1"),
    ).toBeInTheDocument();
    unmount();
    show("on");
    expect(
      await screen.findByTestId("automation-grant-g1"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("automation-grants-off")).toBeNull();
  });

  it("offers no form to whoever may not grant", async () => {
    vi.mocked(api.automationGrants).mockResolvedValue(
      list({ can_change: false }) as never,
    );
    show();
    const live = await screen.findByTestId("automation-grant-g1");
    expect(within(live).queryByRole("button")).toBeNull();
    expect(screen.queryByTestId("automation-grant-form")).toBeNull();
  });
});

/** The form, on the ledger, with `operation` ticked and one member picked. */
async function ticked(operation = "list_lines") {
  show();
  const form = await screen.findByTestId("automation-grant-form");
  fireEvent.change(within(form).getByLabelText("Connector"), {
    target: { value: "ledger" },
  });
  fireEvent.click(
    within(form).getByRole("checkbox", { name: new RegExp(operation) }),
  );
  await pick(within(form).getByLabelText("Members"), "ana@example.test");
  return form;
}

const limit = (form: HTMLElement, name: string, value: string) =>
  fireEvent.change(
    within(form).getByLabelText(`Limit of ${name} for list_lines`),
    { target: { value } },
  );
const type = (form: HTMLElement, label: string, value: string) =>
  fireEvent.change(within(form).getByLabelText(label), {
    target: { value },
  });
const advanced = (form: HTMLElement) =>
  within(form).getByLabelText<HTMLTextAreaElement>(
    "Argument constraint of list_lines",
  );
const grantIt = (form: HTMLElement) =>
  fireEvent.click(within(form).getByRole("button", { name: "Grant" }));
const sentOperations = async () => {
  await waitFor(() => expect(api.createAutomationGrant).toHaveBeenCalled());
  return vi.mocked(api.createAutomationGrant).mock.calls[0]![1].operations;
};
const WARNING = "No limit: they may read everything this operation returns.";

describe("Limiting a granted read from fields (S108-08)", () => {
  it("writes the fields as the JSON Schema that is sent, each limited argument required", async () => {
    const form = await ticked();
    await within(form).findByLabelText("Limit of card for list_lines");
    expect(within(form).getByText(WARNING)).toBeInTheDocument();
    limit(form, "card", "values");
    type(form, "Values of card for list_lines", "C-1");
    limit(form, "count", "range");
    type(form, "Minimum of count for list_lines", "1");
    type(form, "Maximum of count for list_lines", "5");
    limit(form, "state", "values");
    fireEvent.click(within(form).getByRole("checkbox", { name: "closed" }));
    limit(form, "archived", "false");
    expect(within(form).queryByText(WARNING)).toBeNull();
    const schema = {
      properties: {
        archived: { const: false },
        card: { const: "C-1" },
        count: { type: "integer", minimum: 1, maximum: 5 },
        state: { const: "closed" },
      },
      required: ["archived", "card", "count", "state"],
    };
    expect(JSON.parse(advanced(form).value)).toEqual(schema);
    grantIt(form);
    expect(await sentOperations()).toEqual([
      { name: "list_lines", arguments: schema },
    ]);
  });

  it("grants with no limit after saying so, without blocking", async () => {
    const form = await ticked();
    expect(within(form).getByText(WARNING)).toBeInTheDocument();
    grantIt(form);
    expect(await sentOperations()).toEqual([
      { name: "list_lines", arguments: null },
    ]);
  });

  it("does not send an unfinished limit as no limit", async () => {
    const form = await ticked();
    await within(form).findByLabelText("Limit of card for list_lines");
    limit(form, "card", "values");
    grantIt(form);
    expect(
      await screen.findByText(
        "list_lines: give a value for card, or choose “No limit”.",
      ),
    ).toBeInTheDocument();
    expect(api.createAutomationGrant).not.toHaveBeenCalled();
  });

  it("keeps a rule the fields cannot say exactly as written, and leaves them off", async () => {
    const form = await ticked();
    await within(form).findByLabelText("Limit of card for list_lines");
    const written = { properties: { card: { pattern: "^C-" } } };
    fireEvent.change(advanced(form), {
      target: { value: JSON.stringify(written) },
    });
    expect(within(form).getByText(/was written by hand/)).toBeInTheDocument();
    expect(
      within(form).getByLabelText("Limit of card for list_lines"),
    ).toBeDisabled();
    expect(within(form).queryByText(WARNING)).toBeNull();
    grantIt(form);
    expect(await sentOperations()).toEqual([
      { name: "list_lines", arguments: written },
    ]);
  });

  it("reads a rule typed under Advanced into the fields when they can say it", async () => {
    const form = await ticked();
    await within(form).findByLabelText("Limit of card for list_lines");
    fireEvent.change(advanced(form), {
      target: {
        value: '{"properties":{"card":{"const":"C-9"}},"required":["card"]}',
      },
    });
    expect(
      within(form).getByLabelText("Values of card for list_lines"),
    ).toHaveValue("C-9");
    limit(form, "count", "values");
    type(form, "Values of count for list_lines", "2");
    grantIt(form);
    expect(await sentOperations()).toEqual([
      {
        name: "list_lines",
        arguments: {
          properties: { card: { const: "C-9" }, count: { const: 2 } },
          required: ["card", "count"],
        },
      },
    ]);
  });

  it("says each granted operation's limit, none, or a custom rule with the rule to open", async () => {
    vi.mocked(api.automationGrants).mockResolvedValue(
      list({
        items: [
          grant({
            operations: [
              { name: "open", arguments: null },
              {
                name: "bounded",
                arguments: {
                  properties: {
                    card: { enum: ["C-1", "C-2"] },
                    count: { type: "integer", minimum: 1, maximum: 5 },
                  },
                  required: ["card", "count"],
                },
              },
              // It may be left out: saying "only card = 1" would be wrong.
              {
                name: "loose",
                arguments: { properties: { card: { const: "1" } } },
              },
            ],
          }),
        ],
      }) as never,
    );
    show();
    const row = await screen.findByTestId("automation-grant-g1");
    const line = (name: string) => within(row).getByText(name).closest("li");
    expect(line("open")).toHaveTextContent("open: no limit");
    expect(line("bounded")).toHaveTextContent(
      "bounded: only card = C-1 or C-2 and count between 1 and 5",
    );
    expect(line("loose")).toHaveTextContent("loose: a custom rule");
    expect(line("loose")).not.toHaveTextContent("only");
    expect(within(row).getByText("Show the rule of loose")).toBeInTheDocument();
  });

  it("says an operation has no description", async () => {
    show();
    const form = await screen.findByTestId("automation-grant-form");
    type(form, "Connector", "ledger");
    expect(within(form).getByText("No description")).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("checkbox", { name: /get_line/ }));
    expect(
      within(form).getByText(
        "This operation has no description: ask who runs the connector what it returns",
      ),
    ).toBeInTheDocument();
    expect(
      await within(form).findByText("Can only be limited under Advanced."),
    ).toBeInTheDocument();
  });

  it("searches the operations when there are more than ten, keeping the ticked ones", async () => {
    const many = Array.from({ length: 11 }, (_, i) => ({
      name: `read_${i}`,
      description: i === 7 ? "the invoices" : "rows",
      arguments: [],
    }));
    vi.mocked(api.automationGrants).mockResolvedValue(
      list({
        grantable: [{ name: "ledger", title: "Ledger", operations: many }],
      }) as never,
    );
    show();
    const form = await screen.findByTestId("automation-grant-form");
    type(form, "Connector", "ledger");
    fireEvent.click(within(form).getByRole("checkbox", { name: /read_2/ }));
    type(form, "Search operations", "invoices");
    expect(
      within(form).getByRole("checkbox", { name: /read_7/ }),
    ).toBeInTheDocument();
    expect(
      within(form).getByRole("checkbox", { name: /read_2/ }),
    ).toBeChecked();
    expect(within(form).queryByRole("checkbox", { name: /read_3/ })).toBeNull();
  });

  it("has no search field for a few operations", async () => {
    show();
    const form = await screen.findByTestId("automation-grant-form");
    type(form, "Connector", "ledger");
    expect(within(form).queryByLabelText("Search operations")).toBeNull();
  });
});
