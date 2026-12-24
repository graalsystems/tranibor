// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AskLayout from "@/app/ask/layout";
import AskPage from "@/app/ask/page";
import { GlobalSearchProvider } from "@/components/search/global-search";
import { AskThread } from "@/components/ask/ask-thread";
import { firstName } from "@/components/ask/ask-start";
import { EVERYTHING } from "@/lib/ask-focus";
import { ApiError } from "@/lib/api";
import { handOver, takeHandOver } from "@/lib/ask-handoff";
import { LOCALE_KEY } from "@/lib/i18n";

const nav = vi.hoisted(() => ({ push: vi.fn(), pathname: "/ask", params: {} as { id?: string } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push }),
  usePathname: () => nav.pathname,
  useParams: () => nav.params,
}));

const session = vi.hoisted(() => ({ me: { display_name: "Ada Lovelace", given_name: "Ada", email: "ada@acme.test", memberships: [] } as Record<string, unknown> | null }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: session.me }) }));

const opening = vi.hoisted(() => ({ openDiscussion: vi.fn() }));
vi.mock("@/lib/ask-api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/ask-api")>()), openDiscussion: opening.openDiscussion }));

const mocks = vi.hoisted(() => ({
  myConversations: vi.fn(),
  uploadConversationFile: vi.fn(),
  deleteConversationFile: vi.fn(),
  updateConversation: vi.fn(),
  conversationFiles: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const fresh = { id: "new1", title: null, agent: "ask", agent_version: 1, status: "open", turns: 0, cost_usd: 0, created_at: "2026-12-03T08:00:00Z", last_activity_at: "2026-12-03T08:00:00Z", messages: [] };

function wrap(ui: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

const file = (name: string) => new File(["# notes"], name, { type: "text/markdown" });

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
});

beforeEach(() => {
  vi.clearAllMocks();
  nav.pathname = "/ask";
  nav.params = {};
  session.me = { display_name: "Ada Lovelace", given_name: "Ada", email: "ada@acme.test", memberships: [] };
  opening.openDiscussion.mockResolvedValue(fresh);
  mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  takeHandOver("new1");
});

describe("the Ask home (S63-90)", () => {
  it("greets the person by first name, never by address, and has no header button", () => {
    expect(firstName({ given_name: "Ada", display_name: "Countess Lovelace" })).toBe("Ada");
    expect(firstName({ given_name: null, display_name: "Grace Hopper" })).toBe("Grace");
    expect(firstName({ given_name: null, display_name: "grace@navy.test" })).toBeNull();
    expect(firstName(null)).toBeNull();
    wrap(<AskPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Hello, Ada" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Assistants" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Message")).toHaveFocus();
    expect(screen.getByLabelText("Message")).toHaveAttribute("placeholder", "Ask anything…");
  });

  it("asks how it can help when no name is known", () => {
    session.me = { display_name: "x@acme.test", email: "x@acme.test", memberships: [] };
    wrap(<AskPage />);
    expect(screen.getByRole("heading", { level: 1, name: "What can I help with?" })).toBeInTheDocument();
  });

  it("opens a new discussion in the current organisation, hands the message over and goes to it", async () => {
    wrap(<AskPage />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "What changed?" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(opening.openDiscussion).not.toHaveBeenCalled();
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    // Never reused: a new discussion every time (`reuse` is not sent).
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind" });
    expect(takeHandOver("new1")).toEqual({ text: "What changed?", files: [] });
    // The question is not in the address.
    expect(nav.push.mock.calls[0]![0]).not.toContain("changed");
  });

  it("uploads the files dropped before sending to the new discussion, and the message is about them", async () => {
    mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => ({ id: `id-${f.name}`, name: f.name, state: "ready" }));
    wrap(<AskPage />);
    const form = screen.getByTestId("start-composer");
    fireEvent.drop(form, { dataTransfer: { types: ["Files"], files: [file("notes.md"), file("plan.md")] } });
    const chips = screen.getByTestId("start-files");
    expect(within(chips).getByText("notes.md")).toBeInTheDocument();
    // Nothing leaves the browser before the message goes: there is no discussion yet.
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Summarise these" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(mocks.uploadConversationFile.mock.calls.map((c) => [c[0], (c[1] as File).name])).toEqual([
      ["new1", "notes.md"],
      ["new1", "plan.md"],
    ]);
    expect(takeHandOver("new1")).toEqual({ text: "Summarise these", files: ["id-notes.md", "id-plan.md"] });
  });

  it("takes a pasted screenshot (S63-93): a dated name, a thumbnail that enlarges, and handed over as an image", async () => {
    let n = 0;
    URL.createObjectURL = vi.fn(() => `blob:local/${++n}`);
    URL.revokeObjectURL = vi.fn();
    mocks.uploadConversationFile.mockImplementation(async (_id: string, f: File) => ({ id: `id-${f.name}`, name: f.name, state: "ready" }));
    wrap(<AskPage />);
    const shot = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], "image.png", { type: "image/png" });
    fireEvent.paste(screen.getByLabelText("Message"), { clipboardData: { files: [shot], getData: () => "" } });
    fireEvent.drop(screen.getByTestId("start-composer"), { dataTransfer: { types: ["Files"], files: [file("notes.md")] } });
    const chips = screen.getByTestId("start-files");
    const named = within(chips).getByText(/^pasted-\d{8}-\d{6}\.png$/).textContent!;
    // The image shows as a thumbnail, read locally; the document keeps its paperclip.
    const previews = within(chips).getAllByTestId("start-image-preview");
    expect(previews).toHaveLength(1);
    expect(previews[0]!.querySelector("img")).toHaveAttribute("src", "blob:local/1");
    fireEvent.click(within(previews[0]!).getByRole("button", { name: `Enlarge ${named}` }));
    expect(within(screen.getByTestId("image-viewer")).getByRole("img", { name: named })).toHaveAttribute("src", "blob:local/1");
    fireEvent.click(within(screen.getByTestId("image-viewer")).getByRole("button", { name: "Close the image" }));
    expect(screen.queryByTestId("image-viewer")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What does the board say?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(mocks.uploadConversationFile.mock.calls.map((c) => (c[1] as File).name)).toEqual([named, "notes.md"]);
    expect(takeHandOver("new1")).toEqual({ text: "What does the board say?", files: [`id-${named}`, "id-notes.md"], images: [`id-${named}`] });
  });

  it("refuses a file it cannot read at the drop, before any upload", () => {
    wrap(<AskPage />);
    fireEvent.drop(screen.getByTestId("start-composer"), { dataTransfer: { types: ["Files"], files: [new File(["x"], "song.mp3")] } });
    expect(screen.getByRole("alert")).toHaveTextContent("song.mp3");
    expect(screen.queryByTestId("start-files")).not.toBeInTheDocument();
  });

  it("stays on the home when a file fails, and the next attempt uses the discussion already opened", async () => {
    mocks.uploadConversationFile.mockRejectedValueOnce(new Error("network")).mockResolvedValueOnce({ id: "f1", name: "notes.md", state: "ready" });
    wrap(<AskPage />);
    fireEvent.drop(screen.getByTestId("start-composer"), { dataTransfer: { types: ["Files"], files: [file("notes.md")] } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Read this" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("The upload did not go through. Check your connection and try again.")).toBeInTheDocument();
    expect(nav.push).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Message")).toHaveValue("Read this");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledTimes(1);
    expect(takeHandOver("new1")).toEqual({ text: "Read this", files: ["f1"] });
  });

  it("says why an image was refused, and does not send it again at the next attempt (S63-93b)", async () => {
    mocks.uploadConversationFile.mockRejectedValueOnce(new ApiError(422, { title: "Unprocessable entity", code: "image_webp_too_large" }));
    wrap(<AskPage />);
    fireEvent.drop(screen.getByTestId("start-composer"), { dataTransfer: { types: ["Files"], files: [new File(["x"], "camera.webp", { type: "image/webp" })] } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "What is this?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/This WebP image has too many pixels: at most 16 megapixels/)).toBeInTheDocument();
    expect(screen.queryByText(/upload did not go through/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1);
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("sets the chosen effort on the new discussion before the message is handed over", async () => {
    let settle: (value: unknown) => void = () => undefined;
    mocks.updateConversation.mockReturnValue(new Promise((resolve) => (settle = resolve)));
    wrap(<AskPage />);
    const chip = within(screen.getByTestId("start-effort")).getByRole("combobox", { name: "Reasoning effort" });
    expect(chip).toHaveValue("");
    fireEvent.change(chip, { target: { value: "high" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Think hard" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("new1", { effort: "high" }));
    // The PATCH is not answered yet: nothing is handed over, the person is still on the home.
    await act(async () => undefined);
    expect(nav.push).not.toHaveBeenCalled();
    expect(takeHandOver("new1")).toBeNull();
    settle({ ...fresh, effort: "high" });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(takeHandOver("new1")).toEqual({ text: "Think hard", files: [] });
  });

  it("names the effort chip in sight, and its levels in the reader's words", () => {
    wrap(<AskPage />);
    const chip = within(screen.getByTestId("start-effort"));
    expect(screen.getByTestId("start-effort-cue")).toHaveTextContent("Effort");
    const select = chip.getByRole("combobox", { name: "Reasoning effort" });
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Default", "Auto", "Low", "Medium", "High", "Max"]);
    expect(within(select).getByRole("option", { name: "Auto" })).toHaveAttribute("title", "The assistant decides how long it thinks.");
  });

  it("reads the effort chip in French: the options and their hints come from the catalogue", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskPage />);
    const select = within(screen.getByTestId("start-effort")).getByRole("combobox", { name: "Effort de raisonnement" });
    expect(screen.getByTestId("start-effort-cue")).toHaveTextContent("Effort");
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Par défaut", "Auto", "Faible", "Moyen", "Élevé", "Max"]); // lang: fr-ok
    const hints = within(select).getAllByRole("option").map((o) => o.getAttribute("title") ?? "");
    expect(hints.slice(1)).toEqual([
      "L'assistant décide du temps de réflexion.", // lang: fr-ok
      "Des réponses rapides, le moins de réflexion.", // lang: fr-ok
      "Un équilibre entre vitesse et soin.", // lang: fr-ok
      "Plus de réflexion : plus lent et plus cher.", // lang: fr-ok
      "Le maximum possible : le plus lent et le plus cher.", // lang: fr-ok
    ]);
    fireEvent.change(select, { target: { value: "high" } });
    expect(select).toHaveAttribute("title", "Plus de réflexion : plus lent et plus cher."); // lang: fr-ok
  });

  it("sizes the effort chip to its words, never a fixed width that cut the French \"Par défaut\"", () => { // lang: fr-ok
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskPage />);
    const select = within(screen.getByTestId("start-effort")).getByRole("combobox", { name: "Effort de raisonnement" });
    // The field's own `w-full` would fill a fixed box; the chip is as wide as its longest choice (measured in
    // Chromium by `e2e-assistants/ask-home.spec.ts`).
    expect(select).toHaveClass("w-auto");
    expect(select).not.toHaveClass("w-full");
    expect(select.parentElement).toBe(screen.getByTestId("start-effort"));
  });

  it("sends no effort when the default is kept", async () => {
    wrap(<AskPage />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Quick one" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("sets the effort once when a file fails and the next attempt reuses the discussion", async () => {
    mocks.updateConversation.mockResolvedValue({ ...fresh, effort: "low" });
    mocks.uploadConversationFile.mockRejectedValueOnce(new Error("network")).mockResolvedValueOnce({ id: "f1", name: "notes.md", state: "ready" });
    wrap(<AskPage />);
    fireEvent.drop(screen.getByTestId("start-composer"), { dataTransfer: { types: ["Files"], files: [file("notes.md")] } });
    fireEvent.change(screen.getByRole("combobox", { name: "Reasoning effort" }), { target: { value: "low" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Read this" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("The upload did not go through. Check your connection and try again.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("new1", { effort: "low" });
  });

  it("says so when the effort cannot be set, and keeps the person on the home", async () => {
    mocks.updateConversation.mockRejectedValue(new Error("422"));
    wrap(<AskPage />);
    fireEvent.change(screen.getByRole("combobox", { name: "Reasoning effort" }), { target: { value: "max" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The discussion could not be opened. Try again.");
    expect(nav.push).not.toHaveBeenCalled();
    expect(takeHandOver("new1")).toBeNull();
  });

  it("says so when the discussion cannot be opened, and keeps what was written", async () => {
    opening.openDiscussion.mockRejectedValue(new Error("409"));
    wrap(<AskPage />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The discussion could not be opened. Try again.");
    expect(screen.getByLabelText("Message")).toHaveValue("Hello");
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("offers ideas to start with as small chips; one fills the box without sending", () => {
    wrap(<AskPage />);
    const ideas = screen.getByRole("list", { name: "Ideas to start with" });
    fireEvent.click(within(ideas).getByRole("button", { name: "What is waiting for my OK?" }));
    expect(screen.getByLabelText("Message")).toHaveValue("What is waiting for my OK?");
    expect(opening.openDiscussion).not.toHaveBeenCalled();
  });
});

describe("the discussion page sends what the home handed over (S63-90)", () => {
  it("sends the first message once, with its files, even under StrictMode", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    handOver("new1", { text: "Summarise these", files: ["f1"] });
    const view = wrap(
      <StrictMode>
        <AskThread id="new1" conversation={fresh as never} />
      </StrictMode>,
    );
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    const [id, text, , signal, options] = mocks.streamTurn.mock.calls[0]!;
    expect([id, text, options]).toEqual(["new1", "Summarise these", { files: ["f1"], detach: true }]);
    expect((signal as AbortSignal).aborted).toBe(false);
    view.unmount();
    wrap(<AskThread id="new1" conversation={fresh as never} />);
    await act(async () => new Promise((r) => setTimeout(r, 10)));
    expect(mocks.streamTurn).toHaveBeenCalledTimes(1);
  });

  it("shows the images of the first message while its answer is on its way (S63-93)", async () => {
    mocks.streamTurn.mockReturnValue(new Promise(() => undefined));
    handOver("new1", { text: "What does the board say?", files: ["i1", "d1"], images: ["i1"] });
    wrap(<AskThread id="new1" conversation={fresh as never} />);
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    // The API tells images from documents by itself: only the files travel.
    expect(mocks.streamTurn.mock.calls[0]![4]).toEqual({ files: ["i1", "d1"], detach: true });
    const shown = await screen.findByTestId("message-images");
    expect(Array.from(shown.querySelectorAll("img"), (i) => i.getAttribute("src"))).toEqual([
      "/api/v1/me/conversations/new1/files/i1/content",
    ]);
  });

  it("sends nothing on a discussion nobody handed a message for", async () => {
    wrap(<AskThread id="other" conversation={{ ...fresh, id: "other" } as never} />);
    await act(async () => new Promise((r) => setTimeout(r, 10)));
    expect(mocks.streamTurn).not.toHaveBeenCalled();
  });
});

describe("the Ask layout (S63-90)", () => {
  it("opens a new discussion with Ctrl+Shift+O from a discussion", async () => {
    nav.pathname = "/ask/c1";
    nav.params = { id: "c1" };
    wrap(
      <AskLayout>
        <p>thread</p>
      </AskLayout>,
    );
    fireEvent.keyDown(window, { key: "O", ctrlKey: true, shiftKey: true });
    expect(nav.push).toHaveBeenCalledWith("/ask");
    fireEvent.keyDown(window, { key: "o", ctrlKey: true });
    expect(nav.push).toHaveBeenCalledTimes(1);
  });

  it("puts the cursor in the start box when the home is already shown", async () => {
    wrap(
      <AskLayout>
        <AskPage />
      </AskLayout>,
    );
    const box = screen.getByLabelText("Message");
    act(() => box.blur());
    fireEvent.keyDown(window, { key: "o", metaKey: true, shiftKey: true });
    expect(box).toHaveFocus();
    expect(nav.push).not.toHaveBeenCalled();
  });

  it("Ctrl+K on the Ask home leaves the cursor to the search, not the box (S63-168)", () => {
    wrap(
      <GlobalSearchProvider>
        <AskPage />
      </GlobalSearchProvider>,
    );
    const box = screen.getByLabelText("Message");
    act(() => box.blur());
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(box).not.toHaveFocus();
    expect(screen.getByRole("dialog", { name: "Search" })).toBeInTheDocument();
  });

  it("opens the list as a drawer on a small screen, and a choice closes it", async () => {
    mocks.myConversations.mockResolvedValue({ items: [{ ...fresh, id: "c9", title: "Rates", pinned: false }], meta: { has_more: false } });
    wrap(
      <AskLayout>
        <p>home</p>
      </AskLayout>,
    );
    const toggle = screen.getByRole("button", { name: "Your discussions" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const drawer = screen.getByRole("dialog", { name: "Your discussions" });
    fireEvent.click(await within(drawer).findByRole("link", { name: "Rates" }));
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });
  it("keeps the drawer open when the delete confirmation inside it is cancelled or closed", async () => {
    mocks.myConversations.mockResolvedValue({ items: [{ ...fresh, id: "c9", title: "Rates", pinned: false }], meta: { has_more: false } });
    wrap(
      <AskLayout>
        <p>home</p>
      </AskLayout>,
    );
    const toggle = screen.getByRole("button", { name: "Your discussions" });
    fireEvent.click(toggle);
    const drawer = screen.getByRole("dialog", { name: "Your discussions" });
    fireEvent.click(await within(drawer).findByRole("button", { name: "More actions for Rates" }));
    fireEvent.click(within(drawer).getByRole("menuitem", { name: "Delete" }));
    const confirmation = within(drawer).getByRole("dialog", { name: "Delete this discussion?" });
    // What a browser does on Escape in the nested dialog: `cancel`, then `close`, on that dialog only (jsdom has
    // no `showModal`, so the test fires them as the browser would).
    fireEvent(confirmation, new Event("cancel", { cancelable: true }));
    fireEvent(confirmation, new Event("close"));
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(within(drawer).getByRole("link", { name: "Rates" })).toBeInTheDocument();

    // The drawer's own Escape still closes it.
    fireEvent(drawer, new Event("cancel", { cancelable: true }));
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });
});
