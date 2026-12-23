import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { askWho, groupReadiness, localHref, ReadinessPanel, readyItemsChoice } from "@/components/project-settings/readiness-panel";
import type { ProjectReadiness, ReadinessItem } from "@/lib/types";

const session = vi.hoisted(() => ({ current: { org: "acme", me: { memberships: [] as unknown[] } } }));
vi.mock("@/lib/session", () => ({ useSession: () => session.current }));
const { api } = vi.hoisted(() => ({ api: { projectReadiness: vi.fn() } }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

const item = (id: string, section: ReadinessItem["section"], state: ReadinessItem["state"], by: ReadinessItem["fix"]["by"] = "project_owner", href?: string): ReadinessItem => ({
  id,
  section,
  title: `title of ${id}`,
  state,
  detail: `detail of ${id}`,
  fix: { by, href },
});
const readiness = (items: ReadinessItem[]): ProjectReadiness => ({
  ready: !items.some((i) => i.state === "todo"),
  summary: {
    done: items.filter((i) => i.state === "done").length,
    check: items.filter((i) => i.state === "check").length,
    todo: items.filter((i) => i.state === "todo").length,
  },
  items,
});

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <ReadinessPanel slug="dev" />
    </QueryClientProvider>,
  );
  return { ...view, client };
}

const KEY = `tranibor.${readyItemsChoice("acme", "dev")}`;
const fold = () => screen.getByTestId("readiness-ready-items") as HTMLDetailsElement;
/** The ids of the items outside the fold, in the order shown. */
const outside = () =>
  screen
    .getAllByTestId(/^readiness-item-/)
    .filter((li) => !fold().contains(li))
    .map((li) => li.dataset.testid!.replace("readiness-item-", ""));

beforeEach(() => {
  vi.resetAllMocks();
  window.localStorage.clear();
  session.current = { org: "acme", me: { memberships: [{ org: "acme", role: "project_owner", project_slug: "dev" }] } };
});

describe("the readiness panel (S40-06c)", () => {
  it("groups the items by section, in the settings order, and leaves out what is not needed", () => {
    const groups = groupReadiness([
      item("notifications", "notifications", "todo"),
      item("connector-cd", "connections", "check"),
      item("provisioned", "general", "done"),
      item("connector-ci", "connections", "not_needed"),
    ]);
    expect(groups.map((g) => [g.id, g.items.map((i) => i.id)])).toEqual([
      ["general", ["provisioned"]],
      ["connections", ["connector-cd"]],
      ["notifications", ["notifications"]],
    ]);
  });

  it("counts what is ready and what is to do, and links each open item to its anchor", async () => {
    api.projectReadiness.mockResolvedValue(
      readiness([
        item("provisioned", "general", "done"),
        item("connector-cd", "connections", "check", "project_owner", "/p/dev/settings#connections"),
        item("notifications", "notifications", "todo", "project_owner", "/p/dev/settings#notifications"),
        item("people-release-captain", "people", "todo", "project_owner", "/p/dev/members"),
      ]),
    );
    renderPanel();
    expect((await screen.findByTestId("readiness-summary")).textContent).toBe("1 of 4 ready, 1 to check");
    expect(screen.getByText("2 to do")).toBeTruthy();
    expect(screen.getByTestId("fix-notifications").getAttribute("href")).toBe("/p/dev/settings/connections#notifications");
    expect(screen.getByTestId("fix-connector-cd").getAttribute("href")).toBe("/p/dev/settings/connections#connections");
    expect(screen.getByTestId("fix-people-release-captain").getAttribute("href")).toBe("/p/dev/members");
    // A done item has no fix link, and the state is said in words for a screen reader.
    expect(within(screen.getByTestId("readiness-item-provisioned")).queryByText("Fix")).toBeNull();
    expect(screen.getByTestId("readiness-item-notifications").textContent).toContain("(to do)");
  });

  it("says Ready to run when nothing is to do", async () => {
    api.projectReadiness.mockResolvedValue(readiness([item("provisioned", "general", "done"), item("connector-cd", "connections", "check")]));
    renderPanel();
    expect(await screen.findByText("Ready to run")).toBeTruthy();
  });

  it("tells a viewer who cannot fix an item whom to ask, instead of a link", async () => {
    session.current = { org: "acme", me: { memberships: [{ org: "acme", role: "contributor", project_slug: "dev" }] } };
    api.projectReadiness.mockResolvedValue(
      readiness([
        item("a", "general", "todo", "project_owner", "/p/dev/settings#general"),
        item("b", "connections", "todo", "org_admin", "/p/dev/settings#connections"),
        item("c", "connections", "todo", "platform_operator"),
        item("d", "people", "check", "external", "/p/dev/members"),
      ]),
    );
    renderPanel();
    await screen.findByTestId("readiness-item-a");
    expect(screen.getByTestId("readiness-item-a").textContent).toContain("Ask a project owner");
    expect(screen.getByTestId("readiness-item-b").textContent).toContain("Ask your organisation admin");
    expect(screen.getByTestId("readiness-item-c").textContent).toContain("Ask the platform operator");
    expect(screen.getByTestId("readiness-item-d").textContent).toContain("Done outside Tranibor");
    expect(screen.queryByText("Fix")).toBeNull();
  });

  it("askWho: an organisation admin may fix what a project owner would", () => {
    expect(askWho("project_owner", { orgAdmin: true, projectOwner: false })).toBeNull();
    expect(askWho("org_admin", { orgAdmin: false, projectOwner: true })).toBe("Ask your organisation admin");
  });

  it("localHref keeps other pages and sends an anchor to the settings group that holds it (S55-07)", () => {
    expect(localHref("/p/dev/settings#agents", "dev")).toBe("/p/dev/settings/agents#agents-models");
    expect(localHref("/p/dev/settings#notifications", "dev")).toBe("/p/dev/settings/connections#notifications");
    expect(localHref("/p/dev/settings#people", "dev")).toBe("/p/dev/settings/people");
    expect(localHref("/p/dev/settings", "dev")).toBe("/p/dev/settings/general");
    expect(localHref("/p/dev/workflows", "dev")).toBe("/p/dev/workflows");
  });
});

describe("the ready items fold away once nothing is left to do", () => {
  const seasoned = [
    item("provisioned", "general", "done"),
    item("workflow", "general", "done"),
    item("connector-cd", "connections", "check", "project_owner", "/p/dev/settings#connections"),
    item("budgets", "guardrails", "done"),
  ];

  it("a young project shows what is to do first, then the ready items, open", async () => {
    api.projectReadiness.mockResolvedValue(
      readiness([
        item("provisioned", "general", "done"),
        item("workflow", "general", "todo", "project_owner", "/p/dev/workflows"),
        item("connector-scm", "connections", "done"),
        item("connector-cd", "connections", "check"),
      ]),
    );
    renderPanel();
    await screen.findByTestId("readiness-summary");
    expect(outside()).toEqual(["workflow", "connector-cd"]);
    expect(fold().open).toBe(true);
    expect(within(fold()).getAllByTestId(/^readiness-item-/).map((li) => li.dataset.state)).toEqual(["done", "done"]);
    expect(within(fold()).getByText("Hide the ready items (2)")).toBeTruthy();
  });

  it("a seasoned project shows only what needs a look, its ready items folded", async () => {
    api.projectReadiness.mockResolvedValue(readiness(seasoned));
    renderPanel();
    await screen.findByTestId("readiness-summary");
    expect(outside()).toEqual(["connector-cd"]);
    expect(fold().open).toBe(false);
    expect(within(fold()).getByText("Show the ready items (3)")).toBeTruthy();
    expect(screen.getByTestId("fix-connector-cd")).toBeTruthy();
  });

  it("a project with everything ready reads one line and the fold", async () => {
    api.projectReadiness.mockResolvedValue(readiness(seasoned.map((i) => ({ ...i, state: "done" as const }))));
    renderPanel();
    await screen.findByText("Ready to run");
    expect(outside()).toEqual([]);
    expect(fold().open).toBe(false);
  });

  it("opening the fold is remembered for this project, and wins over the default", async () => {
    api.projectReadiness.mockResolvedValue(readiness(seasoned));
    const { unmount } = renderPanel();
    await screen.findByTestId("readiness-summary");
    fold().open = true;
    fireEvent(fold(), new Event("toggle"));
    expect(window.localStorage.getItem(KEY)).toBe("1");
    expect(within(fold()).getByText("Hide the ready items (3)")).toBeTruthy();
    unmount();
    renderPanel();
    await screen.findByTestId("readiness-summary");
    expect(fold().open).toBe(true);
  });

  it("a folded choice on a young project still shows everything to do", async () => {
    window.localStorage.setItem(KEY, "0");
    api.projectReadiness.mockResolvedValue(readiness([item("provisioned", "general", "done"), item("workflow", "general", "todo")]));
    renderPanel();
    await screen.findByTestId("readiness-summary");
    expect(outside()).toEqual(["workflow"]);
    expect(fold().open).toBe(false);
  });

  it("an item that stops being done leaves the fold: a regression is never hidden", async () => {
    api.projectReadiness.mockResolvedValue(readiness(seasoned));
    const { client } = renderPanel();
    await screen.findByTestId("readiness-summary");
    expect(outside()).toEqual(["connector-cd"]);
    api.projectReadiness.mockResolvedValue(
      readiness(seasoned.map((i) => (i.id === "budgets" ? { ...i, state: "todo" as const } : i))),
    );
    await act(() => client.invalidateQueries({ queryKey: ["readiness", "dev"] }));
    // The query tells its observers on a later tick than the refetch's end: wait for the new answer's render.
    await waitFor(() => expect(outside()).toEqual(["connector-cd", "budgets"]));
    // Something is to do again: with no choice made, the ready items open with it.
    expect(fold().open).toBe(true);
  });

  it("the choice is kept per project", () => {
    expect(readyItemsChoice("acme", "dev")).not.toBe(readyItemsChoice("acme", "prod"));
    expect(readyItemsChoice("acme", "dev")).not.toBe(readyItemsChoice("globex", "dev"));
  });
});
