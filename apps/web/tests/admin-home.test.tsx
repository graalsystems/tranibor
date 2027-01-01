import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import type { LucideIcon } from "lucide-react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AdminPage from "@/app/admin/page";
import { adminGroups } from "@/components/shell/navigation";
import { ApiError, api } from "@/lib/api";

/** The administration's overview: figures and links, no form (owner review of 2026-12-22). */
const nav = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => nav, usePathname: () => "/admin" }));
const session = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    orgs: [{ slug: "northwind", name: "Northwind", currency: "EUR" }],
    me: { memberships: [{ org: "northwind", role: session.role, project_slug: null }] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const names = ["orgEgress", "mcpRequests", "budgetAlerts", "orgCosts", "policyCeiling", "platformCapacity", "adminSections", "codeSessionsSetting"];
  return { ...real, api: { ...real.api, ...Object.fromEntries(names.map((name) => [name, vi.fn()])) } };
});

/** What names a drawn pictogram: the classes Lucide gives it (`lucide-wallet`), whatever its size or ink. */
const drawing = (classes: string | null | undefined) =>
  (classes ?? "").split(/\s+/).filter((name) => name.startsWith("lucide-")).sort().join(" ");
const drawingOf = (icon: LucideIcon) => drawing(/class="([^"]*)"/.exec(renderToStaticMarkup(createElement(icon)))?.[1]);

const page = (items: unknown[]) => ({ items, meta: { has_more: false, next_cursor: null } }) as never;
const forbidden = () => new ApiError(403, { title: "Forbidden" });

function wrap() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AdminPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  session.role = "org_admin";
  window.location.hash = "";
  vi.mocked(api.orgEgress).mockResolvedValue({ mode: "enforce", ceiling: {}, rules: [], requests: [{ id: "1" }, { id: "2" }], can_decide: true } as never);
  vi.mocked(api.mcpRequests).mockResolvedValue({ ...(page([]) as object), can_decide: true } as never);
  vi.mocked(api.budgetAlerts).mockResolvedValue(page([{ id: "b1" }]));
  const today = new Date().toISOString().slice(0, 10);
  vi.mocked(api.orgCosts).mockResolvedValue({
    group_by: "day",
    rows: [{ key: today, cost_usd: 10, cost_eur: 9 }],
    total: { cost_usd: 10, cost_eur: 9, budget_usd: 100, budget_set: true },
  } as never);
  vi.mocked(api.policyCeiling).mockResolvedValue({ ceiling: null } as never);
  vi.mocked(api.platformCapacity).mockResolvedValue({ scope: "organisations", read_at: "2026-12-22T10:00:00Z", agents_running: 4, jobs_running: 2, queued: 3, report_every_s: 60 } as never);
  vi.mocked(api.adminSections).mockResolvedValue([]);
});

describe("the administration's overview", () => {
  it("holds links and figures, and no form", async () => {
    const { container } = wrap();
    await screen.findByText("€9.00");
    expect(container.querySelectorAll("form, input, select, textarea, button")).toHaveLength(0);
  });

  it("links to every section of the sidebar but itself, in a box per group", async () => {
    vi.mocked(api.adminSections).mockResolvedValue([{ id: "scim", title: "SCIM provisioning" }] as never);
    wrap();
    const sections = screen.getByTestId("admin-sections");
    await within(sections).findByRole("link", { name: "SCIM provisioning" });
    const groups = adminGroups([{ id: "scim", title: "SCIM provisioning" }], { outposts: true, apps: true });
    expect(within(sections).getAllByRole("heading").map((h) => h.textContent)).toEqual(groups.map((g) => g.title));
    expect(within(sections).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(
      groups.flatMap((g) => g.entries.map((e) => e.href)).filter((href) => href !== "/admin"),
    );
  });

  it("says what each section of the core is for", () => {
    wrap();
    for (const link of within(screen.getByTestId("admin-sections")).getAllByRole("link"))
      expect(link.closest("li")!.querySelector("p"), link.textContent!).not.toBeNull();
  });

  it("draws each section with the pictogram its sidebar entry wears (owner request of 2026-12-24)", async () => {
    const declared = [{ id: "scim", title: "SCIM provisioning", icon: "key" as const }];
    vi.mocked(api.adminSections).mockResolvedValue(declared as never);
    wrap();
    const sections = screen.getByTestId("admin-sections");
    await within(sections).findByRole("link", { name: "SCIM provisioning" });
    const entries = adminGroups(declared, { outposts: true, apps: true })
      .flatMap((g) => g.entries)
      .filter((entry) => entry.href !== "/admin");
    const rows = within(sections).getAllByTestId("admin-section");
    expect(rows.map((row) => within(row).getByRole("link").getAttribute("href"))).toEqual(entries.map((e) => e.href));
    const drawn = rows.map((row) => drawing(row.querySelector("svg")?.getAttribute("class")));
    expect(drawn).toEqual(entries.map((entry) => drawingOf(entry.icon)));
    expect(drawn.every(Boolean)).toBe(true);
    // An extension's section wears the pictogram its manifest names, as in the sidebar.
    expect(drawn[entries.findIndex((entry) => entry.href === "/admin/x/scim")]).toContain("lucide-key-round");
  });

  it("heads every box with a pictogram of its own, which is none of its sections'", async () => {
    wrap();
    await screen.findByText("€9.00");
    const boxes = ["admin-figures", "admin-sections"].flatMap((id) => [...screen.getByTestId(id).querySelectorAll("section")]);
    const heads = boxes.map((box) => drawing(box.querySelector("header [data-icon-tile] svg")?.getAttribute("class")));
    expect(heads).toHaveLength(9);
    expect(heads.every(Boolean)).toBe(true);
    expect(new Set(heads).size).toBe(heads.length);
    const groups = adminGroups([], { outposts: true, apps: true });
    expect(heads.slice(3)).toEqual(groups.map((group) => drawingOf(group.icon!)));
    for (const group of groups)
      expect(group.entries.map((entry) => drawingOf(entry.icon)), group.title).not.toContain(drawingOf(group.icon!));
  });

  it("draws what waits, the runs and the empty state with a pictogram each, and reads none of them aloud", async () => {
    const { container, unmount } = wrap();
    await screen.findByText("€9.00");
    const todo = screen.getByTestId("admin-todo");
    for (const line of await within(todo).findAllByRole("link")) expect(line.querySelector("svg"), line.textContent!).not.toBeNull();
    const runs = screen.getByTestId("admin-runs");
    await within(runs).findByText("Waiting");
    for (const term of runs.querySelectorAll("dt")) expect(term.querySelector("svg"), term.textContent!).not.toBeNull();
    // Decorative (ADR 0120 §5): the words beside each say the same, so a link's name stays its words alone.
    const drawn = [...container.querySelectorAll("svg")];
    expect(drawn.length).toBeGreaterThan(30);
    for (const svg of drawn) expect(svg.closest("[aria-hidden='true']"), svg.getAttribute("class")!).not.toBeNull();
    expect(within(todo).getByRole("link", { name: /^Network access requests\s*2$/ })).toBeTruthy();
    unmount();
    vi.mocked(api.orgEgress).mockResolvedValue({ requests: [], can_decide: true } as never);
    vi.mocked(api.budgetAlerts).mockResolvedValue(page([]));
    wrap();
    const none = await screen.findByText("Nothing waits for your decision.");
    expect(drawing(none.querySelector("svg")?.getAttribute("class"))).toContain("lucide-circle-check");
  });

  it("counts what waits for an administrator, and leaves out what does not", async () => {
    wrap();
    const todo = screen.getByTestId("admin-todo");
    expect(await within(todo).findByRole("link", { name: /Network access requests\s*2/ })).toHaveAttribute("href", "/admin/egress");
    expect(within(todo).getByRole("link", { name: /Budgets.*1/ })).toHaveAttribute("href", "/inbox");
    expect(within(todo).queryByText("MCP server requests")).toBeNull();
  });

  it("says so when nothing waits, and never while a read failed", async () => {
    vi.mocked(api.orgEgress).mockResolvedValue({ requests: [], can_decide: true } as never);
    vi.mocked(api.budgetAlerts).mockResolvedValue(page([]));
    const { unmount } = wrap();
    expect(await screen.findByText("Nothing waits for your decision.")).toBeTruthy();
    unmount();
    vi.mocked(api.orgEgress).mockRejectedValue(new ApiError(500, { title: "Broken" }));
    wrap();
    expect(await within(screen.getByTestId("admin-todo")).findByText(/Broken/)).toBeTruthy();
    expect(screen.queryByText("Nothing waits for your decision.")).toBeNull();
  });

  it("reads the month against a budget only when a person set one", async () => {
    const { unmount } = wrap();
    expect(await screen.findByText(/^of €[\d,.]+ budgeted$/)).toBeTruthy();
    unmount();
    vi.mocked(api.orgCosts).mockResolvedValue({ group_by: "day", rows: [], total: { cost_usd: 0, cost_eur: 0, budget_usd: 100, budget_set: false } } as never);
    wrap();
    expect(await screen.findByText("no budget set")).toBeTruthy();
  });

  it("shows the runs in progress and those waiting", async () => {
    wrap();
    const runs = screen.getByTestId("admin-runs");
    expect(await within(runs).findByText("6")).toBeTruthy();
    expect(within(runs).getByText("Waiting").nextElementSibling).toHaveTextContent("3");
  });

  it("leaves out a box the person may not read", async () => {
    vi.mocked(api.platformCapacity).mockRejectedValue(forbidden());
    vi.mocked(api.orgCosts).mockRejectedValue(forbidden());
    wrap();
    await waitFor(() => expect(screen.queryByTestId("admin-runs")).toBeNull());
    await waitFor(() => expect(screen.queryByTestId("admin-spend")).toBeNull());
    expect(screen.getByTestId("admin-todo")).toBeTruthy();
  });

  it("asks for no figure when the person does not administer the organisation", () => {
    session.role = "org_viewer";
    wrap();
    expect(screen.queryByTestId("admin-figures")).toBeNull();
    expect(api.orgCosts).not.toHaveBeenCalled();
    expect(api.platformCapacity).not.toHaveBeenCalled();
  });

  it("leads a link kept to the policy ceiling's former card to its page", async () => {
    window.location.hash = "#policy-ceiling";
    wrap();
    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith("/admin/policy-ceiling"));
  });
});
