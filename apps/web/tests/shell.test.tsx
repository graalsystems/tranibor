import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TopNav } from "@/app/top-nav";
import { GROUPS } from "@/components/shell/navigation";
import { Sidebar } from "@/components/shell/sidebar";
import { api } from "@/lib/api";
import { SIDEBAR_KEY } from "@/lib/preferences";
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
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "billing-api" }, { slug: "gone", status: "archived" }], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({
        items: [{ id: "w2", pending_request: { id: "hr", kind: "approval", payload: {}, requested_at: "2026-10-08T10:00:00Z" } }],
        meta: { has_more: false },
      }),
      orgActions: vi.fn().mockResolvedValue({ items: [{ id: "a1" }, { id: "a2" }], meta: { has_more: false, next_cursor: null } }),
      // The ticket is addressed to the person (#2399): the inbox counts only what waits for them.
      myPending: vi.fn().mockResolvedValue({
        items: [
          // Two requests of one work item count once; a request in an archived project or another organisation
          // is not this menu's.
          ...["hr", "abandon"].map((id) => ({ kind: "human_step", id, where: { org: "acme", project_slug: "billing-api", work_item_id: "w2" } })),
          { kind: "human_step", id: "old", where: { org: "acme", project_slug: "gone", work_item_id: "w3" } },
          { kind: "human_step", id: "far", where: { org: "other", project_slug: "billing-api", work_item_id: "w4" } },
        ],
      }),
      edition: vi.fn().mockResolvedValue({ edition: "community" }),
    },
  };
});

/** The entries the organisation's sidebar lists (thirteen since S91-33). */
const ENTRIES = GROUPS.flatMap((group) => group.entrees).length;

function mount(pathname: string) {
  route.current = pathname;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Sidebar />
    </QueryClientProvider>,
  );
  return screen.getByRole("complementary", { name: "Sidebar" });
}

describe("the sidebar (S24-03, ADR 0043)", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("arranges the navigation in three named groups", () => {
    const barre = mount("/");
    const navigation = within(barre).getByRole("navigation", { name: "Main navigation" });
    const names = (list: string) =>
      within(within(navigation).getByRole("list", { name: list }))
        .getAllByRole("link")
        .map((lien) => lien.textContent);
    expect(names("Work")).toEqual(["Home", "My space", "Ask", "Artifacts", "Projects", "Assistants", "Inbox", "Activity"]);
    expect(names("Library")).toEqual(["Agents", "Skills", "Knowledge", "Connectors", "Models"]);
    expect(names("Organisation")).toEqual(["Admin"]);
  });

  it.each([
    ["/p/billing-api/board", "Board"],
    ["/p/billing-api/items/w1", "Board"],
    ["/p/billing-api/workflows/default-simple/map", "Workflows"],
    ["/p/billing-api", "Overview"],
    ["/skills/onboarding-procedure", "Skills"],
    ["/connectors/installed", "Connectors"],
    ["/connectors/types", "Connectors"],
    ["/admin", "Overview"],
    ["/admin/data-classes", "Data classes"],
  ])("on %s, a single entry is active: %s", (pathname, expected) => {
    const barre = mount(pathname);
    const actives = within(barre).getAllByRole("link").filter((lien) => lien.getAttribute("aria-current") === "page");
    expect(actives.map((lien) => lien.textContent)).toEqual([expected]);
  });

  it("the inbox counts what waits for a person: one ticket and two actions (S23-02)", async () => {
    const barre = mount("/");
    const inbox = within(barre).getByRole("link", { name: /^Inbox/ });
    expect(inbox).toHaveAttribute("href", "/inbox");
    expect(await within(inbox).findByText(", 3 waiting")).toBeInTheDocument();
    // The count is on every page: it reads no work item.
    expect(api.workItems).not.toHaveBeenCalled();
  });

  it("folds into a rail: the choice is kept, set on <html>, and each icon has its tooltip", () => {
    const barre = mount("/");
    const skills = within(barre).getByRole("link", { name: "Skills" });
    expect(skills).not.toHaveAttribute("title");

    fireEvent.click(within(barre).getByRole("button", { name: /Collapse sidebar/ }));
    expect(window.localStorage.getItem(SIDEBAR_KEY)).toBe("rail");
    expect(document.documentElement.dataset.sidebar).toBe("rail");
    expect(skills).toHaveAttribute("title", "Skills");

    fireEvent.click(within(barre).getByRole("button", { name: /Expand sidebar/ }));
    expect(window.localStorage.getItem(SIDEBAR_KEY)).toBe("full");
    expect(document.documentElement.dataset.sidebar).toBeUndefined();
    expect(skills).not.toHaveAttribute("title");
  });

  it("About comes before the collapse button and stays a named button once folded (S42-12)", () => {
    const barre = mount("/");
    const [premier, second] = within(barre).getAllByRole("button");
    expect(premier).toHaveAccessibleName("About");
    expect(second).toHaveAccessibleName(/Collapse sidebar/);
    fireEvent.click(within(barre).getByRole("button", { name: /Collapse sidebar/ }));
    expect(within(barre).getByRole("button", { name: "About" })).toHaveAttribute("title", "About");
  });

  it("a fold made in another tab applies here too", () => {
    const barre = mount("/");
    act(() => {
      window.localStorage.setItem(SIDEBAR_KEY, "rail");
      window.dispatchEvent(new StorageEvent("storage", { key: SIDEBAR_KEY }));
    });
    expect(document.documentElement.dataset.sidebar).toBe("rail");
    expect(within(barre).getByRole("link", { name: "Skills" })).toHaveAttribute("title", "Skills");
  });

  it("a refused storage does not prevent folding the bar", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    const barre = mount("/");
    fireEvent.click(within(barre).getByRole("button", { name: /Collapse sidebar/ }));
    expect(document.documentElement.dataset.sidebar).toBe("rail");
    vi.restoreAllMocks();
  });

  it("the bar and the menu panel, open together: no duplicate identifier", () => {
    // Below 1280 px, the bar is only hidden: its captions stay in the page when the menu
    // opens, and each `aria-labelledby` must point to its own.
    route.current = "/";
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ThemeProvider>
          <Sidebar />
          <TopNav />
        </ThemeProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^Menu/ }));
    const ids = [...document.querySelectorAll("[id]")].map((element) => element.id);
    expect(ids.filter((id, rang) => ids.indexOf(id) !== rang)).toEqual([]);
    expect(screen.getAllByRole("list", { name: "Work" })).toHaveLength(2);
  });
});

describe("the sidebar as tiles with one accent (S91-09, ADR 0259)", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    document.documentElement.removeAttribute("data-sidebar");
  });

  it("is a rounded panel, and every row carries a 26 px tile", () => {
    const barre = mount("/");
    const panel = barre.querySelector("[data-sidebar-panel]");
    expect(panel).not.toBeNull();
    expect(panel!.className).toContain("rounded-panel");
    const rows = barre.querySelectorAll("[data-nav-row]");
    // One row per entry of the navigation: an entry added on main must not break the shape test.
    expect(rows).toHaveLength(ENTRIES - 1); // less Code: hidden until the organisation opens code sessions (S104-23)
    for (const row of rows) {
      const tile = row.querySelector("[data-nav-tile]");
      expect(tile?.className).toContain("size-[26px]");
      expect(tile?.querySelector("svg")).not.toBeNull();
    }
  });

  it("only the current row's tile is filled with the accent, and no row carries a group hue", () => {
    const barre = mount("/inbox");
    const filled = [...barre.querySelectorAll("[data-nav-tile]")].filter((t) => t.className.includes("bg-primary"));
    expect(filled).toHaveLength(1);
    const current = within(barre).getByRole("link", { name: /^Inbox/ });
    expect(current.querySelector("[data-nav-tile]")).toBe(filled[0]);
    expect(filled[0]!.className).toContain("text-primary-foreground");
    expect(current.className).toContain("font-semibold");
    // ADR 0120's hues left the navigation: no icon is tinted by its group.
    expect(barre.innerHTML).not.toMatch(/cat-\d|text-cat|HUE/);
  });

  it("an entry at rest is in the body ink, and its label stays on one line (owner review of 2026-12-22)", () => {
    const barre = mount("/inbox");
    const rest = within(barre).getByRole("link", { name: "Skills" });
    expect(rest.className).toContain("text-ink");
    // Muted labels read as disabled: only the captions stay muted.
    expect(rest.className).not.toContain("text-ink-muted");
    for (const row of barre.querySelectorAll("[data-nav-row]")) {
      const label = [...row.children].find((child) => !child.hasAttribute("data-nav-tile"))!;
      expect(label.className).toContain("truncate");
    }
  });

  it("the count is an accent pill", async () => {
    const barre = mount("/");
    const inbox = within(barre).getByRole("link", { name: /^Inbox/ });
    await within(inbox).findByText(", 3 waiting");
    const pill = inbox.querySelector(".bg-primary.text-primary-foreground");
    expect(pill?.textContent).toContain("3");
  });

  it("folded, the rail keeps the tiles and the active one stays filled", () => {
    const barre = mount("/skills");
    fireEvent.click(within(barre).getByRole("button", { name: /Collapse sidebar/ }));
    expect(document.documentElement.dataset.sidebar).toBe("rail");
    expect(barre.querySelectorAll("[data-nav-tile]")).toHaveLength(ENTRIES - 1);
    const skills = within(barre).getByRole("link", { name: "Skills" });
    expect(skills).toHaveAttribute("title", "Skills");
    expect(skills.querySelector("[data-nav-tile]")!.className).toContain("bg-primary");
  });
});
