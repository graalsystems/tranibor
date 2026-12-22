import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render as rtlRender, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RecentResources } from "@/components/shell/recent-resources";
import { KIND_ICONS } from "@/components/shell/recent-icons";
import { NAV_CAPTION } from "@/components/shell/nav-caption";
import { NAV, NavigationList } from "@/components/shell/navigation";
import { readRecents, recentsKey, recordRecent, STORED_MAX, type Recent } from "@/lib/recents";
import { useRecordVisit } from "@/lib/use-recents";
import nextConfig from "../next.config.mjs";

const session = { me: { id: "p1" } as { id: string } | null, org: "acme" };
vi.mock("@/lib/session", () => ({ useSession: () => session }));
const projects = vi.hoisted(() => ({ items: [] as { slug: string; status: string }[] }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, allProjects: vi.fn(async () => projects.items) } };
});

/** Each render its own cache: a list read by one test never answers the next. */
function render(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (node: ReactElement) => <QueryClientProvider client={client}>{node}</QueryClientProvider>;
  const out = rtlRender(wrap(ui));
  return { ...out, rerender: (next: ReactElement) => out.rerender(wrap(next)) };
}

const scope = { person: "p1", org: "acme" };
const agent = (n: number): Recent => ({ kind: "agent", href: `/agents/a${n}`, name: `Agent ${n}` });

beforeEach(() => {
  window.localStorage.clear();
  projects.items = [];
  session.me = { id: "p1" };
  session.org = "acme";
});
afterEach(() => vi.restoreAllMocks());

describe("the recents store", () => {
  it("puts the latest first and keeps one entry per address", () => {
    recordRecent(scope, agent(1));
    recordRecent(scope, agent(2));
    recordRecent(scope, { ...agent(1), name: "Renamed" });
    expect(readRecents(scope).map((r) => r.name)).toEqual(["Renamed", "Agent 2"]);
  });

  it("keeps at most 20", () => {
    for (let n = 0; n < STORED_MAX + 5; n += 1) recordRecent(scope, agent(n));
    const all = readRecents(scope);
    expect(all).toHaveLength(STORED_MAX);
    expect(all[0]!.href).toBe(`/agents/a${STORED_MAX + 4}`);
  });

  it("is per person and per organisation", () => {
    recordRecent(scope, agent(1));
    expect(readRecents({ person: "p2", org: "acme" })).toEqual([]);
    expect(readRecents({ person: "p1", org: "other" })).toEqual([]);
    expect(recentsKey(scope)).not.toBe(recentsKey({ person: "p1", org: "other" }));
  });

  it("tolerates a storage that refuses reads and writes", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota");
    });
    expect(readRecents(scope)).toEqual([]);
    expect(() => recordRecent(scope, agent(1))).not.toThrow();
  });

  it("stamps each visit with its time, and a revisit after a while moves the time on (OR-1205-02)", () => {
    recordRecent(scope, { ...agent(1), at: "2026-12-05T10:00:00.000Z" });
    expect(readRecents(scope)[0]!.at).toBe("2026-12-05T10:00:00.000Z");
    recordRecent(scope, { ...agent(1), at: "2026-12-05T10:00:30.000Z" });
    expect(readRecents(scope)[0]!.at).toBe("2026-12-05T10:00:00.000Z");
    recordRecent(scope, { ...agent(1), at: "2026-12-05T11:00:00.000Z" });
    expect(readRecents(scope)).toHaveLength(1);
    expect(readRecents(scope)[0]!.at).toBe("2026-12-05T11:00:00.000Z");
  });

  it("reads an entry written before the time was kept, without a time", () => {
    window.localStorage.setItem(recentsKey(scope), JSON.stringify([agent(1)]));
    expect(readRecents(scope)[0]).toEqual(agent(1));
    recordRecent(scope, agent(1));
    expect(typeof readRecents(scope)[0]!.at).toBe("string");
  });

  it("ignores garbage and unsafe addresses", () => {
    window.localStorage.setItem(recentsKey(scope), "{not json");
    expect(readRecents(scope)).toEqual([]);
    window.localStorage.setItem(recentsKey(scope), JSON.stringify([{ kind: "agent", href: "//evil.test", name: "x" }, { kind: "x", href: "/a", name: "y" }, agent(1)]));
    expect(readRecents(scope)).toEqual([agent(1)]);
  });

  it("uses the navigation's own icon for each kind", () => {
    const entry = { project: "/projects", agent: "/agents", skill: "/skills", knowledge: "/knowledge", assistant: "/assistants" } as const;
    for (const [kind, href] of Object.entries(entry)) {
      expect(KIND_ICONS[kind as keyof typeof entry]).toBe(NAV.find((n) => n.href === href)!.icone);
    }
  });
});

function Visit({ name }: { name: string | undefined }) {
  useRecordVisit("skill", "/skills/s1", name);
  return null;
}

describe("recording a visit", () => {
  it("waits for the name, then records it for the signed-in person", () => {
    const { rerender } = render(<Visit name={undefined} />);
    expect(readRecents(scope)).toEqual([]);
    rerender(<Visit name="s1" />);
    expect(readRecents(scope).map(({ kind, href, name }) => ({ kind, href, name }))).toEqual([{ kind: "skill", href: "/skills/s1", name: "s1" }]);
  });

  it("records nothing without a person", () => {
    session.me = null;
    render(<Visit name="s1" />);
    expect(window.localStorage.length).toBe(0);
  });
});

describe("the sidebar list", () => {
  it("draws nothing when empty", () => {
    render(<RecentResources pathname="/ask" compact />);
    expect(screen.queryByTestId("recent-resources")).toBeNull();
  });

  it("lists three at most, newest first, each a link with its name, and updates on a new visit", () => {
    for (let n = 1; n <= 7; n += 1) recordRecent(scope, agent(n));
    render(<RecentResources pathname="/agents/a7" compact />);
    const list = screen.getByRole("list", { name: "Recent" });
    const links = within(list).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Agent 7", "Agent 6", "Agent 5"]);
    expect(links[0]).toHaveAttribute("href", "/agents/a7");
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[0]!.querySelector("svg")).not.toBeNull();
    projects.items = [{ slug: "x", status: "active" }];
    act(() => void recordRecent(scope, { kind: "project", href: "/p/x", name: "X" }));
    return vi.waitFor(() =>
      expect(within(screen.getByRole("list", { name: "Recent" })).getAllByRole("link")[0]).toHaveTextContent("X"),
    );
  });

  it("leaves out a project archived since it was opened, and still shows three", async () => {
    for (let n = 1; n <= 5; n += 1) recordRecent(scope, agent(n));
    recordRecent(scope, { kind: "project", href: "/p/old", name: "Old" });
    recordRecent(scope, { kind: "project", href: "/p/live", name: "Live" });
    projects.items = [
      { slug: "old", status: "archived" },
      { slug: "live", status: "active" },
    ];
    render(<RecentResources pathname="/ask" compact />);
    await vi.waitFor(() =>
      expect(within(screen.getByRole("list", { name: "Recent" })).queryByText("Old")).toBeNull(),
    );
    const links = within(screen.getByRole("list", { name: "Recent" })).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Live", "Agent 5", "Agent 4"]);
  });

  it("leaves out a visited project the list no longer holds (deleted)", async () => {
    recordRecent(scope, agent(1));
    recordRecent(scope, { kind: "project", href: "/p/gone", name: "Gone" });
    projects.items = [{ slug: "live", status: "active" }];
    render(<RecentResources pathname="/ask" compact />);
    await vi.waitFor(() =>
      expect(within(screen.getByRole("list", { name: "Recent" })).queryByText("Gone")).toBeNull(),
    );
    expect(within(screen.getByRole("list", { name: "Recent" })).getByText("Agent 1")).toBeInTheDocument();
  });

  it("is a section of its own after the Work group, captioned like the groups, not rows inside it", () => {
    recordRecent(scope, agent(1));
    render(<NavigationList pathname="/" aDecider={0} variante="barre" />);
    const work = screen.getByRole("list", { name: "Work" });
    // The work's entries stay together: no recent wedged under Ask (owner review of 2026-12-22).
    expect(within(work).queryByText("Agent 1")).toBeNull();
    const section = screen.getByTestId("recent-resources");
    expect(work.parentElement!.nextElementSibling).toBe(section);
    const caption = section.querySelector("p")!;
    expect(caption.className).toBe(NAV_CAPTION);
    expect(screen.getByText("Work").className).toContain(NAV_CAPTION);
  });

  it("puts the icon on the tiles' axis and cuts a long name on one line", () => {
    recordRecent(scope, { ...agent(1), name: "A very long agent name that does not fit in the sidebar" });
    render(<RecentResources pathname="/ask" compact />);
    const link = within(screen.getByRole("list", { name: "Recent" })).getByRole("link");
    expect(link.querySelector("svg")!.parentElement!.className).toContain("w-[26px]");
    expect(link.querySelector("[data-verbatim]")!.className).toContain("truncate");
    expect(link).toHaveAttribute("title", "A very long agent name that does not fit in the sidebar");
  });

  it("is hidden in the folded rail by its class", () => {
    recordRecent(scope, agent(1));
    render(<RecentResources pathname="/ask" compact />);
    expect(screen.getByTestId("recent-resources").className).toContain("rail:hidden");
  });
});

describe("the home", () => {
  it("is a page again: / no longer redirects to /ask (OR-1205-02)", async () => {
    const redirects = await nextConfig.redirects!();
    expect(redirects.some((r) => r.source === "/")).toBe(false);
  });
});
