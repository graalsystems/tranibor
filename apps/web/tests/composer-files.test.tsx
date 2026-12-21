// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { Composer } from "@/components/ask/composer";
import type { TicketTarget } from "@/components/ask/use-composer-files";
import { ApiError } from "@/lib/api";
import { MAX_FILE_BYTES, MAX_FILES, refusalAtDrop } from "@/lib/discussion-files";
import { LOCALE_KEY } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversationFiles: vi.fn(),
  uploadConversationFile: vi.fn(),
  deleteConversationFile: vi.fn(),
  conversationActions: vi.fn(),
  streamTurn: vi.fn(),
  workItem: vi.fn(),
  workflowNamed: vi.fn(),
  attachWorkItemFiles: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, workItem: mocks.workItem, workflowNamed: mocks.workflowNamed, attachWorkItemFiles: mocks.attachWorkItemFiles } };
});

const ticket: TicketTarget = { id: "w1", label: "REC-12", rule: { accept: ["pdf", "markdown"], min: 0, max: 5 } };
const file = (name: string, size = 10) => {
  const made = new File(["x"], name, { type: "application/octet-stream" });
  Object.defineProperty(made, "size", { value: size });
  return made;
};
const stored = (id: string, name: string) => ({ id, filename: name, size: 10, created_at: "2026-12-01T08:00:00Z", state: "ready" as const, title: name });

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}
const drop = (...files: File[]) => fireEvent.drop(screen.getByTestId("composer"), { dataTransfer: { files, types: ["Files"] } });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.deleteConversationFile.mockResolvedValue(undefined);
});

describe("refusal at the drop", () => {
  it("says no to a type, a size and a twenty-first file before anything is uploaded", () => {
    expect(refusalAtDrop({ name: "photo.heic", size: 5 }, 0)?.key).toBe("ask.refuseType");
    expect(refusalAtDrop({ name: "photo.png", size: 5 }, 0)).toBeNull(); // S63-93: an image is taken
    expect(refusalAtDrop({ name: "big.pdf", size: MAX_FILE_BYTES + 1 }, 0)?.key).toBe("ask.refuseSize");
    expect(refusalAtDrop({ name: "ok.pdf", size: MAX_FILE_BYTES }, MAX_FILES - 1)).toBeNull();
    expect(refusalAtDrop({ name: "ok.pdf", size: 5 }, MAX_FILES)?.key).toBe("ask.refuseCount");
  });

  it("shows a plain message for each refused file and uploads none of them", async () => {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    drop(file("photo.heic"), file("huge.pdf", MAX_FILE_BYTES + 1));
    expect(await screen.findByText(/photo\.heic: this kind of file cannot be read here/)).toBeInTheDocument();
    expect(screen.getByText("huge.pdf: larger than 10 MB.")).toBeInTheDocument();
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
    expect(screen.queryByTestId("composer-files")).not.toBeInTheDocument();
  });

  it("counts the files the discussion already holds", async () => {
    mocks.conversationFiles.mockResolvedValue({ items: Array.from({ length: MAX_FILES }, (_, i) => stored(`f${i}`, `a${i}.pdf`)) });
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    await waitFor(() => expect(mocks.conversationFiles).toHaveBeenCalled());
    await screen.findByTestId("composer");
    await waitFor(() => {
      drop(file("one-more.pdf"));
      expect(screen.getByText("one-more.pdf: a discussion holds at most 20 files.")).toBeInTheDocument();
    });
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
  });
});

describe("file chips", () => {
  it("go from uploading to reading to ready, and the message waits for them", async () => {
    let sent: () => void = () => undefined;
    let finish: (value: unknown) => void = () => undefined;
    mocks.uploadConversationFile.mockImplementation((_id: string, _file: File, onSent: () => void) => {
      sent = onSent;
      return new Promise((resolve) => (finish = resolve));
    });
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} files={{ conversation: "c1", ticket: null }} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "read it" } });
    drop(file("cv.pdf"));
    expect(await screen.findByText("Uploading…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Waiting for the files…" })).toBeDisabled();
    sent();
    expect(await screen.findByText("Reading…")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(onSend).not.toHaveBeenCalled();
    finish(stored("f1", "cv.pdf"));
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(onSend).toHaveBeenCalledExactlyOnceWith("read it", { files: ["f1"], images: [] });
    await waitFor(() => expect(screen.queryByTestId("composer-files")).not.toBeInTheDocument());
  });

  it("say why a file failed, are never sent, and can be removed", async () => {
    mocks.uploadConversationFile
      .mockResolvedValueOnce({ ...stored("f9", "scan.pdf"), state: "failed", error: "no text found in this file" })
      .mockRejectedValueOnce(new ApiError(422, { title: "Unprocessable", detail: "the file is not a PDF" }));
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} files={{ conversation: "c1", ticket: null }} />);
    drop(file("scan.pdf"), file("fake.pdf"));
    expect(await screen.findAllByText("Could not be read")).toHaveLength(2);
    // The cause is visible text (not a title), worded by the catalogue, never the server's own words.
    expect(await screen.findByText(/text of this file could not be read/)).toBeTruthy();
    expect(screen.getByText(/upload did not go through/)).toBeTruthy();
    expect(screen.queryByText(/no text found|not a PDF/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(onSend).toHaveBeenCalledExactlyOnceWith("hi", { files: [], images: [] });
  });

  it("say why the API refused an image, from its code, in the reader's language (S63-93b)", async () => {
    const refused = (code: string) => new ApiError(422, { title: "Unprocessable entity", detail: "`camera.webp` is a WebP of 7700×5100 pixels", code });
    mocks.uploadConversationFile
      .mockRejectedValueOnce(refused("image_webp_too_large"))
      .mockRejectedValueOnce(refused("image_too_large"))
      .mockRejectedValueOnce(refused("image_unreadable"))
      .mockRejectedValueOnce(refused("image_unrecognised"))
      .mockRejectedValueOnce(refused("a_code_this_console_does_not_know"));
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    drop(file("camera.webp"), file("scan.png"), file("broken.png"), file("fake.gif"), file("other.jpg"));
    await waitFor(() => expect(screen.getAllByTestId("composer-file-error")).toHaveLength(5));
    const text = screen.getAllByTestId("composer-file-error").map((p) => p.textContent);
    expect(text).toEqual([
      "camera.webp: This WebP image has too many pixels: at most 16 megapixels for a WebP. Make it smaller, or send it as a JPEG.",
      "scan.png: This image has too many pixels: at most 40 megapixels. Make it smaller and try again.",
      "broken.png: This image is damaged and could not be opened. Save it again and retry.",
      "fake.gif: This file is not a PNG, JPEG, WebP or GIF image, whatever its name says. Try another file.",
      "other.jpg: The upload did not go through. Check your connection and try again.",
    ]);
    expect(screen.queryByText(/7700×5100/)).toBeNull();
  });

  it("word an image refusal in French too", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      mocks.uploadConversationFile.mockRejectedValueOnce(new ApiError(422, { title: "Unprocessable entity", code: "image_webp_too_large" }));
      wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
      drop(file("camera.webp"));
      expect(await screen.findByTestId("composer-file-error")).toHaveTextContent(
        "Cette image WebP a trop de pixels : 16 mégapixels au plus pour un WebP. Réduisez-la, ou envoyez-la en JPEG.", // lang: fr-ok
      );
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });

  it("take a file back from the discussion when removed", async () => {
    mocks.uploadConversationFile.mockResolvedValue(stored("f1", "cv.pdf"));
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    drop(file("cv.pdf"));
    fireEvent.click(await screen.findByRole("button", { name: "Remove cv.pdf" }));
    await waitFor(() => expect(mocks.deleteConversationFile).toHaveBeenCalledWith("c1", "f1"));
    expect(screen.queryByTestId("composer-files")).not.toBeInTheDocument();
  });

  it("accept a paste and the attach button", async () => {
    mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => stored(`id-${f.name}`, f.name));
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    fireEvent.paste(screen.getByLabelText("Message"), { clipboardData: { files: [file("notes.md")], getData: () => "" } });
    expect(await screen.findByText("notes.md")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("composer-file-input"), { target: { files: [file("plan.docx")] } });
    expect(await screen.findByText("plan.docx")).toBeInTheDocument();
    expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(2);
  });

  it("leave a paste of text plus an image to the text (spreadsheet cells, rich text)", () => {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    const clipboardData = { files: [file("cells.png")], types: ["text/plain", "Files"], getData: () => "a\tb" };
    const notCancelled = fireEvent.paste(screen.getByLabelText("Message"), { clipboardData });
    expect(notCancelled).toBe(true);
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("leave a drop of selected text to the browser", () => {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    const form = screen.getByTestId("composer");
    const data = { files: [], types: ["text/plain"], getData: () => "hello" };
    expect(fireEvent.dragOver(form, { dataTransfer: data })).toBe(true);
    expect(fireEvent.drop(form, { dataTransfer: data })).toBe(true);
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
  });

  it("are not offered by a box that has no discussion (editing the last question)", () => {
    wrap(<Composer onSend={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Attach files" })).not.toBeInTheDocument();
  });
});

describe("Also add to the ticket", () => {
  beforeEach(() => {
    mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => stored(`id-${f.name}`, f.name));
  });

  async function sendWith(ticketTarget: TicketTarget | null, names: string[]) {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: ticketTarget }} />);
    drop(...names.map((n) => file(n)));
    await waitFor(() => expect(screen.getAllByText("Ready")).toHaveLength(names.length));
  }

  it("is offered only with a ticket", async () => {
    await sendWith(null, ["cv.pdf"]);
    expect(screen.queryByLabelText(/Also add to/)).not.toBeInTheDocument();
  });

  it("copies nothing to the ticket unless it is ticked", async () => {
    await sendWith(ticket, ["cv.pdf"]);
    expect(screen.getByLabelText(/Also add to REC-12/)).not.toBeChecked();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(screen.queryByTestId("composer-files")).not.toBeInTheDocument());
    expect(mocks.attachWorkItemFiles).not.toHaveBeenCalled();
  });

  it("copies the files its workflow takes to the work item once ticked, and says what it skipped", async () => {
    mocks.attachWorkItemFiles.mockResolvedValue([]);
    await sendWith(ticket, ["cv.pdf", "data.xlsx"]);
    fireEvent.click(screen.getByLabelText(/Also add to REC-12/));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(mocks.attachWorkItemFiles).toHaveBeenCalledWith("w1", [expect.objectContaining({ name: "cv.pdf" })]));
    expect(await screen.findByText("1 added to REC-12.")).toBeInTheDocument();
    expect(screen.getByText(/data\.xlsx: not added to REC-12/)).toBeInTheDocument();
  });

  it("says when the ticket refused", async () => {
    mocks.attachWorkItemFiles.mockRejectedValue(new Error("this work item is closed"));
    await sendWith(ticket, ["cv.pdf"]);
    fireEvent.click(screen.getByLabelText(/Also add to REC-12/));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    const note = await screen.findByText(/Nothing was added to REC-12/);
    expect(note).toHaveTextContent("Nothing was added to REC-12: it did not accept the files. They are still in this discussion.");
    // the server's own words are never shown to the person
    expect(screen.queryByText(/this work item is closed/)).toBeNull();
  });
});

describe("the option on a discussion about a ticket", () => {
  const about = { id: "c1", title: "t", agent: "a", agent_version: 1, status: "open", turns: 0, cost_usd: 0, created_at: "2026-12-01T08:00:00Z", last_activity_at: "2026-12-01T08:00:00Z", messages: [], scope_kind: "work_item" as const, scope_ref: "w1" };
  const item = (extra = {}) => ({ id: "w1", project_slug: "recruiting", tracker_key: "REC-12", workflow_name: "hire", closed_at: null, ...extra });
  const workflow = (metadata: unknown) => ({ json: { metadata } });

  async function offered() {
    wrap(<AskThread id="c1" conversation={about as never} />);
    mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => stored("x", f.name));
    await waitFor(() => expect(mocks.workItem).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 30));
    drop(file("cv.pdf"));
    await screen.findByText("Ready");
    return screen.queryByLabelText(/Also add to REC-12/);
  }

  it("shows when the workflow declares attachments and the ticket is open", async () => {
    mocks.workItem.mockResolvedValue(item());
    mocks.workflowNamed.mockResolvedValue(workflow({ attachments: { accept: ["pdf"], max: 3 } }));
    expect(await offered()).toBeInTheDocument();
  });

  it("is absent when the workflow takes no files", async () => {
    mocks.workItem.mockResolvedValue(item());
    mocks.workflowNamed.mockResolvedValue(workflow({}));
    expect(await offered()).not.toBeInTheDocument();
  });

  it("is absent when the ticket is closed", async () => {
    mocks.workItem.mockResolvedValue(item({ closed_at: "2026-12-01T09:00:00Z" }));
    mocks.workflowNamed.mockResolvedValue(workflow({ attachments: { accept: ["pdf"], max: 3 } }));
    expect(await offered()).not.toBeInTheDocument();
  });

  it("sends the ids of the ready files with the message", async () => {
    mocks.workItem.mockResolvedValue(item());
    mocks.workflowNamed.mockResolvedValue(workflow({}));
    mocks.streamTurn.mockResolvedValue(undefined);
    await offered();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "read it" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ files: ["x"], detach: true });
  });
});
