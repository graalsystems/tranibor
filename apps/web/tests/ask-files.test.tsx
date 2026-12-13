// SPDX-License-Identifier: Apache-2.0
/** The files an answer wrote (ADR 0293): their cards, and the preview beside the discussion. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { ConversationView } from "@/components/assistants/conversation-view";
import { SIDE_PANEL_WIDTH_VAR } from "@/components/side-panel";
import { ApiError } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  conversationFileContent: vi.fn(),
  myAssistants: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});

const file = (id: string, filename = "Plan.md") => ({ id, filename, size: 2048, created_at: "2026-12-13T08:00:00Z", state: "ready", title: "Plan", kind: "document" });
const answer = (...files: unknown[]) => ({ role: "assistant", content: "Here it is.", files });
const discussion = (...answers: unknown[]) => ({
  id: "c1",
  title: "Plan",
  agent: "ask",
  status: "open",
  messages: answers.flatMap((a) => [{ role: "user", content: "Write it" }, a]),
});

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
const panel = (name = "Preview of Plan.md") => screen.findByRole("complementary", { name });

beforeEach(() => {
  vi.clearAllMocks();
  wide(true);
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.conversationFileContent.mockImplementation(async (_: string, id: string) => new Blob([`# Text of ${id}`], { type: "text/markdown" }));
  URL.createObjectURL = vi.fn(() => "blob:local/1");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

describe("the files an answer wrote", () => {
  it("are one card each under it, with what they are and a download that needs no preview", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AskThread id="c1" conversation={discussion(answer(file("f1", "Deck.pptx"))) as never} />
      </QueryClientProvider>,
    );
    const cards = screen.getByRole("list", { name: "Files written" });
    expect(cards).toHaveTextContent("PPTX · 2.0 KiB");
    const download = within(cards).getByRole("link", { name: "Download Deck.pptx" });
    expect(download).toHaveAttribute("href", expect.stringContaining("/me/conversations/c1/files/f1/content"));
    expect(download).toHaveAttribute("download", "Deck.pptx");
    expect(within(cards).queryByRole("button")).not.toBeInTheDocument();
  });

  it("open beside the discussion, which stays in use; Escape closes and gives the focus back", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(file("f1"))));
    view();
    const card = await screen.findByRole("button", { name: "Preview Plan.md" });
    expect(screen.queryByRole("complementary", { name: /Preview/ })).not.toBeInTheDocument();
    expect(mocks.conversationFileContent).not.toHaveBeenCalled();
    card.focus();
    fireEvent.click(card);
    const opened = await panel();
    expect(await within(opened).findByRole("heading", { name: "Text of f1" })).toBeInTheDocument();
    expect(opened).toContainElement(document.activeElement as HTMLElement);
    expect(document.documentElement.style.getPropertyValue(SIDE_PANEL_WIDTH_VAR)).toBe("560px");
    expect(screen.getByLabelText("Message")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Plan.md, shown in the preview" })).toBe(card);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("complementary", { name: /Preview/ })).not.toBeInTheDocument();
    expect(card).toHaveFocus();
  });

  it("open by themselves when just written, without taking the focus, and only where there is room", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer()));
    const { again } = view();
    const box = await screen.findByLabelText("Message");
    await screen.findByText("Here it is.");
    box.focus();
    mocks.conversation.mockResolvedValue(discussion(answer(), answer(file("f1"))));
    await again();
    await panel();
    expect(box).toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    wide(false);
    mocks.conversation.mockResolvedValue(discussion(answer(), answer(file("f1")), answer(file("f2", "Other.md"))));
    await again();
    await screen.findByRole("button", { name: "Preview Other.md" });
    expect(screen.queryByRole("complementary", { name: /Preview/ })).not.toBeInTheDocument();
  });

  it("show their earlier versions, the files of the same name, the last one first in view", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(file("f1")), answer(file("f2"), file("x", "Other.md"))));
    view();
    fireEvent.click((await screen.findAllByRole("button", { name: "Preview Plan.md" }))[1]!);
    const opened = await panel();
    const versions = within(opened).getByLabelText("Version");
    expect(versions).toHaveDisplayValue("Version 2 of 2");
    await within(opened).findByRole("heading", { name: "Text of f2" });
    fireEvent.change(versions, { target: { value: "f1" } });
    expect(await within(opened).findByRole("heading", { name: "Text of f1" })).toBeInTheDocument();
  });

  it("say why one cannot be read, and close when it is erased", async () => {
    mocks.conversation.mockResolvedValue(discussion(answer(file("f1"))));
    mocks.conversationFileContent.mockRejectedValue(new ApiError(404, { title: "Not found", detail: "File f1" }));
    const { again } = view();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Plan.md" }));
    expect(await within(await panel()).findByText(/The file could not be read/)).toBeInTheDocument();
    mocks.conversation.mockResolvedValue(discussion(answer()));
    await again();
    await waitFor(() => expect(screen.queryByRole("complementary", { name: /Preview/ })).not.toBeInTheDocument());
  });
});
