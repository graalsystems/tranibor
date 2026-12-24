import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TopNav } from "@/app/top-nav";
import { adminGroups, FOLDED_INTO, IN_ACCOUNT_MENU, IN_ADMINISTRATION, isActiveEntry, GROUPS, NAV, projectGroups } from "@/components/shell/navigation";
import { ThemeProvider } from "@/lib/theme";

const route = { current: "/" };
vi.mock("next/navigation", () => ({ usePathname: () => route.current }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ me: null, orgs: [], org: "acme", selectOrg: vi.fn(), deconnecter: vi.fn() }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...reel,
    api: {
      ...reel.api,
      edition: vi.fn().mockResolvedValue({ edition: "community" }),
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "billing-api" }], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({
        items: [{ id: "w2", pending_request: { id: "hr", kind: "approval", payload: {}, requested_at: "2026-10-08T10:00:00Z" } }],
        meta: { has_more: false },
      }),
      orgActions: vi.fn().mockResolvedValue({ items: [{ id: "a1" }, { id: "a2" }], meta: { has_more: false, next_cursor: null } }),
      // The ticket is addressed to the person (#2399): the inbox counts only what waits for them.
      myPending: vi.fn().mockResolvedValue({ items: [{ kind: "human_step", id: "hr", where: { org: "acme", project_slug: "billing-api", work_item_id: "w2" } }] }),
    },
  };
});

function mount(pathname: string) {
  route.current = pathname;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <TopNav />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return screen.getByRole("navigation", { name: "Main navigation" });
}

describe("la navigation (S21-03, S24-03)", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("each entry is placed in a group, once; skills have their own", () => {
    expect(NAV.map((entry) => entry.label)).toContain("Skills");
    // Every page of NAV is an entry, a tab of an entry's space, a section of the administration (S91-33), or an
    // entry of the menu under the person's name (S91-39).
    const rangees = [...GROUPS.flatMap((group) => group.entrees), ...Object.keys(FOLDED_INTO), ...IN_ADMINISTRATION, ...IN_ACCOUNT_MENU];
    expect([...rangees].sort()).toEqual(NAV.map((entry) => entry.href).sort());
    expect(new Set(rangees).size).toBe(rangees.length);
  });

  it("the group of what agents use reads Library, like the addresses of its pages (S55-17)", () => {
    expect(GROUPS.map((group) => group.titre)).toEqual(["Work", "Library", "Organisation"]);
  });

  it("connecting one's assistant is in no group of the sidebar and not in the administration (S91-39)", () => {
    expect(GROUPS.flatMap((group) => group.entrees)).not.toContain("/integrations");
    expect(IN_ADMINISTRATION).not.toContain("/integrations");
    expect(adminGroups().flatMap((group) => group.entries.map((entry) => entry.href))).not.toContain("/integrations");
    expect(NAV.find((entry) => entry.href === "/integrations")!.label).toBe("Connect my assistant");
    // A project keeps its own entry, on the project's door.
    expect(projectGroups("x").flatMap((group) => group.entries.map((entry) => entry.href))).toContain("/p/x/integrations");
  });

  it("a page folded into a space keeps that space's entry current (S91-33)", () => {
    expect(isActiveEntry("/knowledge", "/memories")).toBe(true);
    expect(isActiveEntry("/knowledge", "/memories/security-lessons")).toBe(true);
    expect(isActiveEntry("/connectors", "/library/plugins")).toBe(true);
    expect(isActiveEntry("/connectors", "/library/plugins/northwind")).toBe(true);
    expect(isActiveEntry("/knowledge", "/memoriesx")).toBe(false);
    expect(isActiveEntry("/agents", "/memories")).toBe(false);
  });

  it("projects stay active inside a project, and a single entry is active at a time", () => {
    expect(isActiveEntry("/projects", "/p/billing-api/board")).toBe(true);
    expect(isActiveEntry("/projects", "/projects")).toBe(true);
    expect(isActiveEntry("/projects", "/ask")).toBe(false);
    expect(isActiveEntry("/ask", "/ask/c1")).toBe(true);
    expect(isActiveEntry("/ask", "/")).toBe(false);
    for (const pathname of ["/ask", "/projects", "/agents", "/skills", "/inbox", "/integrations", "/connectors/installed", "/p/x"]) {
      expect(NAV.filter((entry) => isActiveEntry(entry.href, pathname))).toHaveLength(1);
    }
  });

  it("below 1280 px, folds behind \"menu\": the panel opens, closes on Escape and gives back the focus (S23-01)", () => {
    const navigation = mount("/projects");
    const menu = screen.getByRole("button", { name: /^Menu/ });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(navigation.querySelector("#menu-principal")).toBeNull();

    fireEvent.click(menu);
    expect(menu).toHaveAttribute("aria-expanded", "true");
    const panel = navigation.querySelector<HTMLElement>("#menu-principal");
    expect(panel).not.toBeNull();
    // Code is an entry only where the organisation opened code sessions (S104-23): NAV, less Code, plus « sign in ».
    // The six entries are there, in their groups, and the current page's one is marked.
    // + "sign in", less Code while the organisation has not opened code sessions (S104-23); the folded pages are not entries (S91-33)
    expect(panel?.querySelectorAll("a")).toHaveLength(GROUPS.flatMap((group) => group.entrees).length);
    expect(panel?.querySelector('a[aria-current="page"]')?.textContent).toBe("Projects");
    expect(within(panel!).getByRole("list", { name: "Library" })).toBeInTheDocument();
    // The theme choice is there too: below 1280 px, the header no longer shows it elsewhere.
    expect(within(panel!).getByRole("group", { name: "Theme" })).toBeInTheDocument();

    fireEvent.keyDown(menu, { key: "Escape" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(navigation.querySelector("#menu-principal")).toBeNull();
    expect(menu).toHaveFocus();
  });

  it("the menu button counts what waits for a person: one ticket and two actions (S23-02)", async () => {
    mount("/");
    expect(await within(screen.getByRole("button", { name: /^Menu/ })).findByText(", 3 waiting")).toBeInTheDocument();
  });

  it("the header's two theme choices are two distinct groups", () => {
    mount("/");
    fireEvent.click(screen.getByRole("button", { name: /^Menu/ }));
    // The header (from 1280 px) and the panel: the same name would make only one group.
    const groups = screen.getAllByRole("group", { name: "Theme" });
    expect(groups).toHaveLength(2);
    const names = groups.map((group) => within(group).getAllByRole("radio")[0]!.getAttribute("name"));
    expect(new Set(names).size).toBe(2);
    fireEvent.click(within(groups[1]!).getByRole("radio", { name: "Light" }));
    for (const group of groups) expect(within(group).getByRole("radio", { name: "Light" })).toBeChecked();
  });
});
