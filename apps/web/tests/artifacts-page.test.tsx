// SPDX-License-Identifier: Apache-2.0
/**
 * The Artifacts page (S95-04, ADR 0295 §6): the artifacts the person kept, each with its layout, its latest version
 * and when it was last written, opened in the viewer the Ask panel uses; stopping to keep and erasing. Beside them
 * (S95-07, ADR 0295 §9), in a second tab, what others shared with the person.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ArtifactsPage from "@/app/artifacts/page";
import { GROUPS, NAV, orgSection } from "@/components/shell/navigation";
import { ApiError } from "@/lib/api";
import { shortDate } from "@/lib/format";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/artifacts", useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  myArtifacts: vi.fn(),
  sharedArtifacts: vi.fn(),
  artifact: vi.fn(),
  artifactExport: vi.fn(),
  artifactContent: vi.fn(),
  keepArtifact: vi.fn(),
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
const detail = (head: ReturnType<typeof kept>) => ({
  ...head,
  versions: {
    items: Array.from({ length: head.version as number }, (_, index) => ({ name: head.name, type: "markdown", kind: "markdown", media_type: "text/markdown", version: (head.version as number) - index })),
    meta: { has_more: false },
  },
});
const fixture = (name: string): ArrayBuffer => {
  const data = readFileSync(join(__dirname, "fixtures/office", name));
  return data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer;
};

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
const GUIDE = shared("s1", "Onboarding guide");
const FIGURES = shared("s2", "Figures", { layout: "sheet", restricted: true, owner: { id: "u3", display_name: "Marc Petit" }, published_at: "2026-12-11T09:00:00Z" });
const tab = (name: string) => screen.getByRole("tab", { name });

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/artifacts");
  mocks.myArtifacts.mockResolvedValue(page(PLAN, DECK));
  mocks.sharedArtifacts.mockResolvedValue(page(GUIDE, FIGURES));
  mocks.artifact.mockImplementation(async (id: string) => detail(id === "a1" ? PLAN : DECK));
  mocks.artifactExport.mockImplementation(async (_id: string, _version: number, format: string) =>
    format === "md" ? new Blob(["# The source"], { type: "text/markdown" }) : new Blob([fixture(format === "pptx" ? "deck.pptx" : "memo.docx")]),
  );
  URL.createObjectURL = vi.fn(() => "blob:local/1");
  URL.revokeObjectURL = vi.fn();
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
    expect(within(plan).getByRole("button", { name: "Open Plan" })).toHaveTextContent("Plan");
    expect(plan).toHaveTextContent("Document");
    expect(plan).toHaveTextContent("Version 2");
    expect(plan).toHaveTextContent(shortDate(PLAN.updated_at as string));
    expect(within(plan).getByRole("link", { name: "Open the discussion" })).toHaveAttribute("href", "/ask/c-a1");
    expect(within(plan).queryByText("Restricted")).not.toBeInTheDocument();

    const deck = await row("a2");
    expect(deck).toHaveTextContent("Slides");
    expect(deck).toHaveTextContent("Version 1");
    expect(within(deck).getByText("Restricted")).toBeInTheDocument();
    // Its discussion was erased: nothing opens it.
    expect(within(deck).queryByRole("link")).not.toBeInTheDocument();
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
    expect(within(await row("a4")).queryByRole("link")).toBeNull();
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

  it("opens one in the viewer of the Ask panel: its versions, its preview and its downloads", async () => {
    view();
    fireEvent.click(within(await row("a1")).getByRole("button", { name: "Open Plan" }));
    const opened = await screen.findByRole("dialog", { name: "Preview of Plan" });
    expect(await within(opened).findByTestId("office-docx")).toBeInTheDocument();
    expect(mocks.artifactExport).toHaveBeenCalledWith("a1", 2, "docx");
    const versions = within(opened).getByLabelText("Version");
    await waitFor(() => expect(within(versions).getAllByRole("option").map((o) => o.textContent)).toEqual(["Version 2 (latest)", "Version 1"]));
    expect(within(opened).getByRole("link", { name: "Download Plan as DOCX" })).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a1\/versions\/2\/export\?format=docx$/));
    await waitFor(() => expect(within(opened).getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "true"));
    fireEvent.change(versions, { target: { value: "1" } });
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenLastCalledWith("a1", 1, "docx"));
    fireEvent.click(within(opened).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
  });

  it("opens its preview over the list, which keeps its layout; a press elsewhere closes it, another title switches it (S91-36)", async () => {
    view();
    const list = await table();
    const page = list.closest("[role=tabpanel]") as HTMLElement;
    const before = { page: page.className, root: document.documentElement.getAttribute("style") };
    const open = within(await row("a1")).getByRole("button", { name: "Open Plan" });
    fireEvent.pointerDown(open);
    fireEvent.click(open);
    const opened = await screen.findByRole("dialog", { name: "Preview of Plan" });
    // Over the page: drawn from the body, outside the list, and nothing tells the page to make room.
    expect(opened.parentElement).toBe(document.body);
    expect(page).not.toContainElement(opened);
    expect(page.className).toBe(before.page);
    expect(document.documentElement.getAttribute("style")).toBe(before.root);
    expect(opened).toContainElement(document.activeElement as HTMLElement);

    // Another title shows that artifact instead: the panel is not closed and opened again.
    const deck = within(await row("a2")).getByRole("button", { name: "Open Deck" });
    fireEvent.pointerDown(deck);
    expect(opened).toBeInTheDocument();
    fireEvent.click(deck);
    expect(await screen.findByRole("dialog", { name: "Preview of Deck" })).toBeInTheDocument();

    // A press anywhere else on the page closes it.
    fireEvent.pointerDown(screen.getByRole("heading", { level: 1, name: "Artifacts" }));
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
  });

  it("shows a revision that is a file as it was written, without an export", async () => {
    const REPORT = kept("a3", "Report", { type: "docx", layout: null, version: 1 });
    mocks.myArtifacts.mockResolvedValue(page(REPORT));
    mocks.artifact.mockResolvedValue({ ...REPORT, versions: { items: [{ name: "report", type: "docx", kind: "file", media_type: "application/octet-stream", version: 1 }], meta: { has_more: false } } });
    mocks.artifactContent.mockResolvedValue(new Blob([fixture("memo.docx")]));
    view();
    fireEvent.click(within(await row("a3")).getByRole("button", { name: "Open Report" }));
    const opened = await screen.findByRole("dialog", { name: "Preview of Report" });
    expect(await within(opened).findByTestId("office-docx")).toBeInTheDocument();
    expect(mocks.artifactContent).toHaveBeenCalledWith("a3", 1);
    expect(mocks.artifactExport).not.toHaveBeenCalled();
    expect(within(opened).getByRole("link", { name: "Download Report" })).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a3\/versions\/1\/content\?download=true$/));
    expect(within(opened).queryByRole("tab")).not.toBeInTheDocument();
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

  it("lets one go from its preview: it leaves the list, and the preview stays open with the toggle released", async () => {
    mocks.unkeepArtifact.mockResolvedValue({ ...PLAN, kept: false, kept_at: null });
    view();
    fireEvent.click(within(await row("a1")).getByRole("button", { name: "Open Plan" }));
    const opened = await screen.findByRole("dialog", { name: "Preview of Plan" });
    const toggle = within(opened).getByRole("button", { name: "Keep" });
    await waitFor(() => expect(toggle).toHaveAttribute("aria-pressed", "true"));
    mocks.myArtifacts.mockResolvedValue(page(DECK));
    fireEvent.click(toggle);
    await waitFor(() => expect(mocks.unkeepArtifact).toHaveBeenCalledWith("a1"));
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Artifacts you kept" })).queryByTestId("artifact-a1")).not.toBeInTheDocument());
    expect(screen.getByRole("dialog", { name: "Preview of Plan" })).toBeInTheDocument();
    expect(within(opened).getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "false");
  });

  it("erases one after a confirmation that names it, and closes its preview", async () => {
    mocks.deleteArtifact.mockResolvedValue(undefined);
    view();
    fireEvent.click(within(await row("a2")).getByRole("button", { name: "Open Deck" }));
    await screen.findByRole("dialog", { name: "Preview of Deck" });
    await tick("a2");
    fireEvent.click(screen.getByRole("button", { name: "Erase" }));
    expect(await screen.findByText("Erase Deck? Every version of it is erased, and this cannot be undone.")).toBeInTheDocument();
    expect(mocks.deleteArtifact).not.toHaveBeenCalled();
    mocks.myArtifacts.mockResolvedValue(page(PLAN));
    fireEvent.click(screen.getByRole("button", { name: "Erase Deck" }));
    await waitFor(() => expect(mocks.deleteArtifact).toHaveBeenCalledWith("a2"));
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Artifacts you kept" })).queryByTestId("artifact-a2")).not.toBeInTheDocument());
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
    expect(mocks.unkeepArtifact).not.toHaveBeenCalled();
  });
});

describe("the two lists of the Artifacts page", () => {
  it("opens on the person's own, and asks for what is shared with them only when they choose that tab", async () => {
    view();
    expect(screen.getByRole("tablist", { name: "Whose artifacts" })).toBeInTheDocument();
    expect(screen.getAllByRole("tab").map((each) => each.textContent)).toEqual(["Mine", "Shared with me"]);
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
