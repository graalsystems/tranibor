// SPDX-License-Identifier: Apache-2.0
/**
 * The Artifacts page (S95-04, ADR 0295 §6): the artifacts the person kept, each with its layout, its latest version
 * and when it was last written, opened on the artifact's own page (S91-38); stopping to keep and erasing. Beside them
 * (S95-07, ADR 0295 §9), in a second tab, what others shared with the person.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ArtifactsPage from "@/app/artifacts/page";
import { GROUPS, NAV, orgSection } from "@/components/shell/navigation";
import { ApiError } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/artifacts", useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  myArtifacts: vi.fn(),
  sharedArtifacts: vi.fn(),
  artifact: vi.fn(),
  artifactExport: vi.fn(),
  unkeepArtifact: vi.fn(),
  deleteArtifact: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const kept = (id: string, title: string, more: Record<string, unknown> = {}) => ({
  id,
  name: title.toLowerCase(),
  title,
  layout: "document",
  org: "northwind",
  origin: `c-${id}`,
  origin_exists: true,
  kept: true,
  kept_at: "2026-12-12T08:00:00Z",
  version: 2,
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: false,
  created_at: "2026-12-10T08:00:00Z",
  updated_at: "2026-12-11T09:30:00Z",
  ...more,
});
const PLAN = kept("a1", "Plan");
/** Slides whose discussion was erased since, and whose latest version is restricted. */
const DECK = kept("a2", "Deck", { layout: "slides", version: 1, origin_exists: false, restricted: true, updated_at: "2026-12-09T10:00:00Z" });
const page = (...items: unknown[]) => ({ items, meta: { has_more: false, next_cursor: null } });

function view() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ArtifactsPage />
    </QueryClientProvider>,
  );
}
const table = () => screen.findByRole("table", { name: "Artifacts you kept" });
const row = async (id: string) => within(await table()).getByTestId(`artifact-${id}`);
const tick = async (id: string) => fireEvent.click(within(await row(id)).getByRole("checkbox", { name: "Select this row" }));

/** An artifact a colleague shared, as `GET /me/artifacts/shared` lists it: the reader's view, never a head. */
const shared = (id: string, title: string, more: Record<string, unknown> = {}) => ({
  id,
  access: "reader",
  title,
  layout: "document",
  owner: { id: "u2", display_name: "Lea Martin" },
  published_version: 3,
  published_at: "2026-12-12T15:00:00Z",
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: false,
  ...more,
});
const GUIDE = shared("s1", "Onboarding guide", { made_at: "2026-12-01T09:00:00Z" });
const FIGURES = shared("s2", "Figures", { layout: "sheet", restricted: true, owner: { id: "u3", display_name: "Marc Petit" }, published_at: "2026-12-11T09:00:00Z" });
const tab = (name: string) => screen.getByRole("tab", { name });

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/artifacts");
  mocks.myArtifacts.mockResolvedValue(page(PLAN, DECK));
  mocks.sharedArtifacts.mockResolvedValue(page(GUIDE, FIGURES));
});

describe("the Artifacts page", () => {
  it("has its entry in the navigation, with the work, beside Ask", () => {
    const entry = NAV.find((each) => each.href === "/artifacts")!;
    expect(entry.label).toBe("Artifacts");
    const work = GROUPS.find((group) => group.titre === "Work")!.entrees;
    // Code (S104-23) sits right after Ask, Artifacts right after Code.
    expect(work.indexOf("/code")).toBe(work.indexOf("/ask") + 1);
    expect(work.indexOf("/artifacts")).toBe(work.indexOf("/code") + 1);
    expect(orgSection("/artifacts")?.entry.label).toBe("Artifacts");
  });

  it("lists what the person kept, with its layout, its latest version, its date and its discussion while it exists", async () => {
    view();
    expect(await screen.findByRole("heading", { level: 1, name: "Artifacts" })).toBeInTheDocument();
    // Only what was kept is asked of the server, a page at a time.
    expect(mocks.myArtifacts).toHaveBeenCalledWith({ kept: true, cursor: undefined, limit: 50 });
    const plan = await row("a1");
    expect(within(plan).getByRole("link", { name: "Plan" })).toHaveAttribute("href", "/artifacts/a1");
    expect(plan).toHaveTextContent("Document");
    expect(plan).toHaveTextContent("Version 2");
    expect(plan).toHaveTextContent(shortDate(PLAN.updated_at as string));
    expect(within(plan).getByRole("link", { name: "Open the discussion" })).toHaveAttribute("href", "/ask/c-a1");
    expect(within(plan).queryByText("Restricted")).not.toBeInTheDocument();

    const deck = await row("a2");
    expect(deck).toHaveTextContent("Slides");
    expect(deck).toHaveTextContent("Version 1");
    expect(within(deck).getByText("Restricted")).toBeInTheDocument();
    // Its discussion was erased: nothing opens it, and the only link is the artifact's own.
    expect(within(deck).getAllByRole("link").map((each) => each.getAttribute("href"))).toEqual(["/artifacts/a2"]);
    expect(deck).toHaveTextContent("Erased");
  });

  it("lists a copy of a ticket's output with the way back to its ticket, and to none its owner no longer reads (S95-11)", async () => {
    const source = { output: "spec", readable: true, work_item_id: "w1", key: "PAY-42", title: "Refunds", project: "billing-api", latest_version: 2, version: 1, published_version: 1, suspended: false };
    const copy = { origin: "work-item:w1", origin_exists: false };
    mocks.myArtifacts.mockResolvedValue(
      page(kept("a3", "Spec", { ...copy, source }), kept("a4", "Report", { ...copy, source: { ...source, readable: false, work_item_id: null, key: null, title: null, project: null } })),
    );
    view();
    expect(within(await row("a3")).getByRole("link", { name: "Open ticket PAY-42" })).toHaveAttribute("href", "/p/billing-api/items/w1");
    expect(await row("a4")).toHaveTextContent("A ticket you no longer read");
    expect(within(await row("a4")).getAllByRole("link").map((each) => each.getAttribute("href"))).toEqual(["/artifacts/a4"]);
    // Nothing says that a discussion was erased: none wrote it.
    expect(await row("a3")).not.toHaveTextContent("Its discussion");
    mocks.unkeepArtifact.mockRejectedValue(new ApiError(409, { title: "State conflict", detail: "a copy", code: "from_a_work_item" }));
    await tick("a3");
    fireEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    expect(await screen.findByTestId("artifacts-outcome")).toHaveTextContent("it is a copy of a ticket's output, which no discussion wrote: erase it instead");
  });

  it("says how an artifact gets here when nothing is kept", async () => {
    mocks.myArtifacts.mockResolvedValue(page());
    view();
    expect(await screen.findByText("Nothing kept yet")).toBeInTheDocument();
    expect(screen.getByText(/Open one from an answer and choose Keep: it stays here after the discussion is erased\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Ask" })).toHaveAttribute("href", "/ask");
  });

  it("opens the artifact's own page from anywhere on its row, and no preview over the list (S91-38)", async () => {
    view();
    fireEvent.click(within(await row("a1")).getByText("Version 2"));
    expect(router.push).toHaveBeenCalledWith("/artifacts/a1");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // Ticking a row is not opening it.
    await tick("a2");
    expect(router.push).toHaveBeenCalledTimes(1);
    // The list reads no artifact: its page does.
    expect(mocks.artifact).not.toHaveBeenCalled();
    expect(mocks.artifactExport).not.toHaveBeenCalled();
  });

  it("says which of the ticked ones stays kept because others read it", async () => {
    mocks.unkeepArtifact.mockImplementation(async (id: string) => {
      if (id === "a2") throw new ApiError(409, { title: "State conflict", detail: "this artifact is shared", code: "shared" });
      return { ...PLAN, kept: false, kept_at: null };
    });
    view();
    await tick("a1");
    await tick("a2");
    mocks.myArtifacts.mockResolvedValue(page(DECK));
    fireEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    const outcome = await screen.findByTestId("artifacts-outcome");
    expect(outcome).toHaveTextContent("Deck: others read it, so it stays kept: stop sharing it first");
    expect(outcome).not.toHaveTextContent("its discussion no longer exists");
  });

  it("stops keeping the ticked ones, and says which the server refused because its discussion is gone", async () => {
    mocks.unkeepArtifact.mockImplementation(async (id: string) => {
      if (id === "a2") throw new ApiError(409, { title: "State conflict", detail: "the discussion that wrote this artifact no longer exists", code: "discussion_gone" });
      return { ...PLAN, kept: false, kept_at: null };
    });
    view();
    await tick("a1");
    await tick("a2");
    // The server lists what is still kept: the refused one.
    mocks.myArtifacts.mockResolvedValue(page(DECK));
    fireEvent.click(screen.getByRole("button", { name: "Stop keeping" }));
    const outcome = await screen.findByTestId("artifacts-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("Deck: its discussion no longer exists, so it cannot stop being kept: erase it instead");
    expect(mocks.unkeepArtifact.mock.calls.map(([id]) => id)).toEqual(["a1", "a2"]);
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Artifacts you kept" })).queryByTestId("artifact-a1")).not.toBeInTheDocument());
    expect(await row("a2")).toBeInTheDocument();
    expect(mocks.deleteArtifact).not.toHaveBeenCalled();
  });

  it("erases one after a confirmation that names it", async () => {
    mocks.deleteArtifact.mockResolvedValue(undefined);
    view();
    await tick("a2");
    fireEvent.click(screen.getByRole("button", { name: "Erase" }));
    expect(await screen.findByText("Erase Deck? Every version of it is erased, and this cannot be undone.")).toBeInTheDocument();
    expect(mocks.deleteArtifact).not.toHaveBeenCalled();
    mocks.myArtifacts.mockResolvedValue(page(PLAN));
    fireEvent.click(screen.getByRole("button", { name: "Erase Deck" }));
    await waitFor(() => expect(mocks.deleteArtifact).toHaveBeenCalledWith("a2"));
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Artifacts you kept" })).queryByTestId("artifact-a2")).not.toBeInTheDocument());
    expect(mocks.unkeepArtifact).not.toHaveBeenCalled();
  });
});

describe("the two lists of the Artifacts page", () => {
  it("opens on the person's own, and asks for what is shared with them only when they choose that tab", async () => {
    view();
    expect(screen.getByRole("tablist", { name: "Whose artifacts" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab").map((each) => each.textContent)).toEqual(["Mine", "Shared with me", "Automations"]);
    expect(tab("Mine")).toHaveAttribute("aria-selected", "true");
    expect(await table()).toBeInTheDocument();
    expect(mocks.sharedArtifacts).not.toHaveBeenCalled();

    fireEvent.click(tab("Shared with me"));
    expect(tab("Shared with me")).toHaveAttribute("aria-selected", "true");
    expect(tab("Mine")).toHaveAttribute("aria-selected", "false");
    const list = await screen.findByRole("table", { name: "Artifacts shared with you" });
    expect(mocks.sharedArtifacts).toHaveBeenCalledWith({ cursor: undefined, limit: 50 });
    expect(screen.queryByRole("table", { name: "Artifacts you kept" })).not.toBeInTheDocument();
    // The address follows the tab, so that it can be given to someone.
    expect(window.location.search).toBe("?tab=shared");

    const guide = within(list).getByTestId("shared-s1");
    expect(guide).toHaveTextContent("Onboarding guide");
    expect(guide).toHaveTextContent("Lea Martin");
    expect(guide).toHaveTextContent("Document");
    expect(guide).toHaveTextContent(shortDate(GUIDE.published_at as string));
    // When the version read was made (S108-05): the date, with its age when it was before the publication day.
    expect(guide).toHaveTextContent(`${shortDate("2026-12-01T09:00:00Z")} (${relative("2026-12-01T09:00:00Z")})`);
    expect(within(list).getByRole("columnheader", { name: /Made on/ })).toBeInTheDocument();
    expect(within(guide).queryByText("Restricted")).not.toBeInTheDocument();
    // A row opens the artifact's own page.
    expect(within(guide).getByRole("link", { name: "Onboarding guide" })).toHaveAttribute("href", "/artifacts/s1");
    const figures = within(list).getByTestId("shared-s2");
    expect(figures).toHaveTextContent("Marc Petit");
    expect(figures).toHaveTextContent("Sheet");
    expect(within(figures).getByText("Restricted")).toBeInTheDocument();
    expect(within(figures).getByRole("link")).toHaveAttribute("href", "/artifacts/s2");
    // A reader decides nothing: no row is ticked, nothing is kept or erased from here.
    expect(within(list).queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Erase" })).not.toBeInTheDocument();

    fireEvent.click(tab("Mine"));
    expect(await table()).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("says that a member shared an artifact whose owner the server does not name", async () => {
    mocks.sharedArtifacts.mockResolvedValue(page({ ...GUIDE, owner: { id: "u2", display_name: null } }));
    window.history.replaceState(null, "", "/artifacts?tab=shared");
    view();
    const list = await screen.findByRole("table", { name: "Artifacts shared with you" });
    expect(within(list).getByTestId("shared-s1")).toHaveTextContent("A member of your organisation");
  });

  it("opens on what is shared when the address asks for it", async () => {
    window.history.replaceState(null, "", "/artifacts?tab=shared");
    view();
    expect(tab("Shared with me")).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("table", { name: "Artifacts shared with you" })).toBeInTheDocument();
    expect(mocks.myArtifacts).not.toHaveBeenCalled();
  });

  it("says how an artifact gets among those shared when none is", async () => {
    mocks.sharedArtifacts.mockResolvedValue(page());
    view();
    fireEvent.click(tab("Shared with me"));
    expect(await screen.findByText("Nothing is shared with you yet")).toBeInTheDocument();
    expect(screen.getByText(/An artifact a colleague shares with you, with one of your groups, with one of your projects or with the whole organisation is listed here\./)).toBeInTheDocument();
    // The other list's words are not these: each tab says its own.
    expect(screen.queryByText("Nothing kept yet")).not.toBeInTheDocument();
  });

  it("says that what is shared could not be read", async () => {
    mocks.sharedArtifacts.mockRejectedValue(new ApiError(500, { title: "Server error", detail: "the list is down" }));
    view();
    fireEvent.click(tab("Shared with me"));
    expect(await screen.findByText(/the list is down/)).toBeInTheDocument();
  });
});

describe("the Automations tab (S108-04, ADR 0356 §5)", () => {
  const schedule = (more: Record<string, unknown> = {}) => ({
    cron: "0 7 * * 1",
    timezone: "UTC",
    state: "on",
    next_run_at: "2026-12-28T07:00:00Z",
    last_run_state: "succeeded",
    attention: null,
    ...more,
  });
  const WEEKLY = kept("a1", "Plan", { schedule: schedule() });
  const BROKEN = kept("a2", "Deck", { schedule: schedule({ state: "stopped", next_run_at: null, last_run_state: "failed", attention: "stopped" }) });
  const automations = () => screen.findByRole("table", { name: "Your automations" });

  it("lists the scheduled ones with when, the next run, the last outcome and what each asks", async () => {
    mocks.myArtifacts.mockResolvedValue(page(WEEKLY, BROKEN));
    view();
    fireEvent.click(tab("Automations"));
    expect(tab("Automations")).toHaveAttribute("aria-selected", "true");
    expect(window.location.search).toBe("?tab=automations");
    const table = await automations();
    expect(mocks.myArtifacts).toHaveBeenCalledWith({ scheduled: true, cursor: undefined, limit: 50 });
    const weekly = within(table).getByTestId("automation-a1");
    expect(weekly).toHaveTextContent("Every Monday at 7:00 (UTC)");
    expect(weekly).toHaveTextContent("Monday 28 December at 07:00");
    expect(weekly).toHaveTextContent("Succeeded");
    expect(weekly).toHaveTextContent("Nothing");
    const broken = within(table).getByTestId("automation-a2");
    expect(broken).toHaveTextContent("Stopped");
    expect(broken).toHaveTextContent("Failed");
    expect(broken).toHaveTextContent("It stopped. Open it to see why, then set it again.");
  });

  it("opens the artifact's page from anywhere on the row", async () => {
    window.history.replaceState(null, "", "/artifacts?tab=automations");
    mocks.myArtifacts.mockResolvedValue(page(WEEKLY));
    view();
    const weekly = within(await automations()).getByTestId("automation-a1");
    fireEvent.click(within(weekly).getByText("Succeeded"));
    expect(router.push).toHaveBeenCalledWith("/artifacts/a1");
  });

  it("says what an automation is and how to make one when there is none", async () => {
    window.history.replaceState(null, "", "/artifacts?tab=automations");
    mocks.myArtifacts.mockResolvedValue(page());
    view();
    expect(await screen.findByText("You have no automation yet.")).toBeInTheDocument();
    expect(screen.getByText(/a report that is made again on a schedule/)).toHaveTextContent("schedule it from the artifact's page");
    expect(screen.getByRole("link", { name: "Go to Ask" })).toHaveAttribute("href", "/ask");
  });
});
