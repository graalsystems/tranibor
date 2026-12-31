// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AdminSpacesPage from "@/app/admin/spaces/page";
import { adminGroups } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import { formOf, policyOf, SPACE_POLICY_DEFAULTS } from "@/lib/space-policy-form";
import type { OrgSpace } from "@/lib/types";

/**
 * Administration › Spaces (S105-10, ADR 0348 §6 and §7): the policy form writes the organisation's policy whole, and
 * the table shows each member's space as amounts and counts, never anything that is in it.
 */
const session = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("next/navigation", () => ({ usePathname: () => "/admin/spaces", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    orgs: [{ slug: "acme", name: "Acme" }],
    me: { memberships: [{ org: "acme", project_slug: null, role: session.role }] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, spacePolicy: vi.fn(), putSpacePolicy: vi.fn(), orgSpaces: vi.fn() } };
});

const row = (changes: Partial<OrgSpace> = {}): OrgSpace => ({
  user: { id: "u1", display_name: "Ann Archer", email: "ann@acme.test" },
  state: "active",
  month_spent_usd: 18.4,
  month_cap_usd: 50,
  automations_active: 3,
  last_activity_at: "2026-12-21T08:00:00Z",
  ...changes,
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AdminSpacesPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  session.role = "org_admin";
  vi.mocked(api.spacePolicy).mockResolvedValue(SPACE_POLICY_DEFAULTS);
  vi.mocked(api.orgSpaces).mockResolvedValue({
    // A field the contract does not have, as a careless server might add it: the table draws only its columns.
    items: [row({ title: "Plan for the merger" } as Partial<OrgSpace>), row({ user: { id: "u2", display_name: "Bob", email: "bob@acme.test" }, state: "frozen", month_cap_usd: null, last_activity_at: null })],
    meta: { has_more: true, next_cursor: "c2" },
  });
});

describe("the members' spaces", () => {
  it("shows whose space, its state, the month against the cap, the active automations and the last activity: nothing else", async () => {
    show();
    const table = await screen.findByTestId("org-spaces-table");
    const [ann, bob] = within(table).getAllByTestId("org-space-row");
    const cells = (tr: HTMLElement) => within(tr).getAllByRole("cell").map((cell) => cell.textContent);
    expect(cells(ann!)[0]).toBe("Ann Archerann@acme.test");
    expect(cells(ann!)[1]).toBe("Active");
    expect(cells(ann!)[2]).toMatch(/18\.40 \/ \S*50\.00/);
    expect(cells(ann!)[3]).toBe("3");
    expect(cells(bob!).slice(1)).toEqual(["Frozen", expect.stringMatching(/18\.40$/), "3", "Never"]);
    expect(table.textContent).not.toContain("merger");
    expect(within(table).getAllByRole("columnheader")).toHaveLength(5);
  });

  it("searches and filters on the server, and reads the next page on demand", async () => {
    show();
    await screen.findByTestId("org-spaces-table");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search by name or e-mail" }), { target: { value: " ann " } });
    await waitFor(() => expect(api.orgSpaces).toHaveBeenCalledWith("acme", expect.objectContaining({ q: "ann" })));
    fireEvent.change(screen.getByRole("combobox", { name: "State" }), { target: { value: "frozen" } });
    await waitFor(() =>
      expect(api.orgSpaces).toHaveBeenCalledWith("acme", expect.objectContaining({ q: "ann", state: "frozen" })),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
    await waitFor(() => expect(api.orgSpaces).toHaveBeenCalledWith("acme", expect.objectContaining({ cursor: "c2" })));
  });

  it("is not read for a member who does not administer the organisation", async () => {
    session.role = "contributor";
    show();
    expect(await screen.findAllByText("Only an administrator of the organisation reads and sets this.")).toHaveLength(2);
    expect(api.orgSpaces).not.toHaveBeenCalled();
    expect(api.spacePolicy).not.toHaveBeenCalled();
  });
});

describe("the policy of spaces", () => {
  it("writes the whole policy from the form", async () => {
    vi.mocked(api.putSpacePolicy).mockImplementation(async (_org, body) => body);
    show();
    const card = await screen.findByTestId("space-policy");
    const cap = await within(card).findByLabelText("Monthly cap per person (USD)");
    fireEvent.change(cap, { target: { value: "25" } });
    fireEvent.change(within(card).getByLabelText("Hosts a run may reach"), { target: { value: "example.com" } });
    fireEvent.click(within(card).getByLabelText("Assistants keep a memory"));
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.putSpacePolicy).toHaveBeenCalledWith("acme", {
        ...SPACE_POLICY_DEFAULTS,
        month_cap_usd: 25,
        network: { allow_domains: ["example.com"], deny_domains: [] },
        memory_enabled: false,
      }),
    );
  });

  it("leaves an engine that may reuse queries out of spaces until the administrator ticks it, and says what it means", async () => {
    vi.mocked(api.putSpacePolicy).mockImplementation(async (_org, body) => body);
    show();
    const card = await screen.findByTestId("space-policy");
    const box = await within(card).findByLabelText(
      "Web search may go through an engine that may reuse what people search for",
    );
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/or does not say whether it does.*policy ceiling accepts query reuse too/);
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.putSpacePolicy).toHaveBeenCalledWith("acme", SPACE_POLICY_DEFAULTS));
    expect(SPACE_POLICY_DEFAULTS.search_query_reuse_allowed).toBe(false);
    fireEvent.click(box);
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.putSpacePolicy).toHaveBeenLastCalledWith("acme", {
        ...SPACE_POLICY_DEFAULTS,
        search_query_reuse_allowed: true,
      }),
    );
  });

  it("refuses an amount that is not one, before anything is sent", async () => {
    show();
    const card = await screen.findByTestId("space-policy");
    fireEvent.change(await within(card).findByLabelText("Cap of one run (USD)"), { target: { value: "lots" } });
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    expect(await within(card).findByText("An amount in USD, or empty for none.")).toBeTruthy();
    expect(api.putSpacePolicy).not.toHaveBeenCalled();
  });

  it("reads an empty cap as none, and the defaults back unchanged", () => {
    expect(policyOf(formOf(SPACE_POLICY_DEFAULTS))).toEqual(SPACE_POLICY_DEFAULTS);
    expect(policyOf({ ...formOf({}), monthCap: "" })).toMatchObject({ month_cap_usd: null });
    expect(policyOf({ ...formOf({}), runRetention: "0" })).toEqual({ field: "runRetention", problem: "days" });
  });

  it("has its entry in the administration, after the automations", () => {
    const labels = adminGroups([]).flatMap((group) => group.entries.map((entry) => entry.href));
    expect(labels.slice(labels.indexOf("/admin/automations"), labels.indexOf("/admin/automations") + 2)).toEqual([
      "/admin/automations",
      "/admin/spaces",
    ]);
  });
});
