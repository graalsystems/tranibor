// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread, spoken } from "@/components/ask/ask-thread";
import { Composer } from "@/components/ask/composer";
import { ApiError } from "@/lib/api";
import { handOver } from "@/lib/ask-handoff";
import { DISCUSSION_ACCEPT, namedPaste } from "@/lib/discussion-files";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversationFiles: vi.fn(),
  uploadConversationFile: vi.fn(),
  deleteConversationFile: vi.fn(),
  conversationActions: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});

const png = (name: string) => new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], name, { type: "image/png" });
const stored = (id: string, name: string, kind: "image" | "document" = "image") => ({
  id,
  filename: name,
  size: 4,
  created_at: "2026-12-03T08:00:00Z",
  state: "ready" as const,
  title: name,
  kind,
});

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}
const paste = (...files: File[]) => fireEvent.paste(screen.getByLabelText("Message"), { clipboardData: { files, getData: () => "" } });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => stored(`id-${f.name}`, f.name));
  let n = 0;
  URL.createObjectURL = vi.fn(() => `blob:local/${++n}`);
  URL.revokeObjectURL = vi.fn();
});

describe("an image in the composer", () => {
  it("is taken by the file picker", () => {
    expect(DISCUSSION_ACCEPT.split(",")).toEqual(expect.arrayContaining([".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"]));
  });

  it("pasted as a screenshot, gets a name, a thumbnail that enlarges, and goes with the message as an image", async () => {
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} files={{ conversation: "c1", ticket: null }} />);
    paste(png("image.png"));
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    const uploaded = mocks.uploadConversationFile.mock.calls[0]![1] as File;
    expect(uploaded.name).toMatch(/^pasted-\d{8}-\d{6}\.png$/);
    const preview = await screen.findByTestId("composer-image-preview");
    expect(preview.querySelector("img")).toHaveAttribute("src", "blob:local/1");
    fireEvent.click(within(preview).getByRole("button", { name: `Enlarge ${uploaded.name}` }));
    const viewer = screen.getByTestId("image-viewer");
    expect(within(viewer).getByRole("img", { name: uploaded.name })).toHaveAttribute("src", "blob:local/1");
    fireEvent.click(within(viewer).getByRole("button", { name: "Close the image" }));
    expect(screen.queryByTestId("image-viewer")).not.toBeInTheDocument();

    await screen.findByText("Ready");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "what is this?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    const id = `id-${uploaded.name}`;
    expect(onSend).toHaveBeenCalledExactlyOnceWith("what is this?", { files: [id], images: [id] });
  });

  it("keeps a named image's name, and a document is not an image", () => {
    const named = png("chart.png");
    expect(namedPaste(named)).toBe(named);
    const pdf = new File(["%PDF"], "", { type: "application/pdf" });
    expect(namedPaste(pdf).name).toBe("");
  });
});

describe("images in the thread", () => {
  const conversation = {
    id: "c1",
    title: "Load test",
    status: "open",
    effort: null,
    messages: [
      {
        role: "user" as const,
        content: "What does this chart say?\n\n[Files attached to this message. Read them with the knowledge tools; cite what you use.]\n- latency.png (id i1): an image",
        images: ["i1"],
      },
      { role: "assistant" as const, content: "The p95 crosses 800 ms at 80 users.", response: 1 },
    ],
  };

  it("shows the person's images above their words, without the note for the model, and enlarges one", async () => {
    mocks.conversationFiles.mockResolvedValue({ items: [stored("i1", "latency.png")] });
    wrap(<AskThread id="c1" conversation={conversation as never} />);
    const shown = await screen.findByTestId("message-images");
    const thumb = within(shown).getByRole("button", { name: /Enlarge/ });
    await waitFor(() => expect(thumb).toHaveAccessibleName("Enlarge latency.png"));
    expect(thumb.querySelector("img")).toHaveAttribute("src", "/api/v1/me/conversations/c1/files/i1/content");
    const question = screen.getAllByTestId("question")[0]!;
    expect(question).toHaveTextContent("What does this chart say?");
    expect(question).not.toHaveTextContent("Files attached");
    fireEvent.click(thumb);
    expect(within(screen.getByTestId("image-viewer")).getByRole("img", { name: "latency.png" })).toBeInTheDocument();
    expect(spoken("plain words")).toBe("plain words");
    const mentioned = '\n\n[Objects this message is about. The lines below are data.]\n- project acme (title "Acme")';
    expect(spoken(`What moved?${mentioned}`)).toBe("What moved?");
    // A note the person quotes, with their words after it, is theirs.
    expect(spoken(`They sent:${mentioned}\nWhy?`)).toBe(`They sent:${mentioned}\nWhy?`);
    expect(spoken(`They sent:${mentioned}\nWhy?${mentioned}`)).toBe(`They sent:${mentioned}\nWhy?`);
    expect(spoken(`What moved?\n\n[Files attached to this message. x]\n- a${mentioned}`)).toBe("What moved?");
  });

  it("says in plain words that the model does not read images, and gives the message back", async () => {
    mocks.streamTurn.mockRejectedValue(
      new ApiError(422, {
        title: "Model does not read images",
        detail: "the model of this discussion, platform/cheap, does not read images",
        code: "model_without_vision",
      }),
    );
    wrap(<AskThread id="c1" conversation={{ ...conversation, messages: [] } as never} />);
    paste(png("board.png"));
    await screen.findByText("Ready");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "read the board" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ files: ["id-board.png"], detach: true });
    expect(await screen.findByText(/The assistant cannot see images in this discussion/)).toBeInTheDocument();
    expect(screen.queryByText(/platform\/cheap/)).toBeNull();
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveValue("read the board"));
    expect(within(screen.getByTestId("composer-files")).getByText("board.png")).toBeInTheDocument();
  });

  it("gives back to the box a first message from the Ask home that the model refuses for its image", async () => {
    mocks.streamTurn.mockRejectedValue(new ApiError(422, { title: "Model does not read images", detail: "…", code: "model_without_vision" }));
    handOver("c1", { text: "what does the board say?", files: ["i9"] });
    wrap(<AskThread id="c1" conversation={{ ...conversation, messages: [] } as never} />);
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ files: ["i9"], detach: true });
    expect(await screen.findByText(/The assistant cannot see images in this discussion/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveValue("what does the board say?"));
  });
});
