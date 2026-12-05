import { act, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RecentResources } from "@/components/shell/recent-resources";
import { KIND_ICONS } from "@/components/shell/recent-icons";
import { NAV } from "@/components/shell/navigation";
import { readRecents, recentsKey, recordRecent, STORED_MAX, type Recent } from "@/lib/recents";
import { useRecordVisit } from "@/lib/use-recents";
import nextConfig from "../next.config.mjs";

const session = { me: { id: "p1" } as { id: string } | null, org: "acme" };
vi.mock("@/lib/session", () => ({ useSession: () => session }));

const scope = { person: "p1", org: "acme" };
const agent = (n: number): Recent => ({ kind: "agent", href: `/agents/a${n}`, name: `Agent ${n}` });

beforeEach(() => {
  window.localStorage.clear();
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
    expect(readRecents(scope)).toEqual([{ kind: "skill", href: "/skills/s1", name: "s1" }]);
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

  it("lists five at most, newest first, each a link with its name, and updates on a new visit", () => {
    for (let n = 1; n <= 7; n += 1) recordRecent(scope, agent(n));
    render(<RecentResources pathname="/agents/a7" compact />);
    const list = screen.getByRole("list", { name: "Recent" });
    const links = within(list).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Agent 7", "Agent 6", "Agent 5", "Agent 4", "Agent 3"]);
    expect(links[0]).toHaveAttribute("href", "/agents/a7");
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[0]!.querySelector("svg")).not.toBeNull();
    act(() => void recordRecent(scope, { kind: "project", href: "/p/x", name: "X" }));
    expect(within(screen.getByRole("list", { name: "Recent" })).getAllByRole("link")[0]).toHaveTextContent("X");
  });

  it("is hidden in the folded rail by its class", () => {
    recordRecent(scope, agent(1));
    render(<RecentResources pathname="/ask" compact />);
    expect(screen.getByTestId("recent-resources").className).toContain("rail:hidden");
  });
});

describe("the home", () => {
  it("redirects / to /ask without caching the choice", async () => {
    const redirects = await nextConfig.redirects!();
    expect(redirects).toContainEqual({ source: "/", destination: "/ask", permanent: false });
  });
});
