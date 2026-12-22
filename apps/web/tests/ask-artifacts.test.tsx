// SPDX-License-Identifier: Apache-2.0
/**
 * The artifacts an answer wrote (S95-03, ADR 0295 §4 and §5): their cards, and the preview over the discussion
 * (S91-36), with the versions the server numbered, the export in the viewers, the source and the downloads.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { ConversationView } from "@/components/assistants/conversation-view";
import { ApiError } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  artifact: vi.fn(),
  artifactExport: vi.fn(),
  artifactContent: vi.fn(),
  openArtifactPage: vi.fn(),
  keepArtifact: vi.fn(),
  unkeepArtifact: vi.fn(),
  myAssistants: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});

const written = (id: string, version = 1, title = "Plan", layout = "document") => ({ id, name: title.toLowerCase(), title, version, layout });
const answer = (...artifacts: unknown[]) => ({ role: "assistant", content: "Here it is.", artifacts });
const discussion = (...answers: unknown[]) => ({
  id: "c1",
  title: "Plan",
  agent: "ask",
  status: "open",
  messages: answers.flatMap((a) => [{ role: "user", content: "Write it" }, a]),
});
/** The head as `GET /artifacts/{id}` gives it: its versions, the newest first, numbered by the server. */
const head = (id: string, ...versions: number[]) => ({
  id,
  name: "plan",
  title: "Plan",
  layout: "document",
  org: "northwind",
  origin: "c1",
  version: versions[0],
  created_at: "2026-12-13T08:00:00Z",
  updated_at: "2026-12-13T08:00:00Z",
  versions: { items: versions.map((version) => ({ name: "plan", type: "markdown", kind: "markdown", media_type: "text/markdown", version })), meta: { has_more: false } },
});

const OFFICE = { pptx: "deck.pptx", docx: "memo.docx", xlsx: "book.xlsx" } as const;
const fixture = (name: string): ArrayBuffer => {
  const data = readFileSync(join(__dirname, "fixtures/office", name));
  return data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer;
};
/** What the Word viewer shows of `memo.docx`, and the PowerPoint viewer of `deck.pptx`. */
const memo = async (opened: HTMLElement) => within(await within(opened).findByTestId("office-docx")).getByRole("heading", { level: 1, name: "Board memo" });

function view() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ConversationView id="c1" />
    </QueryClientProvider>,
  );
  return { again: () => client.invalidateQueries({ queryKey: ["conversation", "c1"] }) };
}
const wide = (matches: boolean) => vi.stubGlobal("matchMedia", () => ({ matches, addEventListener: () => {}, removeEventListener: () => {} }));
const panel = (name = "Preview of Plan") => screen.findByRole("dialog", { name });

beforeEach(() => {
  vi.clearAllMocks();
  wide(true);
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.artifact.mockImplementation(async (id: string) => head(id, 2, 1));
  // The export is a real Office file, as the API lays one out: the panel hands it to the viewers a ticket uses.
  mocks.artifactExport.mockImplementation(async (id: string, version: number, format: keyof typeof OFFICE | "md") =>
    format === "md" ? new Blob([`# Source of ${id} v${version}`], { type: "text/markdown" }) : new Blob([fixture(OFFICE[format])]),
  );
  mocks.artifactContent.mockImplementation(async (id: string, version: number) => new Blob([`<h1>Source of ${id} v${version}</h1>`], { type: "text/plain" }));
  mocks.openArtifactPage.mockImplementation(async (id: string, version: number) => ({ url: `https://pages.example.net/s/${id}-${version}`, expires_at: "2026-12-14T09:05:00Z" }));
  URL.createObjectURL = vi.fn(() => "blob:local/1");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

describe("the artifacts an answer wrote", () => {
  it("are one card each under it, with what they are and a download that needs no preview", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AskThread id="c1" conversation={discussion(answer(written("a1", 2, "Deck", "slides"))) as never} />
      </QueryClientProvider>,
    );
    const cards = screen.getByRole("list", { name: "Documents written" });
    expect(cards).toHaveTextContent("Slides · version 2");
    const download = within(cards).getByRole("link", { name: "Download Deck as PPTX" });
    expect(download).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a1\/versions\/2\/export$/));
    expect(download).toHaveAttribute("download", "Deck.pptx");
    expect(within(cards).queryByRole("button")).not.toBeInTheDocument();
  });

  it("open over the discussion, which keeps its layout; Escape closes and gives the focus back", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1"))));
    mocks.artifact.mockImplementation(async (id: string) => head(id, 1));
    view();
    const card = await screen.findByRole("button", { name: "Preview Plan, version 1" });
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
    expect(mocks.artifactExport).not.toHaveBeenCalled();
    card.focus();
    fireEvent.click(card);
    const opened = await panel();
    // The default export of a document, read by the viewer a ticket's docx is read by.
    expect(await memo(opened)).toBeInTheDocument();
    expect(mocks.artifactExport).toHaveBeenCalledWith("a1", 1, "docx");
    expect(opened).toContainElement(document.activeElement as HTMLElement);
    // Over the page (S91-36): drawn from the body, 560 px wide, and nothing asks the page to make room.
    expect(opened.parentElement).toBe(document.body);
    expect(opened.style.getPropertyValue("--side-panel-width")).toBe("560px");
    expect(document.documentElement.getAttribute("style")).toBeNull();
    // It stops above the discussion's box: the room is measured on the panel, from the box's top to the window's bottom.
    expect(opened).toHaveClass("ask-over-composer");
    expect(opened.style.getPropertyValue("--ask-composer-room")).toMatch(/^\d+px$/);
    expect(screen.getByLabelText("Message")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Plan, version 1, shown in the preview" })).toBe(card);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
    expect(card).toHaveFocus();
  });

  it("open by themselves when just written, without taking the focus, and only where there is room", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer()));
    const { again } = view();
    const box = await screen.findByLabelText("Message");
    await screen.findByText("Here it is.");
    box.focus();
    mocks.conversation.mockResolvedValue(discussion(answer(), answer(written("a1"))));
    await again();
    await panel();
    expect(box).toHaveFocus();

    // An edit while the panel is open: the next version takes the view, and the versions are read again.
    mocks.conversation.mockResolvedValue(discussion(answer(), answer(written("a1")), answer(written("a1", 2))));
    await again();
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenLastCalledWith("a1", 2, "docx"));
    expect(await memo(await panel())).toBeInTheDocument();
    expect(mocks.artifact).toHaveBeenCalledTimes(2);
    expect(box).toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    wide(false);
    mocks.conversation.mockResolvedValue(discussion(answer(), answer(written("a1")), answer(written("a1", 2)), answer(written("a2", 1, "Other"))));
    await again();
    await screen.findByRole("button", { name: "Preview Other, version 1" });
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
  });

  it("close on a press in the discussion but not in its box, even opened by themselves; a press on another card shows that one (S91-36)", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1")), answer(written("a2", 1, "Other"))));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 1" }));
    await panel();
    // The card that opens a preview switches it: pressing it is not a press outside.
    const other = screen.getByRole("button", { name: "Preview Other, version 1" });
    fireEvent.pointerDown(other);
    fireEvent.click(other);
    expect(await panel("Preview of Other")).toBeInTheDocument();
    // A press in the discussion's box, its field or one of its buttons, keeps it: the person writes with the preview in
    // view, and a page running in it stays under its keyboard protection (e2e-pages/hostile-page.spec.ts).
    fireEvent.pointerDown(screen.getByLabelText("Message"));
    for (const button of within(screen.getByTestId("composer")).getAllByRole("button")) fireEvent.pointerDown(button);
    expect(screen.getByRole("dialog", { name: "Preview of Other" })).toBeInTheDocument();
    // A press anywhere else in the page closes it.
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument();
  });

  it("list the versions the server numbered, whatever the answers of this page name", async () => {
    // One answer names version 3; the server holds 3, 2 and 1 (an earlier answer is gone, or was never loaded).
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1", 3), written("x", 1, "Other"))));
    mocks.artifact.mockImplementation(async (id: string) => head(id, 3, 2, 1));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 3" }));
    const opened = await panel();
    const versions = within(opened).getByLabelText("Version");
    await waitFor(() => expect(within(versions).getAllByRole("option").map((o) => o.textContent)).toEqual(["Version 3 (latest)", "Version 2", "Version 1"]));
    expect(mocks.artifact).toHaveBeenCalledWith("a1");
    expect(versions).toHaveDisplayValue("Version 3 (latest)");
    await memo(opened);
    expect(mocks.artifactExport).toHaveBeenLastCalledWith("a1", 3, "docx");
    fireEvent.change(versions, { target: { value: "1" } });
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenLastCalledWith("a1", 1, "docx"));
    expect(versions).toHaveDisplayValue("Version 1");
    expect(await memo(opened)).toBeInTheDocument();
  });

  it("say that the version in view is restricted, and not of an earlier one that is not", async () => {
    // Version 2 was written after a restricted read (S95-05); version 1, before it.
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1", 2))));
    mocks.artifact.mockImplementation(async (id: string) => {
      const held = head(id, 2, 1);
      return { ...held, versions: { ...held.versions, items: held.versions.items.map((v) => ({ ...v, restricted: v.version === 2 })) } };
    });
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 2" }));
    const opened = await panel();
    const mark = await within(opened).findByText("Restricted");
    expect(mark).toHaveAttribute("title", "This version was written after the discussion read restricted content.");
    fireEvent.change(within(opened).getByLabelText("Version"), { target: { value: "1" } });
    await waitFor(() => expect(within(opened).queryByText("Restricted")).not.toBeInTheDocument());
  });

  it("show what opening a version before delivery showed: its findings when it failed, a mark when it passed", async () => {
    // S97-04: version 2 was delivered with its findings after the two rewrites; version 1 passed.
    const failed = {
      status: "failed",
      attempt: 2,
      findings: [
        { kind: "low_contrast", message: "“Opening hours” has a contrast of 1.98:1, under 4.5:1", target: "p.faint" },
        { kind: "overflow", message: "The page is 336 px wider than a 390 px window", width: 390 },
        { kind: "overlap", message: "On slide 2, `Title` and `Chart` overlap", slide: 2, mode: "dark" },
      ],
    };
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1", 2))));
    mocks.artifact.mockImplementation(async (id: string) => {
      const held = head(id, 2, 1);
      const checks = (v: number) => (v === 2 ? failed : { status: "passed", findings: [] });
      return { ...held, versions: { ...held.versions, items: held.versions.items.map((v) => ({ ...v, checks: checks(v.version) })) } };
    });
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 2" }));
    const opened = await panel();
    const note = await within(opened).findByRole("note", { name: "What opening it showed" });
    expect(note).toHaveTextContent("Delivered with what opening it before delivery showed (3):");
    const items = within(note).getAllByRole("listitem").map((item) => item.textContent);
    expect(items).toEqual([
      "Low contrast: “Opening hours” has a contrast of 1.98:1, under 4.5:1",
      "Wider than the window (390 px wide): The page is 336 px wider than a 390 px window",
      "Overlapping shapes (dark mode, slide 2): On slide 2, `Title` and `Chart` overlap",
    ]);
    expect(await within(opened).findByTestId("office-docx")).toBeInTheDocument();
    fireEvent.change(within(opened).getByLabelText("Version"), { target: { value: "1" } });
    await waitFor(() => expect(within(opened).queryByRole("note", { name: "What opening it showed" })).not.toBeInTheDocument());
    expect(within(opened).getByText("Opened before delivery")).toHaveAttribute(
      "title",
      "The platform opened this version in a sandbox before delivering it and saw nothing wrong.",
    );
  });

  it("show the source in a second tab and offer the downloads of the version in view", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1", 2, "Deck", "slides"))));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Deck, version 2" }));
    const opened = await panel("Preview of Deck");
    expect(await within(opened).findByTestId("office-pptx")).toHaveTextContent("Quarterly business review");
    expect(mocks.artifactExport).toHaveBeenCalledWith("a1", 2, "pptx");
    expect(within(opened).getByRole("tab", { name: "Preview" })).toHaveAttribute("aria-selected", "true");
    const links = ["PPTX", "DOCX", "MD"].map((format) => within(opened).getByRole("link", { name: `Download Deck as ${format}` }));
    expect(links.map((link) => link.getAttribute("href"))).toEqual(
      ["pptx", "docx", "md"].map((format) => expect.stringMatching(new RegExp(`/artifacts/a1/versions/2/export\\?format=${format}$`))),
    );
    expect(links.map((link) => link.getAttribute("download"))).toEqual(["Deck.pptx", "Deck.docx", "Deck.md"]);
    expect(within(opened).queryByRole("link", { name: /XLSX/ })).not.toBeInTheDocument();

    fireEvent.click(within(opened).getByRole("tab", { name: "Source" }));
    expect(await within(opened).findByRole("heading", { name: "Source of a1 v2" })).toBeInTheDocument();
    expect(within(opened).queryByTestId("office-pptx")).not.toBeInTheDocument();
    expect(mocks.artifactExport).toHaveBeenLastCalledWith("a1", 2, "md");
    expect(within(opened).getByRole("tab", { name: "Source" })).toHaveAttribute("aria-selected", "true");
  });

  it("are kept by a toggle that says what keeping means, once the server answered", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1"))));
    mocks.artifact.mockImplementation(async (id: string) => head(id, 1));
    let answerIt: (kept: unknown) => void = () => {};
    mocks.keepArtifact.mockReturnValue(new Promise((resolve) => (answerIt = resolve)));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 1" }));
    const opened = await panel();
    const keep = within(opened).getByRole("button", { name: "Keep" });
    // Not kept, and it says what that means: it goes with its discussion.
    await waitFor(() => expect(keep).toBeEnabled());
    expect(keep).toHaveAttribute("aria-pressed", "false");
    expect(keep).toHaveAccessibleDescription("Keep it and it stays after its discussion is erased; otherwise it is erased with it.");
    fireEvent.click(keep);
    await waitFor(() => expect(mocks.keepArtifact).toHaveBeenCalledWith("a1"));
    // Nothing is shown as kept before the server said so.
    await waitFor(() => expect(keep).toBeDisabled());
    expect(keep).toHaveAttribute("aria-pressed", "false");
    answerIt({ ...head("a1", 1), kept: true, kept_at: "2026-12-13T09:00:00Z", versions: undefined });
    await waitFor(() => expect(keep).toHaveAttribute("aria-pressed", "true"));
    expect(keep).toHaveAccessibleDescription("Kept: it stays on your Artifacts page after its discussion is erased.");
    // The versions the panel had read are still there: the answer is a head, not its revisions.
    expect(within(opened).getByLabelText("Version")).toHaveDisplayValue("Version 1 (latest)");

    mocks.unkeepArtifact.mockResolvedValue({ ...head("a1", 1), kept: false, kept_at: null });
    fireEvent.click(keep);
    await waitFor(() => expect(keep).toHaveAttribute("aria-pressed", "false"));
    expect(mocks.unkeepArtifact).toHaveBeenCalledWith("a1");
  });

  it("say that one whose discussion is gone cannot stop being kept, and leave it kept", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1"))));
    mocks.artifact.mockImplementation(async (id: string) => ({ ...head(id, 1), kept: true, kept_at: "2026-12-13T09:00:00Z" }));
    mocks.unkeepArtifact.mockRejectedValue(new ApiError(409, { title: "State conflict", detail: "the discussion that wrote this artifact no longer exists", code: "discussion_gone" }));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 1" }));
    const opened = await panel();
    const keep = within(opened).getByRole("button", { name: "Keep" });
    await waitFor(() => expect(keep).toHaveAttribute("aria-pressed", "true"));
    fireEvent.click(keep);
    expect(await within(opened).findByText("Its discussion no longer exists, so it cannot stop being kept: erase it instead.")).toBeInTheDocument();
    expect(keep).toHaveAttribute("aria-pressed", "true");
    expect(mocks.keepArtifact).not.toHaveBeenCalled();
  });

  it("say why one cannot be read, and close when it is erased", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1"))));
    mocks.artifactExport.mockRejectedValue(new ApiError(404, { title: "Not found", detail: "Artifact a1" }));
    const { again } = view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan, version 1" }));
    expect(await within(await panel()).findByText(/It could not be read/)).toBeInTheDocument();
    // Erased: the server no longer puts it under any answer.
    mocks.conversation.mockResolvedValue(discussion(answer()));
    await again();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Preview/ })).not.toBeInTheDocument());
  });
});

/** A page and a diagram (S95-15, ADR 0301 §10): the frame is `page-frame.test.tsx`; here, that the panel uses it. */
describe("the pages an answer wrote", () => {
  const PROVENANCE = { sources: [{ kind: "connector", ref: { connector: "crm" }, label: "crm · list", restricted: false }] };
  const page = (type: "html" | "mermaid", more: Record<string, unknown> = {}) => async (id: string) => {
    const held = head(id, 2, 1);
    const items = held.versions.items.map((v) => ({ ...v, type, kind: "file", provenance: PROVENANCE, ...more }));
    return { ...held, layout: type === "html" ? "page" : "diagram", versions: { ...held.versions, items } };
  };
  const open = async (layout: string) => {
    mocks.conversation.mockResolvedValue(discussion(answer(written("a1", 2, "Sales", layout))));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Sales, version 2" }));
    return panel("Preview of Sales");
  };

  it("say what the page is and what it was made from, then run it in the frame on a click", async () => {
    mocks.artifact.mockImplementation(page("html"));
    const opened = await open("page");
    const before = await within(opened).findByTestId("page-before");
    expect(before).toHaveTextContent("An assistant wrote this page.");
    expect(before).toHaveTextContent("crm · list");
    expect(mocks.openArtifactPage).not.toHaveBeenCalled();
    fireEvent.click(within(before).getByRole("button", { name: "Run the page" }));
    expect(await within(opened).findByTitle("Sales, generated content")).toHaveAttribute("src", "https://pages.example.net/s/a1-2");
    // Another version is another page: nothing of this one goes on running.
    fireEvent.change(within(opened).getByLabelText("Version"), { target: { value: "1" } });
    expect(await within(opened).findByTestId("page-before")).toBeInTheDocument();
    expect(opened.querySelector("iframe")).toBeNull();
    // Neither an Office export nor its preview is asked of a page, nor its source while nobody reads it.
    expect(mocks.artifactContent).not.toHaveBeenCalled();
    expect(mocks.artifactExport).not.toHaveBeenCalled();
  });

  it("draw a diagram at once, with its source in the second tab and one download, of that source", async () => {
    mocks.artifact.mockImplementation(page("mermaid"));
    const opened = await open("diagram");
    expect(await within(opened).findByTitle("Sales, generated content")).toHaveAttribute("src", "https://pages.example.net/s/a1-2");
    fireEvent.click(within(opened).getByRole("tab", { name: "Source" }));
    expect(await within(opened).findByText("<h1>Source of a1 v2</h1>")).toBeInTheDocument();
    expect(opened.querySelector("iframe")).toBeNull();
    const links = within(opened).getAllByRole("link", { name: /^Download Sales/ });
    expect(links.map((link) => link.getAttribute("download"))).toEqual(["Sales.mmd"]);
  });

  it("show the source and why, when the version does not run", async () => {
    mocks.artifact.mockImplementation(page("html", { restricted: true }));
    const opened = await open("page");
    expect(await within(opened).findByRole("status")).toHaveTextContent("It was written after restricted content was read");
    expect(await within(opened).findByText("<h1>Source of a1 v2</h1>")).toBeInTheDocument();
    expect(mocks.openArtifactPage).not.toHaveBeenCalled();
  });
});
