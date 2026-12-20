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
      members: vi.fn(),
      orgGroups: vi.fn(),
    },
  };
});

const grant = (over: Record<string, unknown> = {}) => ({
  id: "g1",
  connector: "ledger",
  operations: [
    { name: "list_lines", arguments: { properties: { card: { const: "1" } } } },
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
        { name: "list_lines", description: "lines", arguments: ["card"] },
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
      within(live).getByText("list_lines (bounded arguments)"),
    ).toBeInTheDocument();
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
    expect(await screen.findByTestId("automation-grants-off")).toHaveTextContent(
      "take effect only once an administrator turns automations on",
    );
    expect(await screen.findByTestId("automation-grant-g1")).toBeInTheDocument();
    unmount();
    show("on");
    expect(await screen.findByTestId("automation-grant-g1")).toBeInTheDocument();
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
